@echo off
REM Pruebas SIN camara (datos simulados): 1) precision de los angulos camara -> BVH, 2) la app completa
REM (PLAY, STOP, guardar) en un puerto de prueba. Resultado en prueba_mediapipe.log
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
py --version >nul 2>&1 && (set PY=py) || (set PY=python)
echo == 1. Precision (camara simulada vs cuerpo real) == > prueba_mediapipe.log
%PY% prueba_mediapipe.py >> prueba_mediapipe.log 2>&1
echo. >> prueba_mediapipe.log
echo == 2. App completa (sin camara) == >> prueba_mediapipe.log
%PY% prueba_mediapipe_app.py >> prueba_mediapipe.log 2>&1
type prueba_mediapipe.log
echo.
pause
