# AudioImprover

Faz um microfone ruim soar parecido com um microfone bom, em tempo real. **Tudo roda no seu PC**: não tem
nenhum código de rede, e nenhuma gravação sai da sua máquina.

Como funciona:
1. **Calibração**: você grava o mesmo texto nos dois microfones. O programa compara o timbre médio da voz
   nos dois e calcula a curva de equalização que leva o mic ruim até o som do bom ("EQ matching"). Onde o mic
   ruim não capta nada além de chiado (ex.: agudos de mic Bluetooth), ele não reforça, para não aumentar ruído.
2. **Tempo real** (blocos de 10 ms, ~50 ms de atraso total):
   passa-altas 70 Hz → redução de ruído (filtro de Wiener adaptativo) → EQ casado (FIR de fase mínima)
   → compressor com expansor (abaixa o chiado nas pausas) → limitador.

## Jeito fácil (qualquer PC com Windows)

1. Instale o Python 3.11 ou mais novo (uma vez), no PowerShell: `winget install Python.Python.3.11`
2. Descompacte `AudioImprover-portatil.zip` numa pasta qualquer.
3. Dê dois cliques em `AudioImprover.bat` (só na primeira vez). Ele instala as bibliotecas (~1 min), cria o atalho
   **AudioImprover** na Área de Trabalho e abre a janela. Daí em diante use o atalho: abre direto, sem prompt.

Na janela:
- **Calibrar**: em cada fone (RUIM e BOM) escolha o microfone e clique em **Gravar**, ou **Anexar áudio** que você
  já gravou (wav, mp3, m4a do Gravador de Som, flac, ogg). **Ouvir** toca o áudio; **Inverter** troca bom e ruim.
  Depois clique em **Gerar perfil**.
- **Usar**: escolha o microfone e para onde mandar a voz, ajuste os efeitos e clique em **Ligar**.
  **Ouvir original** alterna entre a voz original e a melhorada.

Não existe `.exe`: o Controle Inteligente de Aplicativos do Windows 11 bloqueia programas novos sem assinatura
digital, e o Python oficial é assinado.
Gravações, perfil e configurações ficam na própria pasta. Para levar a calibração para outro PC, copie a pasta `perfil`.

## Instalação manual

```powershell
cd C:\Users\devto\AudioImprover
py -3.11 -m venv .venv
.\.venv\Scripts\python -m pip install --use-feature=truststore -r requirements.txt
```

Para outros programas (Discord, jogos) usarem a voz melhorada, instale o **VB-Cable**
(https://vb-audio.com/Cable/, gratuito, roda local). Ele cria um "cabo" virtual: o AudioImprover manda a voz para
`CABLE Input` e você escolhe `CABLE Output` como microfone no Discord/jogo.

## 1. Calibrar

```powershell
.\.venv\Scripts\python calibrar.py gravar
```

O programa pede um mic por vez: primeiro o **ruim** (o que você vai usar), depois o **bom**. Em cada um:
4 s de silêncio e depois a leitura de um texto curto. Use a mesma distância da boca nos dois.
Se trocar de fone no meio, ele relê a lista de dispositivos.

Já tem as gravações? (wav, flac, ogg ou mp3; mesmo texto nos dois):

```powershell
.\.venv\Scripts\python calibrar.py arquivos ruim.wav bom.wav
```

Saída em `perfil/`: `perfil.npz` (usado pelo programa), `curva.png` (o gráfico da correção) e
`equalizer_apo.txt` (a mesma curva para o Equalizer APO, se um dia quiser usar sem este programa).

## 2. Rodar

```powershell
.\.venv\Scripts\python rodar.py
```

Escolha o mic e a saída (ele lembra da última escolha). Para **se ouvir** e ajustar, escolha o seu fone como
saída. Para usar de verdade, escolha `CABLE Input`.

Comandos (digite e aperte Enter): `b` original x melhorado, `r` redução de ruído, `e` EQ, `c` compressor,
`s` níveis, `q` sair.

Ajustes úteis:
- `--forca-eq 0.6`: correção mais suave (0 a 1).
- `--forca-ruido 0.7`: redução de ruído mais leve, se a voz ficar "robótica".
- `--compensacao 4`: menos ganho do compressor, se o volume ficar alto demais.

Comparar antes x depois numa gravação:

```powershell
.\.venv\Scripts\python processar_arquivo.py gravacoes\ruim.wav
```

## Dicas
- No Windows, deixe o volume do mic de modo que a voz normal não estoure (o `calibrar` avisa).
- Desligue "melhorias de áudio" do mic no Windows e a supressão de ruído do Discord, para não processar duas vezes.
- Com a placa RTX dá para usar o **NVIDIA Broadcast** só para o ruído (também local): escolha o mic
  `NVIDIA Broadcast` como entrada aqui e desligue o nosso ruído com `r`.
- Mic Bluetooth em modo chamada grava só até 8 kHz: o EQ melhora o corpo e a clareza, mas não recria os agudos.

## Privacidade
- Sem rede: o código só usa numpy, scipy, sounddevice e soundfile. Dá para conferir rodando com a internet
  desligada, ou bloqueando o Python da `.venv` no Firewall do Windows.
- `gravacoes/`, `perfil/` e `config.json` ficam fora do git (`.gitignore`). Pode apagar `gravacoes/` depois de
  calibrar: o perfil não guarda a sua voz, só a curva de EQ e o espectro médio do ruído de fundo.

## Testes

```powershell
.\.venv\Scripts\python -m tests.test_dsp
```
