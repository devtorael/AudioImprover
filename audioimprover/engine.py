"""Motor de áudio usado pela interface e pelo rodar.py: streams em tempo real e gravação."""
from __future__ import annotations

import collections
import threading
import time

import numpy as np
import sounddevice as sd

from . import devices
from .dsp import HOP, SR, PitchShifter, Profile, VoiceChain, min_phase_fir
from .paths import MODEL

MAX_QUEUE = 6   # blocos de 10 ms; acima disso descarta para não acumular atraso


def _fast_enough(chain) -> bool:
    """Mede a IA neste PC: precisa sobrar folga (cada bloco de 10 ms em menos de ~3,5 ms, sem picos)."""
    from .dsp import NeuralSuppressor
    test = NeuralSuppressor(MODEL)
    x = np.random.default_rng(0).standard_normal(HOP) * 0.01
    times = []
    for _ in range(60):
        t0 = time.perf_counter()
        test.process(x)
        times.append(time.perf_counter() - t0)
    times = sorted(times[10:])
    return times[len(times) // 2] < 0.0035 and times[int(len(times) * 0.95)] < 0.007


def _open_with_fallback(device: int, kind: str, callback):
    """Abre o stream; se o Windows recusar (ex.: PaErrorCode -9996), tenta o mesmo aparelho via MME/DirectSound."""
    errors = []
    for dev in [device] + devices.alternatives(device, kind):
        info = sd.query_devices(dev)
        try:
            if kind == "output":
                ch = min(2, info["max_output_channels"])
                s = sd.OutputStream(device=dev, samplerate=SR, blocksize=HOP, channels=ch, dtype="float32",
                                    latency="low", callback=callback, extra_settings=devices.settings_for(dev))
            else:
                s = sd.InputStream(device=dev, samplerate=SR, blocksize=HOP, channels=1, dtype="float32",
                                   latency="low", callback=callback, extra_settings=devices.settings_for(dev))
            s.start()
            return s
        except Exception as e:
            api = sd.query_hostapis(info["hostapi"])["name"]
            errors.append(f"{info['name']} [{api}]: {e}")
    raise RuntimeError("Nenhum caminho funcionou para este dispositivo:\n" + "\n".join(errors))


class _Sink:
    """Uma saída de áudio com a própria fila (o mesmo som pode ir para o CABLE e para o fone)."""

    def __init__(self, device: int, levels: dict):
        self.queue = collections.deque()
        self.lock = threading.Lock()
        self.pending = np.zeros(0, dtype=np.float32)
        self.levels = levels
        self.stream = _open_with_fallback(device, "output", self._cb)

    def push(self, y):
        with self.lock:
            self.queue.append(y)
            while len(self.queue) > MAX_QUEUE:
                self.queue.popleft()
                self.levels["drops"] += 1

    def _cb(self, outdata, frames, t, status):
        with self.lock:
            while len(self.pending) < frames and self.queue:
                self.pending = np.concatenate([self.pending, self.queue.popleft()])
        if len(self.pending) >= frames:
            block, self.pending = self.pending[:frames], self.pending[frames:]
        else:
            block = np.concatenate([self.pending, np.zeros(frames - len(self.pending), np.float32)])
            self.pending = np.zeros(0, dtype=np.float32)
            self.levels["under"] += 1
        outdata[:] = block[:, None]

    def close(self):
        try:
            self.stream.stop()
            self.stream.close()
        except Exception:
            pass


class Engine:
    """Mic -> cadeia -> saída principal (ex.: CABLE Input) e, se pedido, retorno no fone (modo teste)."""

    def __init__(self):
        self.chain: VoiceChain | None = None
        self.profile: Profile | None = None
        self.ins = None
        self.main: _Sink | None = None
        self.monitor: _Sink | None = None
        self.levels = {"in": 0.0, "out": 0.0, "drops": 0, "under": 0}

    @property
    def running(self):
        return self.ins is not None

    @property
    def latency_ms(self):
        if not self.running:
            return 0.0
        return (self.ins.latency + self.main.stream.latency) * 1000 + HOP / SR * 1000

    def start(self, dev_in: int, dev_out: int, profile: Profile | None, eq_strength=1.0, nr_strength=1.0,
              gain_db=0.0, makeup_db=8.0, use_nr=True, use_eq=True, use_comp=True, monitor_dev=None,
              mode="auto", tone=None):
        """mode: "auto" (IA se o PC aguentar), "ia" ou "leve" (regra fixa do seu ruído, quase sem CPU)."""
        self.stop()
        self.profile = profile
        chain = VoiceChain(profile, eq_strength=eq_strength, nr_strength=nr_strength,
                           output_gain_db=gain_db, makeup_db=makeup_db,
                           neural_model=None if mode == "leve" else MODEL)
        if mode == "auto" and chain.neural and not _fast_enough(chain):
            chain.downgrade()
        tone = dict(tone or {})
        chain.pitch = PitchShifter(tone.pop("pitch_st", 0.0))
        if "ratio" in tone:   # compressão "de rádio"
            chain.comp.ratio, chain.comp.thr = tone.pop("ratio"), tone.pop("thr", chain.comp.thr)
        chain.tone.set(**tone)
        self.auto = mode == "auto"
        self.slow = 0
        chain.use_nr = use_nr
        chain.use_eq = use_eq and chain.fir is not None
        chain.use_comp = use_comp
        self.chain = chain
        self.levels.update({"in": 0.0, "out": 0.0, "drops": 0, "under": 0})
        self.main = _Sink(dev_out, self.levels)
        try:
            ins = _open_with_fallback(dev_in, "input", self._on_input)
        except Exception:
            self.main.close()
            self.main = None
            raise
        self.ins = ins
        if monitor_dev is not None:
            self.set_monitor(monitor_dev)

    def set_monitor(self, dev):
        """Liga/desliga o retorno no fone sem parar o resto."""
        old, self.monitor = self.monitor, None
        if old is not None:
            old.close()
        if dev is not None and self.running:
            self.monitor = _Sink(dev, self.levels)

    def stop(self):
        if self.ins is not None:
            try:
                self.ins.stop()
                self.ins.close()
            except Exception:
                pass
        for s in (self.main, self.monitor):
            if s is not None:
                s.close()
        self.ins = self.main = self.monitor = None

    def set_eq_strength(self, strength: float):
        if self.chain is not None and self.profile is not None:
            self.chain.set_fir(min_phase_fir(self.profile.freqs, self.profile.gain_db, strength))

    def _on_input(self, indata, frames, t, status):
        x = indata[:, 0]
        t0 = time.perf_counter()
        y = self.chain.process(x).astype(np.float32)
        if self.auto and self.chain.neural:   # vigia: IA travando o áudio? passa pro modo leve sozinho
            self.slow = self.slow + 1 if time.perf_counter() - t0 > 0.006 else max(0, self.slow - 1)
            if self.slow > 15:
                self.chain.downgrade()
        lv = self.levels
        lv["in"] = max(lv["in"] * 0.9, float(np.abs(x).max()))
        lv["out"] = max(lv["out"] * 0.9, float(np.abs(y).max()))
        main, mon = self.main, self.monitor
        if main is not None:
            main.push(y)
        if mon is not None:
            mon.push(y)

class Recorder:
    """Grava N segundos de um mic sem travar a interface; dá o nível e o progresso ao vivo."""

    def __init__(self, device: int, seconds: float):
        self.total = int(seconds * SR)
        self.chunks: list[np.ndarray] = []
        self.count = 0
        self.level = 0.0
        self.stream = sd.InputStream(device=device, samplerate=SR, channels=1, dtype="float32",
                                     callback=self._cb, extra_settings=devices.settings_for(device))
        self.stream.start()

    def _cb(self, indata, frames, t, status):
        x = indata[:, 0].copy()
        self.chunks.append(x)
        self.count += len(x)
        self.level = max(self.level * 0.85, float(np.abs(x).max()))
        if self.count >= self.total:
            raise sd.CallbackStop

    @property
    def progress(self):
        return min(1.0, self.count / self.total)

    @property
    def done(self):
        return not self.stream.active

    def finish(self) -> np.ndarray:
        try:
            self.stream.stop()
            self.stream.close()
        except Exception:
            pass
        data = np.concatenate(self.chunks) if self.chunks else np.zeros(0, np.float32)
        return data[: self.total]
