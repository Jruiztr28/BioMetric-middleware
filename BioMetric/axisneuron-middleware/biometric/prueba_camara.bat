@echo off
REM Prueba de la calibracion con camara SIN traje y SIN camara (datos simulados).
cd /d "%~dp0\.."
set PYTHONIOENCODING=utf-8
py --version >nul 2>&1 && (set PY=py) || (set PY=python)
%PY% biometric\prueba_camara.py > biometric\prueba_camara.log 2>&1
type biometric\prueba_camara.log
echo.
pause
