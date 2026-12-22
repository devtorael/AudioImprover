"""Melhorador de voz em tempo real.

    python rodar.py                         pergunta os dispositivos (lembra da última escolha)
    python rodar.py --entrada 3 --saida "CABLE Input"

Lê o mic ruim, aplica redução de ruído + EQ do perfil + compressor e manda o resultado
para a saída escolhida. Com o VB-Cable, escolha "CABLE Input" aqui e "CABLE Output" como
microfone no Discord/jogo. Para se ouvir, escolha o fone como saída (só para testar).

Teclas (digite e aperte Enter):
    b  liga/desliga tudo (comparar original x melhorado)
    r  liga/desliga a redução de ruído
    e  liga/desliga o EQ
    c  liga/desliga o compressor
    s  mostra o nível de entrada/saída
    q  sai
"""
from __future__ import annotations

import argparse
import time
from pathlib import Path

import numpy as np

from audioimprover import devices
from audioimprover.dsp import Profile
from audioimprover.engine import Engine
from audioimprover.paths import PROFILE


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--entrada", help="mic (número ou parte do nome)")
    ap.add_argument("--saida", help="saída (número ou parte do nome), ex.: 'CABLE Input'")
    ap.add_argument("--perfil", type=Path, default=PROFILE)
    ap.add_argument("--forca-eq", type=float, default=1.0, help="0 a 1 (padrão 1)")
    ap.add_argument("--forca-ruido", type=float, default=1.0, help="0 a 1 (padrão 1)")
    ap.add_argument("--ganho", type=float, default=0.0, help="ganho final em dB")
    ap.add_argument("--compensacao", type=float, default=8.0, help="ganho do compressor em dB (padrão 8)")
    ap.add_argument("--segundos", type=float, help="para sozinho depois de N segundos (teste)")
    args = ap.parse_args(argv)

    profile = None
    if args.perfil.exists():
        profile = Profile.load(args.perfil)
        print(f"Perfil carregado: {args.perfil.name} (criado {profile.meta.get('criado', '?')})")
    else:
        print("Sem perfil: rodando só redução de ruído e compressor. Rode calibrar.py para ativar o EQ.")

    cfg = devices.load_config()
    dev_in = devices.find(args.entrada, "input") if args.entrada else None
    dev_out = devices.find(args.saida, "output") if args.saida else None
    if dev_in is None:
        dev_in = devices.choose("input", "Microfone a melhorar:", cfg.get("entrada"))
    if dev_out is None:
        out_hint = cfg.get("saida") or ("CABLE Input" if devices.find("CABLE Input", "output") else None)
        dev_out = devices.choose("output", "Mandar a voz melhorada para:", out_hint)
    devices.save_config(entrada=devices.name_of(dev_in), saida=devices.name_of(dev_out))

    engine = Engine()
    engine.start(dev_in, dev_out, profile, eq_strength=args.forca_eq, nr_strength=args.forca_ruido,
                 gain_db=args.ganho, makeup_db=args.compensacao)
    chain = engine.chain
    levels = engine.levels

    def state():
        on = lambda v: "ON " if v else "off"  # noqa: E731
        if chain.bypass:
            return "ORIGINAL (tudo desligado)"
        return f"MELHORADO  ruído {on(chain.use_nr)} | EQ {on(chain.use_eq)} | compressor {on(chain.use_comp)}"

    def dbfs(v):
        return f"{20 * np.log10(max(v, 1e-6)):6.1f} dBFS"

    try:
        print(f"\nRodando: {devices.name_of(dev_in)}  ->  {devices.name_of(dev_out)}")
        print(f"Atraso aproximado: {engine.latency_ms:.0f} ms")
        print("Teclas: b=original/melhorado  r=ruído  e=EQ  c=compressor  s=níveis  q=sair")
        print(state())
        if args.segundos:
            time.sleep(args.segundos)
            print(f"Entrada {dbfs(levels['in'])}  saída {dbfs(levels['out'])}  "
                  f"descartes {levels['drops']}  falhas {levels['under']}")
            return
        while True:
            try:
                cmd = input("> ").strip().lower()
            except (EOFError, KeyboardInterrupt):
                break
            if cmd == "q":
                break
            elif cmd == "b":
                chain.bypass = not chain.bypass
            elif cmd == "r":
                chain.use_nr = not chain.use_nr
            elif cmd == "e":
                if chain.fir is None:
                    print("Sem perfil de EQ. Rode calibrar.py primeiro.")
                chain.use_eq = chain.fir is not None and not chain.use_eq
            elif cmd == "c":
                chain.use_comp = not chain.use_comp
            elif cmd == "s":
                print(f"Entrada {dbfs(levels['in'])}  saída {dbfs(levels['out'])}  "
                      f"descartes {levels['drops']}  falhas {levels['under']}")
                continue
            print(state())
    finally:
        engine.stop()
    print("Encerrado.")


if __name__ == "__main__":
    main()
