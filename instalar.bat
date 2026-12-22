@echo off
rem Prepara o AudioImprover neste PC (uma vez). Precisa do Python 3.11 ou mais novo.
cd /d "%~dp0"
if not exist "requirements.txt" (
    echo Esta pasta esta incompleta. Clique com o botao direito no zip, "Extrair tudo",
    echo e abra o AudioImprover.bat de dentro da pasta extraida.
    goto fim_erro
)
where py >nul 2>nul
if errorlevel 1 (
    echo Python nao encontrado. Instale com o comando abaixo no PowerShell,
    echo feche e abra esta pasta de novo:
    echo     winget install Python.Python.3.11
    goto fim_erro
)
echo Instalando as bibliotecas de audio (so na primeira vez, ~1 minuto)...
if not exist ".venv\Scripts\python.exe" py -3 -m venv .venv
if not exist ".venv\Scripts\python.exe" (
    echo Nao consegui criar o ambiente do Python. Veja o erro acima.
    goto fim_erro
)
rem Usa os certificados do Windows (funciona com antivirus que inspeciona HTTPS)
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -q --retries 1 --use-feature=truststore -r requirements.txt
".venv\Scripts\python.exe" -c "import numpy, scipy, sounddevice, soundfile" 2>nul
if errorlevel 1 ".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -q --retries 1 -r requirements.txt
".venv\Scripts\python.exe" -c "import numpy, scipy, sounddevice, soundfile"
if errorlevel 1 (
    echo.
    echo Falhou ao instalar as bibliotecas. Tire um print desta janela e mande.
    goto fim_erro
)
echo Instalacao pronta!
if "%~1"=="" (
    echo Agora abra o AudioImprover.bat
    pause
)
exit /b 0

:fim_erro
pause
exit /b 1
