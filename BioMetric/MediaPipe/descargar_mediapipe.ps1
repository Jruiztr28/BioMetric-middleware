# Descarga MediaPipe Pose (tasks-vision 0.10.14 + modelo "full") a biometric\vendor\mediapipe
# para que la calibracion con camara funcione SIN internet. Se corre una sola vez, con internet.
$ErrorActionPreference = "Stop"
$ver  = "0.10.14"
$dest = Join-Path $PSScriptRoot "vendor\mediapipe"
$cdn  = "https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@$ver"
$files = @(
  @("$cdn/vision_bundle.mjs",                        "vision_bundle.mjs"),
  @("$cdn/wasm/vision_wasm_internal.js",             "wasm\vision_wasm_internal.js"),
  @("$cdn/wasm/vision_wasm_internal.wasm",           "wasm\vision_wasm_internal.wasm"),
  @("$cdn/wasm/vision_wasm_nosimd_internal.js",      "wasm\vision_wasm_nosimd_internal.js"),
  @("$cdn/wasm/vision_wasm_nosimd_internal.wasm",    "wasm\vision_wasm_nosimd_internal.wasm"),
  @("https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_full/float16/1/pose_landmarker_full.task", "pose_landmarker_full.task")
)
New-Item -ItemType Directory -Force -Path (Join-Path $dest "wasm") | Out-Null
Remove-Item -ErrorAction SilentlyContinue (Join-Path $dest "version.txt")
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
foreach ($f in $files) {
  $out = Join-Path $dest $f[1]
  Write-Host "Descargando $($f[1]) ..."
  Invoke-WebRequest -Uri $f[0] -OutFile $out -UseBasicParsing
}
Set-Content -Path (Join-Path $dest "version.txt") -Value "tasks-vision $ver"
Write-Host ""
Write-Host "Listo: MediaPipe quedo en $dest. La calibracion con camara ya funciona sin internet."
