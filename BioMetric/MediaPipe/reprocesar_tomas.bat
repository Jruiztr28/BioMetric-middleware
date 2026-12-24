@echo off
REM Reprocesa todas las tomas de BioMetric-Squat-MediaPipe (angulos, indice). Log en reprocesar_tomas.log
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
py --version >nul 2>&1 && (set PY=py) || (set PY=python)
%PY% kinematics.py "..\BioMetric-Squat-MediaPipe" > reprocesar_tomas.log 2>&1
type reprocesar_tomas.log
echo.
pause
