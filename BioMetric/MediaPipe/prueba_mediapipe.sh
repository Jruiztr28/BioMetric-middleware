#!/usr/bin/env bash
# Pruebas de la versión de cámara sin cámara (macOS / Linux).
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
buscar_python "$(pwd)"
{ echo '== 1. Precisión (cámara simulada vs cuerpo real) =='; PYTHONIOENCODING=utf-8 "$PY" prueba_mediapipe.py
  echo; echo '== 2. App completa (sin cámara) =='; PYTHONIOENCODING=utf-8 "$PY" prueba_mediapipe_app.py; } 2>&1 | tee prueba_mediapipe.log
