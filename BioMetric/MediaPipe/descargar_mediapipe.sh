#!/usr/bin/env bash
# Descarga MediaPipe Pose (tasks-vision 0.10.14 + modelo "full") a vendor/mediapipe para trabajar SIN internet.
# Se corre una sola vez, con internet (macOS / Linux; equivale a descargar_mediapipe.bat).
set -e
cd "$(dirname "$0")"
VER=0.10.14
DEST=vendor/mediapipe
CDN="https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@$VER"
mkdir -p "$DEST/wasm"; rm -f "$DEST/version.txt"
bajar() { echo "Descargando $2 ..."; curl -fL --retry 2 -o "$DEST/$2" "$1"; }
bajar "$CDN/vision_bundle.mjs" vision_bundle.mjs
for f in vision_wasm_internal.js vision_wasm_internal.wasm vision_wasm_nosimd_internal.js vision_wasm_nosimd_internal.wasm; do bajar "$CDN/wasm/$f" "wasm/$f"; done
bajar "https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_full/float16/1/pose_landmarker_full.task" pose_landmarker_full.task
echo "tasks-vision $VER" > "$DEST/version.txt"
echo; echo "Listo: MediaPipe quedó en $(pwd)/$DEST. Ya funciona sin internet."
