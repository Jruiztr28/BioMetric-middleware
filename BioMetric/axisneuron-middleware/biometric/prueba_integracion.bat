@echo off
REM Prueba sin el traje: simulador -> middleware -> grabador -> avisos de calibración.
REM Usa puertos de prueba y una carpeta temporal: no toca BioMetric-Squat.
REM El resultado queda también en biometric\prueba_integracion.log
cd /d "%~dp0\.."
set PYTHONIOENCODING=utf-8
py --version >nul 2>&1 && (set PY=py) || (set PY=python)
%PY% biometric\prueba_integracion.py > biometric\prueba_integracion.log 2>&1
type biometric\prueba_integracion.log
echo.
pause
