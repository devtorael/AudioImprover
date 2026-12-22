"""Processamento de voz. Tudo roda localmente: nenhum código de rede aqui.

Cadeia em tempo real (blocos de 10 ms a 48 kHz):
    passa-altas 70 Hz -> redução de ruído (Wiener) -> EQ casado (FIR fase mínima)
    -> compressor com expansor -> limitador
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from scipy import signal

SR = 48000          # taxa interna
HOP = 480           # 10 ms por bloco
NR_N = 2 * HOP      # quadro da redução de ruído (20 ms, 50% de sobreposição)
NFFT_EQ = 4096      # resolução da análise do EQ (~11,7 Hz)
FIR_TAPS = 1024


# ----------------------------------------------------------------- utilidades
def to_mono_48k(x, sr: int) -> np.ndarray:
    x = np.asarray(x, dtype=np.float64)
    if x.ndim == 2:
        x = x.mean(axis=1)
    if int(sr) != SR:
        g = np.gcd(int(sr), SR)
        x = signal.resample_poly(x, SR // g, int(sr) // g)
    return x


def nr_window() -> np.ndarray:
    # raiz de Hann periódica: análise x síntese = Hann, que soma 1 com 50% de sobreposição
    return np.sqrt(np.hanning(NR_N + 1)[:-1])


def frame_power_spectra(x: np.ndarray, n: int, hop: int, window: np.ndarray) -> np.ndarray:
    if len(x) < n:
        x = np.pad(x, (0, n - len(x)))
    frames = np.lib.stride_tricks.sliding_window_view(x, n)[::hop] * window
    spec = np.fft.rfft(frames, axis=1)
    return spec.real ** 2 + spec.imag ** 2


def split_voice_noise(P: np.ndarray, require_voice=True):
    """Separa quadros com voz e quadros de silêncio pela energia."""
    edb = 10 * np.log10(P.sum(axis=1) + 1e-20)
    loud = np.percentile(edb, 95)
    quiet = np.percentile(edb, 10)
    voiced = edb > max(loud - 25.0, quiet + 10.0)
    noise = edb <= np.percentile(edb, 15)
    if require_voice and voiced.sum() < 3:
        raise ValueError("Quase não achei voz na gravação. Fale mais perto ou mais alto.")
    return voiced, noise


def smooth_octave(freqs: np.ndarray, values: np.ndarray, fraction: float = 3) -> np.ndarray:
    """Média em janelas de 1/fraction de oitava em torno de cada frequência."""
    df = freqs[1] - freqs[0]
    half = 2 ** (1 / (2 * fraction))
    last = len(values) - 1
    lo = np.clip(np.floor(freqs / half / df).astype(int), 0, last)
    hi = np.clip(np.ceil(freqs * half / df).astype(int), 0, last)
    hi = np.maximum(hi, lo)
    c = np.concatenate([[0.0], np.cumsum(values)])
    return (c[hi + 1] - c[lo]) / (hi - lo + 1)


def db(x):
    return 10 * np.log10(np.maximum(x, 1e-20))


# ----------------------------------------------------------------- calibração
def match_eq(bad, bad_sr, good, good_sr, max_boost=18.0, max_cut=20.0, min_snr_db=4.0):
    """Curva de EQ (dB por frequência) que leva o mic ruim ao timbre do mic bom.

    Compara o espectro médio das partes com voz das duas gravações. Onde o mic ruim
    não capta nada acima do próprio ruído (ex.: agudos de mic Bluetooth), não reforça.
    """
    bad = to_mono_48k(bad, bad_sr)
    good = to_mono_48k(good, good_sr)
    win = np.hanning(NFFT_EQ)
    Pb = frame_power_spectra(bad, NFFT_EQ, NFFT_EQ // 4, win)
    Pg = frame_power_spectra(good, NFFT_EQ, NFFT_EQ // 4, win)
    vb, nb = split_voice_noise(Pb)
    vg, _ = split_voice_noise(Pg)
    freqs = np.fft.rfftfreq(NFFT_EQ, 1 / SR)

    bad_voice = db(smooth_octave(freqs, Pb[vb].mean(axis=0), 6))
    bad_noise = db(smooth_octave(freqs, Pb[nb].mean(axis=0), 6))
    good_voice = db(smooth_octave(freqs, Pg[vg].mean(axis=0), 6))

    gain = good_voice - bad_voice
    ref = (freqs >= 300) & (freqs <= 3000)
    gain -= gain[ref].mean()                      # mesmo volume na faixa principal da voz
    gain = np.where(bad_voice - bad_noise < min_snr_db, np.minimum(gain, 0.0), gain)
    gain[(freqs < 60) | (freqs > 16000)] = 0.0
    gain = np.clip(gain, -max_cut, max_boost)
    gain = smooth_octave(freqs, gain, 12)         # suaviza só as transições bruscas

    info = {
        "voz_quadros_ruim": int(vb.sum()),
        "voz_quadros_bom": int(vg.sum()),
        "snr_ruim_db": float(np.median((bad_voice - bad_noise)[ref])),
    }
    return freqs, gain, info


def noise_profile(x, sr) -> np.ndarray:
    """Espectro médio do silêncio, no mesmo quadro da redução de ruído."""
    x = to_mono_48k(x, sr)
    P = frame_power_spectra(x, NR_N, HOP, nr_window())
    _, noise = split_voice_noise(P, require_voice=False)
    return P[noise].mean(axis=0)


def min_phase_fir(freqs, gain_db, strength=1.0, ntaps=FIR_TAPS) -> np.ndarray:
    """FIR de fase mínima (atraso ~0) com a resposta de magnitude pedida."""
    grid = np.fft.rfftfreq(NFFT_EQ, 1 / SR)
    g = np.interp(grid, freqs, np.asarray(gain_db) * strength)
    logmag = np.log(10 ** (g / 20))
    cep = np.fft.irfft(logmag, NFFT_EQ)
    n = NFFT_EQ
    fold = np.zeros(n)
    fold[0] = cep[0]
    fold[1:n // 2] = 2 * cep[1:n // 2]
    fold[n // 2] = cep[n // 2]
    h = np.fft.irfft(np.exp(np.fft.rfft(fold)), n)[:ntaps]
    h *= np.hanning(2 * ntaps)[ntaps:]           # fecha a cauda sem corte brusco
    return h


def fir_response_db(h, freqs):
    w, H = signal.freqz(h, worN=freqs, fs=SR)
    return 20 * np.log10(np.abs(H) + 1e-12)


# ----------------------------------------------------------------- perfil salvo
@dataclass
class Profile:
    freqs: np.ndarray
    gain_db: np.ndarray
    noise_psd: np.ndarray | None = None
    meta: dict = field(default_factory=dict)

    def save(self, path: Path):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        np.savez(path, freqs=self.freqs, gain_db=self.gain_db,
                 noise_psd=self.noise_psd if self.noise_psd is not None else np.zeros(0),
                 meta=json.dumps(self.meta))

    @classmethod
    def load(cls, path: Path) -> "Profile":
        d = np.load(path, allow_pickle=False)
        noise = d["noise_psd"]
        return cls(d["freqs"], d["gain_db"], noise if noise.size else None, json.loads(str(d["meta"])))

    def equalizer_apo(self) -> str:
        """Mesma curva no formato do Equalizer APO (alternativa sem este programa)."""
        pts = np.geomspace(20, 20000, 127)
        g = np.interp(pts, self.freqs, self.gain_db)
        body = "; ".join(f"{f:.0f} {v:.1f}" for f, v in zip(pts, g))
        return f"Preamp: {-max(0.0, float(g.max())):.1f} dB\nGraphicEQ: {body}\n"


# ----------------------------------------------------------------- tempo real
class NoiseSuppressor:
    """Filtro de Wiener com SNR a priori 'decision-directed' e ruído que se adapta sozinho."""

    def __init__(self, noise_psd=None, strength=1.0, floor_db=-12.0):
        self.win = nr_window()
        self.inbuf = np.zeros(NR_N)
        self.tail = np.zeros(HOP)
        self.noise = None if noise_psd is None else np.asarray(noise_psd, float).copy()
        self.smooth_p = None
        self.prev_clean = np.zeros(NR_N // 2 + 1)
        self.strength = strength
        self.floor = 10 ** (floor_db / 20)
        self.enabled = True

    def process(self, x: np.ndarray) -> np.ndarray:
        self.inbuf[:-HOP] = self.inbuf[HOP:]
        self.inbuf[-HOP:] = x
        X = np.fft.rfft(self.inbuf * self.win)
        P = X.real ** 2 + X.imag ** 2 + 1e-12
        self.smooth_p = P.copy() if self.smooth_p is None else 0.7 * self.smooth_p + 0.3 * P
        if self.noise is None:
            self.noise = self.smooth_p.copy()
        else:  # desce rápido quando o som some, sobe devagar (~1,3 dB/s)
            self.noise = np.where(self.smooth_p < self.noise,
                                  0.9 * self.noise + 0.1 * self.smooth_p, self.noise * 1.003)
        np.maximum(self.noise, 1e-10, out=self.noise)   # silêncio digital (mic mutado)
        if self.enabled:
            post = P / self.noise
            prio = 0.98 * self.prev_clean / self.noise + 0.02 * np.maximum(post - 1, 0)
            G = np.maximum(prio / (1 + prio), self.floor)
            G = 1 - self.strength * (1 - G)
        else:
            G = np.ones_like(P)
        self.prev_clean = G * G * P
        y = np.fft.irfft(X * G, NR_N) * self.win
        out = self.tail + y[:HOP]
        self.tail = y[HOP:].copy()
        return out


class NeuralSuppressor:
    """Redução de ruído por IA (DPDFNet 48 kHz via sherpa-onnx), local, blocos de 10 ms.

    força 1 = deixa só ~1% do ruído; força 0 = deixa metade (mais natural).
    """

    DELAY = 2400   # atraso do modelo (40 ms) + 1 bloco de espera, medido

    def __init__(self, model_path, strength=1.0):
        import sherpa_onnx
        cfg = sherpa_onnx.OnlineSpeechDenoiserConfig(
            model=sherpa_onnx.OfflineSpeechDenoiserModelConfig(
                dpdfnet=sherpa_onnx.OfflineSpeechDenoiserDpdfNetModelConfig(model=str(model_path)),
                num_threads=1, provider="cpu"))
        self.den = sherpa_onnx.OnlineSpeechDenoiser(cfg)
        if self.den.frame_shift_in_samples != HOP or self.den.sample_rate != SR:
            raise ValueError("modelo com bloco/taxa diferente do esperado")
        self.dry = np.zeros(self.DELAY)
        self.strength = strength
        self.enabled = True

    def process(self, x: np.ndarray) -> np.ndarray:
        r = np.asarray(self.den.run(np.asarray(x, np.float32), SR).samples, dtype=np.float64)
        clean = r if len(r) == HOP else np.zeros(HOP)
        self.dry = np.concatenate([self.dry, x])
        dry, self.dry = self.dry[:HOP], self.dry[HOP:]
        if not self.enabled:
            return dry
        keep = 10 ** (-(6 + 34 * min(max(self.strength, 0.0), 1.0)) / 20)
        return clean + keep * (dry - clean)


def _biquad(kind, f0, gain_db, q=0.7):
    """Filtros RBJ (shelf/peak) como seção SOS."""
    a = 10 ** (gain_db / 40)
    w = 2 * np.pi * f0 / SR
    cw, sw = np.cos(w), np.sin(w)
    al = sw / (2 * q)
    if kind == "peak":
        b = [1 + al * a, -2 * cw, 1 - al * a]
        d = [1 + al / a, -2 * cw, 1 - al / a]
    else:
        s = 2 * np.sqrt(a) * al
        if kind == "low":
            b = [a * ((a + 1) - (a - 1) * cw + s), 2 * a * ((a - 1) - (a + 1) * cw), a * ((a + 1) - (a - 1) * cw - s)]
            d = [(a + 1) + (a - 1) * cw + s, -2 * ((a - 1) + (a + 1) * cw), (a + 1) + (a - 1) * cw - s]
        else:
            b = [a * ((a + 1) + (a - 1) * cw + s), -2 * a * ((a - 1) + (a + 1) * cw), a * ((a + 1) + (a - 1) * cw - s)]
            d = [(a + 1) - (a - 1) * cw + s, 2 * ((a - 1) - (a + 1) * cw), (a + 1) - (a - 1) * cw - s]
    return np.array(b + d) / d[0]


class Tone:
    """Ajuste de cor da voz: corpo/graves (130 Hz), cortar 'caixa' (350 Hz), presença (3,5 kHz) e brilho (10 kHz)."""

    def __init__(self):
        self.set()

    def set(self, bass_db=0.0, box_db=0.0, presence_db=0.0, air_db=0.0):
        secs = []
        if bass_db:
            secs.append(_biquad("low", 130, bass_db))
        if box_db:
            secs.append(_biquad("peak", 350, box_db, 1.0))
        if presence_db:
            secs.append(_biquad("peak", 3500, presence_db, 0.9))
        if air_db:
            secs.append(_biquad("high", 10000, air_db))
        self.sos = np.array(secs) if secs else None
        self.zi = np.zeros((len(secs), 2)) if secs else None

    def process(self, x):
        if self.sos is None:
            return x
        y, self.zi = signal.sosfilt(self.sos, x, zi=self.zi)
        return y


class PitchShifter:
    """Engrossa a voz: abaixa o tom alguns semitons (linha de atraso com 2 leituras cruzadas, ~30 ms)."""

    def __init__(self, semitones=0.0, window=1440):
        self.ratio = 2 ** (semitones / 12)
        self.win = window
        self.buf = np.zeros(window * 4)
        self.w = 0          # posição de escrita
        self.phase = 0.0    # 0..1 ao longo da janela

    def process(self, x):
        if self.ratio == 1.0:
            return x
        n, L, W = len(x), len(self.buf), self.win
        step = (1 - self.ratio) / W     # quanto o atraso cresce por amostra
        widx = (self.w + np.arange(n)) % L
        self.buf[widx] = x
        ph = (self.phase + step * np.arange(n)) % 1.0
        out = np.zeros(n)
        for k in (0.0, 0.5):
            p = (ph + k) % 1.0
            r = widx - (2 + p * W)
            i0 = np.floor(r).astype(int)
            f = r - i0
            s = (1 - f) * self.buf[i0 % L] + f * self.buf[(i0 + 1) % L]
            out += s * np.sin(np.pi * p) ** 2   # duas janelas sen² somam 1
        self.phase = (self.phase + step * n) % 1.0
        self.w = (self.w + n) % L
        return out


class DeEsser:
    """Abaixa só os agudos (5 kHz+) quando o 'sss' fica forte demais em relação à voz."""

    def __init__(self, max_ratio=0.45, chunk=48):
        self.sos = signal.butter(2, 5000, "highpass", fs=SR, output="sos")
        self.zi = np.zeros((self.sos.shape[0], 2))
        self.max_ratio, self.chunk = max_ratio, chunk
        self.g = 1.0

    def process(self, x):
        hi, self.zi = signal.sosfilt(self.sos, x, zi=self.zi)
        m = len(x) // self.chunk
        out = np.empty_like(x)
        for i in range(m):
            s = slice(i * self.chunk, (i + 1) * self.chunk)
            ratio = np.sqrt(np.mean(hi[s] ** 2) / (np.mean(x[s] ** 2) + 1e-12))
            target = 1.0 if ratio <= self.max_ratio else max(0.3, self.max_ratio / ratio)
            self.g += (0.5 if target < self.g else 0.05) * (target - self.g)   # ataque rápido, solta devagar
            out[s] = x[s] - (1 - self.g) * hi[s]
        return out


class Compressor:
    """Compressor com joelho suave, expansor para o silêncio e ganho de compensação."""

    def __init__(self, threshold_db=-26.0, ratio=3.0, knee_db=6.0, attack_ms=8.0, release_ms=150.0,
                 makeup_db=8.0, gate_db=-55.0, chunk=48):
        self.thr, self.ratio, self.knee = threshold_db, ratio, knee_db
        self.makeup, self.gate, self.chunk = makeup_db, gate_db, chunk
        per = chunk / SR
        self.a_att = np.exp(-per / (attack_ms / 1000))
        self.a_rel = np.exp(-per / (release_ms / 1000))
        self.env = -90.0
        self.prev_gain = 0.0

    def curve(self, lvl):
        over = lvl - self.thr
        k = self.knee
        slope = 1 - 1 / self.ratio
        if over <= -k / 2:
            g = 0.0
        elif over >= k / 2:
            g = -slope * over
        else:
            g = -slope * (over + k / 2) ** 2 / (2 * k)
        if lvl < self.gate:                       # expansor 2:1 abaixo do gate, até -20 dB
            g += max(lvl - self.gate, -20.0)
        return g

    def process(self, x: np.ndarray) -> np.ndarray:
        m = len(x) // self.chunk
        chunks = x[:m * self.chunk].reshape(m, self.chunk)
        lvl = 10 * np.log10(np.mean(chunks ** 2, axis=1) + 1e-12)
        gains = np.empty(m)
        env = self.env
        for i, l in enumerate(lvl):
            a = self.a_att if l > env else self.a_rel
            env = a * env + (1 - a) * l
            gains[i] = self.curve(env) + self.makeup
        self.env = env
        pts = np.concatenate([[self.prev_gain], gains])
        xp = np.arange(m + 1) * self.chunk
        g = np.interp(np.arange(len(x)) + 1, xp, pts)
        self.prev_gain = gains[-1]
        return x * 10 ** (g / 20)


def soft_limit(x, knee=0.7, ceiling=0.89):   # nunca passa de -1 dBFS
    a = np.abs(x)
    over = a > knee
    y = x.copy()
    span = ceiling - knee
    y[over] = np.sign(x[over]) * (knee + span * np.tanh((a[over] - knee) / span))
    return y


class VoiceChain:
    def __init__(self, profile: Profile | None = None, eq_strength=1.0, nr_strength=1.0,
                 output_gain_db=0.0, makeup_db=8.0, neural_model=None):
        self.hp_sos = signal.butter(2, 70, "highpass", fs=SR, output="sos")
        self.hp_zi = np.zeros((self.hp_sos.shape[0], 2))
        self.fir = None
        if profile is not None:
            self.fir = min_phase_fir(profile.freqs, profile.gain_db, eq_strength)
            self.fir_zi = np.zeros(len(self.fir) - 1)
        self.profile = profile
        self.nr = None
        self.neural = False
        if neural_model is not None and Path(neural_model).exists():
            try:
                self.nr = NeuralSuppressor(neural_model, strength=nr_strength)
                self.neural = True
            except Exception:
                self.nr = None   # sem sherpa-onnx ou modelo com problema: usa o filtro clássico
        if self.nr is None:
            self.nr = self._light(nr_strength)
        self.tone = Tone()
        self.pitch = PitchShifter(0.0)
        self.deess = DeEsser()
        self.use_deess = True
        self.comp = Compressor(makeup_db=makeup_db)
        self.out_gain = 10 ** (output_gain_db / 20)
        self.use_eq = self.fir is not None
        self.use_comp = True
        self.bypass = False

    def _light(self, strength):
        """Modo leve: regra fixa montada com o ruído do SEU ambiente (gravado na calibração). Quase não usa CPU."""
        return NoiseSuppressor(self.profile.noise_psd if self.profile is not None else None, strength=strength)

    def downgrade(self):
        """Troca a IA pelo modo leve com o áudio rodando (PC sem fôlego para a IA)."""
        if self.neural:
            nr = self._light(self.nr.strength)
            nr.enabled = self.nr.enabled
            self.nr, self.neural = nr, False

    def set_fir(self, fir: np.ndarray):
        """Troca o EQ com o áudio rodando (mesmo tamanho, então o estado continua válido)."""
        self.fir = fir
        self.fir_zi = np.zeros(len(fir) - 1)

    @property
    def use_nr(self):
        return self.nr.enabled

    @use_nr.setter
    def use_nr(self, v):
        self.nr.enabled = v

    def process(self, x: np.ndarray) -> np.ndarray:
        """Processa exatamente HOP amostras."""
        x = np.asarray(x, dtype=np.float64)
        y, self.hp_zi = signal.sosfilt(self.hp_sos, x, zi=self.hp_zi)
        y = self.nr.process(y)                    # sempre roda: mantém o atraso constante
        if self.bypass:
            return x
        if self.use_eq:
            y, self.fir_zi = signal.lfilter(self.fir, 1.0, y, zi=self.fir_zi)
        y = self.pitch.process(y)
        y = self.tone.process(y)
        if self.use_deess:
            y = self.deess.process(y)
        if self.use_comp:
            y = self.comp.process(y)
        return soft_limit(y * self.out_gain)

    def process_signal(self, x: np.ndarray) -> np.ndarray:
        """Arquivo inteiro, em blocos de HOP (para testes e comparação offline)."""
        n = len(x)
        pad = (-n) % HOP
        delay = NeuralSuppressor.DELAY if self.neural else HOP
        x = np.pad(np.asarray(x, float), (0, pad + delay + HOP))
        out = np.concatenate([self.process(x[i:i + HOP]) for i in range(0, len(x), HOP)])
        return out[delay:delay + n]               # tira o atraso da redução de ruído
