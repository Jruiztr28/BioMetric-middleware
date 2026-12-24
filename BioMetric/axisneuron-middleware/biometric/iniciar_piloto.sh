#!/usr/bin/env bash
# BioMetric - arranque del piloto en macOS / Linux (equivale a iniciar_piloto.bat).
# Abre el middleware BVH, el de Calculation Data (opcional) y el grabador en http://127.0.0.1:8090.
# Ctrl+C (o cerrar la terminal) apaga todo.

# ---- Configuración -------------------------------------------------------
UDP_BVH=7002          # ClientPort del BVH en Axis Neuron (Settings > Broadcasting)
UDP_CALC=7006         # ClientPort de Calculation Data; dejar vacío (UDP_CALC=) si no se usa
# Carpeta de las tomas (por defecto BioMetric/BioMetric-Squat)
OUT="${OUT:-$(cd "$(dirname "$0")/../.." && pwd)/BioMetric-Squat}"
# --------------------------------------------------------------------------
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
pkill -f "main.py --udp-port $UDP_BVH" 2>/dev/null
[ -n "$UDP_CALC" ] && pkill -f "main.py --udp-port $UDP_CALC" 2>/dev/null
pkill -f "biometric/app.py --out" 2>/dev/null
sleep 0.5
PIDS=()
trap 'kill "${PIDS[@]}" 2>/dev/null' EXIT INT TERM
HIER=()
[ -f biometric/esqueleto_axis.bvh ] && HIER=(--hierarchy biometric/esqueleto_axis.bvh)
"$PY" main.py --udp-port $UDP_BVH "${HIER[@]}" > biometric/middleware_bvh.log 2>&1 & PIDS+=($!)
CALC=()
if [ -n "$UDP_CALC" ]; then
  "$PY" main.py --udp-port $UDP_CALC --zmq-bind 'tcp://*:5557' --http-port 8081 > biometric/middleware_calc.log 2>&1 & PIDS+=($!)
  CALC=(--calc-endpoint tcp://127.0.0.1:5557)
fi
sleep 2
(sleep 2; abrir http://127.0.0.1:8090) &
echo "Middleware corriendo (registros en biometric/middleware_*.log). Grabador en http://127.0.0.1:8090"
echo "Deja esta terminal abierta mientras grabas. Ctrl+C para apagar todo."
"$PY" biometric/app.py --out "$OUT" "${CALC[@]}"
