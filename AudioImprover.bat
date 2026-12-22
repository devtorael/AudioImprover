@echo off
rem Primeira vez: instala as bibliotecas e cria o atalho "AudioImprover" na Area de Trabalho.
rem Depois disso use o atalho (abre direto a janela, sem prompt de comando).
cd /d "%~dp0"
set "PY=.venv\Scripts\python.exe"
if exist "%PY%" "%PY%" -c "import numpy, scipy, sounddevice, soundfile" 2>nul
if not exist "%PY%" goto instalar
if errorlevel 1 goto instalar
goto abrir

:instalar
call "%~dp0instalar.bat" auto
if errorlevel 1 exit /b 1

:abrir
if not "%~1"=="" goto console
"%PY%" -c "import tkinter" 2>nul
if errorlevel 1 goto console
powershell -NoProfile -Command "$w=New-Object -ComObject WScript.Shell; $l=$w.CreateShortcut([Environment]::GetFolderPath('Desktop')+'\AudioImprover.lnk'); $l.TargetPath='%~dp0.venv\Scripts\pythonw.exe'; $l.Arguments='gui.py'; $l.WorkingDirectory='%~dp0'; $l.IconLocation=$env:SystemRoot+'\System32\SndVol.exe,0'; $l.Description='AudioImprover'; $l.Save()" >nul 2>nul
start "" ".venv\Scripts\pythonw.exe" gui.py
exit /b 0

:console
"%PY%" app.py %*
if errorlevel 1 (
    echo.
    echo O AudioImprover fechou com erro. Tire um print desta janela e mande.
    pause
)
