@echo off
REM ==========================================================================
REM  BioMetric - arranque del piloto (doble clic)
REM  Abre: middleware BVH, middleware Calculation Data (opcional) y el grabador.
REM ==========================================================================

REM ---- Configuración -------------------------------------------------------
REM Puerto al que Axis Neuron ENVIA el BVH: Settings > Broadcasting > BVH > "ClientPort".
REM (El "ServerPort", 7001, lo ocupa el propio Axis Neuron: no usarlo aqui.)
set UDP_BVH=7002
REM Puerto al que Axis Neuron envia Calculation Data: Broadcasting > Calculation > "ClientPort".
REM Dejar vacio (set UDP_CALC=) si no se usa.
set UDP_CALC=7006
REM Carpeta donde se guardan las tomas (por defecto, al lado de axisneuron-middleware)
set OUT=%~dp0..\..\BioMetric-Squat
REM --------------------------------------------------------------------------

REM Cierra ventanas de una ejecucion anterior (si no, los puertos 5556/5557/8090 quedan ocupados)
taskkill /FI "WINDOWTITLE eq Middleware BVH*" /T /F >nul 2>&1
taskkill /FI "WINDOWTITLE eq Middleware CALC*" /T /F >nul 2>&1
taskkill /FI "WINDOWTITLE eq BioMetric grabador*" /T /F >nul 2>&1

cd /d "%~dp0\.."
REM Usa el lanzador "py" de Windows si existe; si no, "python". (El alias de la Microsoft Store engaña a "python --version".)
py --version >nul 2>&1 && (set PY=py) || (set PY=python)

REM Si existe biometric\esqueleto_axis.bvh (exportado desde Axis Neuron), el visor usa ese esqueleto real.
set HIER=
if exist "biometric\esqueleto_axis.bvh" set HIER=--hierarchy biometric\esqueleto_axis.bvh

start "Middleware BVH" cmd /k %PY% main.py --udp-port %UDP_BVH% %HIER%
if defined UDP_CALC start "Middleware CALC" cmd /k %PY% main.py --udp-port %UDP_CALC% --zmq-bind tcp://*:5557 --http-port 8081

timeout /t 2 /nobreak >nul

if defined UDP_CALC (
  start "BioMetric grabador" cmd /k %PY% biometric\app.py --out "%OUT%" --calc-endpoint tcp://127.0.0.1:5557
) else (
  start "BioMetric grabador" cmd /k %PY% biometric\app.py --out "%OUT%"
)

timeout /t 2 /nobreak >nul
start "" http://127.0.0.1:8090
