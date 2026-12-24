@echo off
REM ==========================================================================
REM  BioMetric - version SOLO CAMARA (MediaPipe), sin el traje. Doble clic.
REM  Abre el grabador en http://127.0.0.1:8091 (el del traje usa el 8090).
REM ==========================================================================
REM Carpeta de las tomas: aparte de las del traje (BioMetric-Squat)
set OUT=%~dp0..\BioMetric-Squat-MediaPipe

taskkill /FI "WINDOWTITLE eq BioMetric camara*" /T /F >nul 2>&1
cd /d "%~dp0"
REM Usa el lanzador "py" de Windows si existe; si no, "python".
py --version >nul 2>&1 && (set PY=py) || (set PY=python)
start "BioMetric camara" cmd /k %PY% app.py --fuente camara --out "%OUT%" --port 8091
timeout /t 2 /nobreak >nul
start "" http://127.0.0.1:8091
