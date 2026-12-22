"""Calibração: compara o mic ruim com o mic bom e gera o perfil de correção.

    python calibrar.py gravar                    grava os dois mics aqui mesmo (recomendado)
    python calibrar.py arquivos ruim.wav bom.wav usa gravações que você já fez (wav/flac/ogg/mp3)

Saída em perfil/: perfil.npz (usado pelo rodar.py), equalizer_apo.txt e curva.png.
"""
from __future__ import annotations

import argparse
import time
from pathlib import Path

import numpy as np
import soundfile as sf

from audioimprover import devices
from audioimprover.audioio import load_audio
from audioimprover.dsp import SR, Profile, fir_response_db, match_eq, min_phase_fir, noise_profile
from audioimprover.paths import PROFILE_DIR as OUT_DIR
from audioimprover.paths import REC_DIR

TEXTO = """
  "Olá, estou testando o meu microfone. O sapo sapeca saltou sobre a cerca,
   e o chiado do chuveiro chamou a atenção do Zé. Três tigres tristes trocaram
   figurinhas, enquanto o rato roeu a roupa do rei de Roma. Um, dois, três,
   quatro, cinco, seis, sete, oito, nove, dez. Agora vou falar baixinho...
   e agora vou falar com a minha voz normal de jogo, como se estivesse chamando
   meu time pra atacar!"
"""

PROFILE_VERSION = 2   # 2: correção em 1/6 de oitava, até +18 dB
SILENCE_S = 4
SPEECH_S = 25


def countdown(msg, s=3):
    for i in range(s, 0, -1):
        print(f"\r{msg} {i}...", end="", flush=True)
        time.sleep(1)
    print(f"\r{msg} AGORA!      ")


def record(device: int, seconds: float) -> np.ndarray:
    import sounddevice as sd
    x = sd.rec(int(seconds * SR), samplerate=SR, channels=1, dtype="float32",
               device=device, extra_settings=devices.extra_settings())
    sd.wait()
    return x[:, 0]


def level_message(x) -> tuple[bool, str]:
    """(ok, mensagem) sobre o volume de uma gravação."""
    peak = float(np.max(np.abs(x))) if len(x) else 0.0
    if peak > 0.99:
        return False, "O áudio estourou. Baixe o volume do microfone no Windows e grave de novo."
    if peak < 0.02:
        return False, "Ficou muito baixo. Aumente o volume do microfone no Windows ou fale mais perto."
    return True, f"Nível ok (pico {20 * np.log10(peak):.0f} dBFS)."


def check_level(x, label):
    ok, msg = level_message(x)
    print(f"  {'' if ok else '! '}{label}: {msg}")


BANDS = [(60, 250, "Graves"), (250, 800, "Corpo"), (800, 2500, "Médios"),
         (2500, 6000, "Presença / clareza"), (6000, 12000, "Brilho / ar")]


def band_summary(p: Profile) -> list[tuple[str, float]]:
    return [(name, float(p.gain_db[(p.freqs >= lo) & (p.freqs < hi)].mean())) for lo, hi, name in BANDS]


def record_mic(label: str, suggestion=None) -> tuple[Path, str]:
    input(f"\n=== Mic {label.upper()} ===\nConecte o fone do mic {label} e aperte Enter.")
    devices.refresh()
    dev = devices.choose("input", f"Qual é o microfone {label}?", suggestion)
    print("\nPrimeiro: SILÊNCIO total por alguns segundos (para medir o ruído de fundo).")
    countdown("Fique quieto em")
    silence = record(dev, SILENCE_S)
    print("\nAgora leia o texto abaixo em voz normal, do jeito que você fala jogando:")
    print(TEXTO)
    countdown("Comece a ler em")
    speech = record(dev, SPEECH_S)
    print("Pronto.")
    audio = np.concatenate([silence, speech])
    check_level(audio, f"mic {label}")
    REC_DIR.mkdir(exist_ok=True)
    path = REC_DIR / f"{label}.wav"
    sf.write(path, audio, SR)
    return path, devices.name_of(dev)


def build(bad_path: Path, good_path: Path, max_boost: float = 18.0, verbose: bool = True) -> Profile:
    bad, bad_sr = load_audio(bad_path)
    good, good_sr = load_audio(good_path)
    freqs, gain, info = match_eq(bad, bad_sr, good, good_sr, max_boost=max_boost)
    noise = noise_profile(bad, bad_sr)
    profile = Profile(freqs, gain, noise, {
        "ruim": bad_path.name, "bom": good_path.name, **info,
        "criado": time.strftime("%Y-%m-%d %H:%M"), "versao": PROFILE_VERSION,
    })
    OUT_DIR.mkdir(exist_ok=True)
    profile.save(OUT_DIR / "perfil.npz")
    (OUT_DIR / "equalizer_apo.txt").write_text(profile.equalizer_apo(), encoding="utf-8")
    if verbose:
        plot(profile)
        summary(profile)
    return profile


def summary(p: Profile):
    print("\nCorreção aprendida (o que o mic ruim precisa para soar como o bom):")
    for name, v in band_summary(p):
        print(f"  {name:<19} {v:+5.1f} dB")
    print(f"  SNR do mic ruim na faixa da voz: {p.meta.get('snr_ruim_db', 0):.0f} dB")
    print(f"\nPerfil salvo em {OUT_DIR / 'perfil.npz'}")
    print(f"Curva para Equalizer APO em {OUT_DIR / 'equalizer_apo.txt'}")


def plot(p: Profile):
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        return
    h = min_phase_fir(p.freqs, p.gain_db)
    f = np.geomspace(40, 20000, 400)
    fig, ax = plt.subplots(figsize=(9, 4))
    ax.semilogx(f, np.interp(f, p.freqs, p.gain_db), label="curva desejada", lw=2)
    ax.semilogx(f, fir_response_db(h, f), "--", label="filtro aplicado")
    ax.axhline(0, color="gray", lw=0.8)
    ax.set_xlabel("Frequência (Hz)")
    ax.set_ylabel("Ganho (dB)")
    ax.set_title("Correção do mic ruim -> mic bom")
    ax.grid(True, which="both", alpha=0.3)
    ax.legend()
    fig.tight_layout()
    fig.savefig(OUT_DIR / "curva.png", dpi=110)
    plt.close(fig)
    print(f"Gráfico em {OUT_DIR / 'curva.png'}")


def record_both(max_boost=12.0):
    cfg = devices.load_config()
    print("Vamos gravar o mesmo texto nos dois microfones, um de cada vez.")
    print("Use o mesmo lugar, a mesma distância da boca e o mesmo jeito de falar nos dois.")
    bad, bad_name = record_mic("ruim", cfg.get("entrada"))
    good, _ = record_mic("bom")
    devices.save_config(entrada=bad_name)
    build(bad, good, max_boost)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("gravar", help="grava os dois microfones e calibra")
    a = sub.add_parser("arquivos", help="calibra a partir de duas gravações")
    a.add_argument("ruim", type=Path, help="gravação com o mic ruim (o que você vai usar)")
    a.add_argument("bom", type=Path, help="gravação com o mic bom (a referência)")
    ap.add_argument("--reforco-max", type=float, default=18.0, help="reforço máximo em dB (padrão 18)")
    args = ap.parse_args(argv)

    if args.cmd == "gravar":
        record_both(args.reforco_max)
    else:
        build(args.ruim, args.bom, args.reforco_max)


if __name__ == "__main__":
    main()
