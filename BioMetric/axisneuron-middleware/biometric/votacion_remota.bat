@echo off
REM ==========================================================================
REM  BioMetric - votacion remota de fisioterapeutas (programa aparte)
REM  Abrir DESPUES de iniciar_piloto.bat. Si se cierra, la grabacion sigue igual.
REM  Para fisios fuera del laboratorio: poner cloudflared.exe en esta carpeta.
REM ==========================================================================
cd /d "%~dp0\.."
py --version >nul 2>&1 && (set PY=py) || (set PY=python)
start "Votacion remota BioMetric" cmd /k %PY% biometric\vote.py
