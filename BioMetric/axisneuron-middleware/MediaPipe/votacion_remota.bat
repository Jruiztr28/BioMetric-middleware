@echo off
REM BioMetric (solo camara) - votacion remota de fisioterapeutas. Abrir DESPUES de iniciar_mediapipe.bat.
REM Para fisios fuera del laboratorio: poner cloudflared.exe en esta carpeta.
cd /d "%~dp0"
py --version >nul 2>&1 && (set PY=py) || (set PY=python)
start "Votacion remota BioMetric" cmd /k %PY% vote.py
