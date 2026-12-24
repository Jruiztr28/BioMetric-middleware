@echo off
REM Simula el traje: el muñeco queda de pie y hace UNA sentadilla cada vez que se presiona Enter en su ventana.
REM Usar junto con iniciar_piloto.bat para probar todo sin el Perception Neuron.
REM IMPORTANTE: cerrar Axis Neuron mientras se usa (el simulador envia al mismo puerto 7002 que Axis Neuron).
cd /d "%~dp0\.."
REM Usa el lanzador "py" de Windows si existe; si no, "python". (El alias de la Microsoft Store engaña a "python --version".)
py --version >nul 2>&1 && (set PY=py) || (set PY=python)
start "Simulador del traje" cmd /k %PY% biometric\simulate_axis.py --port 7002 --calc-port 7006
