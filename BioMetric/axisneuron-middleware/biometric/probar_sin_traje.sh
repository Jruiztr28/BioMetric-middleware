#!/usr/bin/env bash
# Simula el traje (macOS / Linux): el muñeco queda de pie y hace UNA sentadilla cada vez que presionas Enter aquí.
# Úsalo junto con iniciar_piloto.sh (en otra terminal). Envía al puerto 7002, como Axis Neuron.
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
cd "$(dirname "$0")/.."
buscar_python "$(pwd)"
"$PY" biometric/simulate_axis.py --port 7002 --calc-port 7006
