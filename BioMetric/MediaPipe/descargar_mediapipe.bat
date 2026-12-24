@echo off
REM Descarga MediaPipe para usar la calibracion con camara sin internet (una sola vez, con internet).
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0descargar_mediapipe.ps1"
echo.
pause
