@echo off
chcp 65001 >nul
REM ==========================================================================
REM  BioMetric - instala lo que necesita el middleware (una sola vez).
REM ==========================================================================
cd /d "%~dp0"
set "PY="
py -3 -c "import sys" >nul 2>&1 && set "PY=py -3"
if not defined PY python -c "import sys" >nul 2>&1 && set "PY=python"
if not defined PY goto sinpython
echo Python encontrado:
%PY% --version
echo.
echo Instalando pyzmq (para recibir el traje por ZeroMQ)...
%PY% -m pip install --upgrade pyzmq
if errorlevel 1 goto error
echo.
echo  Listo. Ahora:
echo   - Con el traje:  axisneuron-middleware\biometric\iniciar_piloto.bat
echo   - Sin el traje:  axisneuron-middleware\biometric\probar_sin_traje.bat y luego iniciar_piloto.bat
echo   - Con camara:    MediaPipe\iniciar_mediapipe.bat
echo.
pause
exit /b
:sinpython
echo.
echo  No encontre Python 3 en este computador.
echo  Instalalo desde https://www.python.org/downloads/ marcando la casilla
echo  "Add python.exe to PATH", cierra esta ventana y vuelve a abrir este archivo.
echo.
start "" https://www.python.org/downloads/
pause
exit /b
:error
echo.
echo  No se pudo instalar pyzmq. Revisa la conexion a internet y vuelve a intentarlo.
pause
