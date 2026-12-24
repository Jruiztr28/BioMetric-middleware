@echo off
REM Arma o actualiza la carpeta BioMetric\MediaPipe (version solo camara) con el codigo de este repositorio.
cd /d "%~dp0\.."
py --version >nul 2>&1 && (set PY=py) || (set PY=python)
%PY% biometric\armar_mediapipe.py
echo.
pause
