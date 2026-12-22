"""Menu do AudioImprover (é o que abre ao dar dois cliques no .exe).

Com argumentos funciona como os scripts:  AudioImprover.exe rodar --saida "CABLE Input"
                                          AudioImprover.exe calibrar arquivos ruim.wav bom.wav
"""
from __future__ import annotations

import sys
import traceback
from pathlib import Path

try:
    import calibrar
    import processar_arquivo
    import rodar
    from audioimprover.paths import PROFILE, ROOT
except Exception:  # erro ao carregar: mostra e espera, para a janela não sumir
    traceback.print_exc()
    input("\nO AudioImprover não conseguiu iniciar (erro acima). Tire um print e aperte Enter para fechar.")
    sys.exit(1)

MENU = """
=============== AudioImprover (100% local, sem internet) ===============
  Pasta de dados: {root}
  Perfil: {perfil}

  1  Calibrar gravando os dois microfones aqui        (recomendado)
  2  Calibrar com duas gravações que eu já tenho      (wav/flac/ogg/mp3)
  3  Rodar o melhorador em tempo real
  4  Melhorar um arquivo de áudio (comparar antes x depois)
  0  Sair
"""


def ask_path(msg) -> Path:
    while True:
        s = input(msg).strip().strip('"').strip("'")
        p = Path(s)
        if p.is_file():
            return p
        print("  Arquivo não encontrado. Dica: arraste o arquivo para esta janela e aperte Enter.")


def menu():
    while True:
        print(MENU.format(root=ROOT, perfil="pronto" if PROFILE.exists() else "ainda não calibrado"))
        op = input("Escolha: ").strip()
        try:
            if op == "1":
                calibrar.record_both()
            elif op == "2":
                bad = ask_path("Gravação do mic RUIM (o que você vai usar): ")
                good = ask_path("Gravação do mic BOM (a referência): ")
                calibrar.build(bad, good, 12.0)
            elif op == "3":
                rodar.main([])
            elif op == "4":
                processar_arquivo.main([str(ask_path("Arquivo para melhorar: "))])
            elif op == "0":
                return
        except KeyboardInterrupt:
            print("\nCancelado.")
        except SystemExit:
            pass
        except Exception as e:  # mostra o erro sem fechar a janela
            traceback.print_exc()
            print(f"\nErro: {e}")
        input("\nEnter para voltar ao menu...")


def main():
    args = sys.argv[1:]
    if not args:
        return menu()
    cmd, rest = args[0], args[1:]
    if cmd == "calibrar":
        calibrar.main(rest)
    elif cmd == "rodar":
        rodar.main(rest)
    elif cmd == "processar":
        processar_arquivo.main(rest)
    else:
        print(__doc__)


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, SystemExit):
        raise
    except Exception:
        traceback.print_exc()
        input("\nErro inesperado (acima). Tire um print e aperte Enter para fechar.")
        sys.exit(1)
