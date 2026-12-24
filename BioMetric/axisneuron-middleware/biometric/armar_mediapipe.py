#!/usr/bin/env python3
"""
Arma (o actualiza) la carpeta de la versión SOLO CÁMARA a partir de este repositorio.

La versión de cámara usa el mismo código que la del traje (app.py con --fuente camara), así que no se
mantiene una copia aparte: este script copia a la carpeta destino solo lo que hace falta, plana y sin
nada de Axis Neuron (main.py, simulador, lanzadores del traje), más los lanzadores de MediaPipe/.

Uso (desde axisneuron-middleware):
    py biometric\\armar_mediapipe.py                 -> ..\\MediaPipe  (BioMetric\\MediaPipe)
    py biometric\\armar_mediapipe.py D:\\otra\\carpeta
o doble clic en biometric\\armar_mediapipe.bat. Las tomas (BioMetric-Squat-MediaPipe) no se tocan.
"""
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent            # .../axisneuron-middleware/biometric
REPO = HERE.parent
CODE = ["app.py", "app.html", "pose_bvh.py", "pose_cam.js", "kinematics.py", "camcalib.py", "player.js", "logo.js",
        "camara.js", "vote.py", "vote.html", "prueba_camara.py", "prueba_mediapipe.py", "prueba_mediapipe_app.py",
        "descargar_mediapipe.bat", "descargar_mediapipe.ps1"]


def main():
    dest = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else (REPO.parent / "MediaPipe")
    dest.mkdir(parents=True, exist_ok=True)
    n = 0
    for name in CODE:
        shutil.copy2(HERE / name, dest / name)
        n += 1
    for f in sorted((REPO / "MediaPipe").iterdir()):
        if f.is_file():
            shutil.copy2(f, dest / f.name)
            n += 1
    vend = HERE / "vendor" / "mediapipe"
    if vend.is_dir() and not (dest / "vendor" / "mediapipe" / "version.txt").exists():
        shutil.copytree(vend, dest / "vendor" / "mediapipe", dirs_exist_ok=True)
        print("  + MediaPipe sin internet (vendor/mediapipe)")
    print(f"Listo: {n} archivos en {dest}")
    print("Para grabar: doble clic en iniciar_mediapipe.bat (http://127.0.0.1:8091).")


if __name__ == "__main__":
    main()
