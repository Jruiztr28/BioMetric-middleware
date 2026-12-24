#!/usr/bin/env bash
# BioMetric - instala lo que necesita el middleware en macOS / Linux (una sola vez).
# Crea un entorno de Python propio en BioMetric/.venv con pyzmq; los lanzadores .sh lo usan solos.
set -e
cd "$(dirname "$0")"
PY="$(command -v python3 || command -v python || true)"
if [ -z "$PY" ]; then
  echo "No encontré Python 3."
  echo "  macOS:  instálalo desde https://www.python.org/downloads/  (o: brew install python)"
  echo "  Ubuntu/Debian:  sudo apt install python3 python3-venv"
  exit 1
fi
echo "Python encontrado: $("$PY" --version)"
if "$PY" -m venv .venv 2>/dev/null && .venv/bin/python -m pip install --upgrade pip pyzmq; then
  echo; echo "Listo: entorno BioMetric/.venv con pyzmq."
else
  rm -rf .venv
  echo "No se pudo crear el entorno .venv (en Ubuntu/Debian: sudo apt install python3-venv)."
  echo "Intento instalar pyzmq para el usuario..."
  "$PY" -m pip install --user pyzmq || "$PY" -m pip install --user --break-system-packages pyzmq
fi
echo
echo "Ahora:"
echo "  Con el traje:  axisneuron-middleware/biometric/iniciar_piloto.sh"
echo "  Sin el traje:  axisneuron-middleware/biometric/probar_sin_traje.sh  (en otra terminal: iniciar_piloto.sh)"
echo "  Con cámara:    MediaPipe/iniciar_mediapipe.sh"
