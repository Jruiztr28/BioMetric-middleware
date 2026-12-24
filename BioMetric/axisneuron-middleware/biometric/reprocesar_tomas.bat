@echo off
REM Reprocesa TODAS las tomas guardadas: agrega _angles.csv / _angles101.csv, corrige el
REM Frame Time de los .bvh, quita el aviso falso de "índice de frame" y actualiza dataset_index.csv.
REM El resultado queda también en biometric\reprocesar_tomas.log
cd /d "%~dp0\.."
set PYTHONIOENCODING=utf-8
py --version >nul 2>&1 && (set PY=py) || (set PY=python)
%PY% biometric\kinematics.py "..\BioMetric-Squat" > biometric\reprocesar_tomas.log 2>&1
type biometric\reprocesar_tomas.log
echo.
pause
