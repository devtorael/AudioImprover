"""Passa uma gravação pela mesma cadeia do tempo real, para comparar antes x depois.

    python processar_arquivo.py gravacoes/ruim.wav            -> gravacoes/ruim_melhorado.wav
"""
from __future__ import annotations

import argparse
from pathlib import Path

import soundfile as sf

from audioimprover.audioio import load_audio
from audioimprover.dsp import SR, Profile, VoiceChain, to_mono_48k
from audioimprover.paths import MODEL, PROFILE


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("entrada", type=Path)
    ap.add_argument("saida", type=Path, nargs="?")
    ap.add_argument("--perfil", type=Path, default=PROFILE)
    ap.add_argument("--forca-eq", type=float, default=1.0)
    ap.add_argument("--forca-ruido", type=float, default=1.0)
    args = ap.parse_args(argv)

    profile = Profile.load(args.perfil) if args.perfil.exists() else None
    x, sr = load_audio(args.entrada)
    x = to_mono_48k(x, sr)
    y = VoiceChain(profile, args.forca_eq, args.forca_ruido, neural_model=MODEL).process_signal(x)
    out = args.saida or args.entrada.with_name(args.entrada.stem + "_melhorado.wav")
    sf.write(out, y, SR)
    print(f"Salvo em {out}")


if __name__ == "__main__":
    main()
