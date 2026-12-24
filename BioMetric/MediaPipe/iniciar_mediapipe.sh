#!/usr/bin/env bash
# BioMetric - versión SOLO CÁMARA (MediaPipe), sin el traje (macOS / Linux).
# Abre el grabador en http://127.0.0.1:8091. Usa Chrome, Edge o Firefox. Ctrl+C para apagar.
# --- comun: Python y navegador ---------------------------------------------
buscar_python() {
  local d="$1"
  while [ "$d" != "/" ]; do
    if [ -x "$d/.venv/bin/python" ]; then PY="$d/.venv/bin/python"; return 0; fi
    d="$(dirname "$d")"
  done
  PY="$(command -v python3 || command -v python || true)"
  if [ -z "$PY" ]; then
    echo "No encontré Python 3. Instálalo (https://www.python.org/downloads/ o el gestor de paquetes)"
    echo "y luego ejecuta instalar_requisitos.sh en la carpeta BioMetric."
    exit 1
  fi
}
abrir() { (command -v open >/dev/null 2>&1 && open "$1") || (command -v xdg-open >/dev/null 2>&1 && xdg-open "$1") || echo "Abre en el navegador: $1"; }
# ---------------------------------------------------------------------------
cd "$(dirname "$0")"
OUT="${OUT:-$(cd .. && pwd)/BioMetric-Squat-MediaPipe}"
buscar_python "$(pwd)"
pkill -f "app.py --fuente camara" 2>/dev/null; sleep 0.5
(sleep 2; abrir http://127.0.0.1:8091) &
echo "Grabador con cámara en http://127.0.0.1:8091 · deja esta terminal abierta · Ctrl+C para apagar."
"$PY" app.py --fuente camara --out "$OUT" --port 8091
