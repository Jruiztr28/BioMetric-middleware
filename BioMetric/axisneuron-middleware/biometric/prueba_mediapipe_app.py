#!/usr/bin/env python3
"""
Prueba de integración de la versión SOLO CÁMARA, sin cámara: puntos de MediaPipe simulados ->
POST /api/pose -> app.py (--fuente camara) -> PLAY / STOP -> guardar.

Un hilo hace de navegador: genera cuadros de MediaPipe (worldLandmarks + visibilidad) a 30 por segundo,
en tiempo real, a partir del mismo cuerpo simulado de prueba_camara.py (con ruido y la cámara girada) y
los manda en lotes cada 100 ms, igual que pose_cam.js. La persona: quieta, una sentadilla de prueba
(la app aprende profundidad, nivelación y huesos), quieta; PLAY; una sentadilla; STOP; guardar.

No guarda nada en BioMetric-Squat-MediaPipe: usa una carpeta temporal que borra al final.

Uso:  py prueba_mediapipe_app.py      (o doble clic en prueba_mediapipe.bat, que corre las dos pruebas)
"""
import csv
import json
import random
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import camcalib as cc  # noqa: E402
import pose_bvh  # noqa: E402
import prueba_camara as pc  # noqa: E402

PY = sys.executable
APP = 8098
BASE = f"http://127.0.0.1:{APP}"
SQUAT_S = 3.0          # una sentadilla del cuerpo simulado dura ~3 s (de pie -> abajo -> de pie)


def post(path, payload=None, timeout=30):
    req = urllib.request.Request(BASE + path, data=json.dumps(payload or {}).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        return json.load(e)


def get(path, raw=False):
    with urllib.request.urlopen(BASE + path, timeout=30) as r:
        return r.read().decode("utf-8") if raw else json.load(r)


class FakeBrowser(threading.Thread):
    """Hace de pose_cam.js: cuadros a 30/s, enviados en lotes cada 100 ms."""

    def __init__(self):
        super().__init__(daemon=True)
        conv = pose_bvh.PoseToBVH()
        self.names = [f"{j['name']}_{c}" for j in conv.joints for c in j["channels"]]
        self.skel = cc.Skeleton(conv.joints, self.names)
        pc.set_routine(None)
        self.t_stand = pc.READ_S + pc.PREP_S + 2.0                     # «quieto»: de pie
        self.t_squat = pc.STEPS.index("sentadillas") * pc.STEP_S + pc.READ_S + pc.PREP_S
        self.squat_at = None
        self.rng = random.Random(3)
        self.stop = threading.Event()
        self.sent = 0

    def squat(self):
        self.squat_at = time.time()

    def body_time(self, now):
        if self.squat_at is not None and 0 <= now - self.squat_at <= SQUAT_S:
            return self.t_squat + (now - self.squat_at)
        return self.t_stand

    def run(self):
        batch, last_send, nxt = [], time.time(), time.time()
        while not self.stop.is_set():
            now = time.time()
            if now >= nxt:
                nxt += 1 / 30
                row = pc.true_row(self.skel, self.names, self.body_time(now))
                w, v, _ = pc.cam_landmarks(self.skel, row, self.rng)
                batch.append({"t": round(now, 4), "w": [[round(x, 4) for x in p] for p in w], "v": v})
            if now - last_send >= 0.1 and batch:
                try:
                    post("/api/pose", {"frames": batch, "client": {"fps": 30, "delegate": "simulada"}})
                    self.sent += len(batch)
                except OSError:
                    pass
                batch, last_send = [], now
            time.sleep(0.004)


def main():
    out = Path(tempfile.mkdtemp(prefix="biometric_mp_prueba_"))
    (out / "PRUEBA").mkdir()
    (out / "PRUEBA" / "sujeto.json").write_text(json.dumps(
        {"id": "PRUEBA", "consent": "Sí", "sex": "Masculino", "age_years": 25, "height_cm": 174,
         "weight_kg": 70, "upper_leg_cm": 42, "lower_leg_cm": 42, "foot_cm": 26}), encoding="utf-8")
    app = subprocess.Popen([PY, str(HERE / "app.py"), "--fuente", "camara", "--out", str(out), "--port", str(APP),
                            "--vote-admin", "http://127.0.0.1:9"], cwd=str(HERE),
                           stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
    fb = FakeBrowser()
    checks = []
    try:
        time.sleep(2.0)
        sc = get("/api/schema")
        checks.append(("la app arranca en modo cámara (v12)", sc.get("source") == "camara" and sc["version"].startswith("v12")))
        page = get("/", raw=True)
        checks.append(("la página se sirve en modo cámara (con pose_cam.js)",
                       'data-src="camara"' in page and "/pose_cam.js" in page))
        r = post("/api/start", {"subject": "PRUEBA", "condition": "CORRECTA", "operator": "prueba"})
        checks.append(("sin cámara no deja grabar", r.get("ok") is False and "cámara" in (r.get("error") or "")))
        fb.start()
        print("   persona quieta 5 s, una sentadilla de prueba y quieta otra vez (la app aprende la cámara)…")
        time.sleep(5.0)
        fb.squat()
        time.sleep(SQUAT_S + 4.0)
        st = get("/api/status")["streams"]["bvh"]
        cam = st.get("camera") or {}
        print(f"   en vivo: {st.get('fps')} cuadros/s · {st.get('channels')} canales · profundidad ×{cam.get('k_depth')} "
              f"· nivelación {cam.get('level_deg')}° · huesos medidos {cam.get('bones_ready')}")
        checks.append(("recibe ~30 cuadros/s con 354 canales", st.get("receiving") and 25 <= st.get("fps", 0) <= 35
                       and st.get("channels") == 354))
        checks.append(("aprendió nivelación (6°) y los 9 huesos", abs((cam.get("level_deg") or 0) - 6) < 2.5
                       and cam.get("bones_ready") == 9))
        h = get("/api/hierarchy", raw=True)
        checks.append(("jerarquía en vivo (esqueleto de Axis Neuron)", h.startswith("HIERARCHY") and "RightUpLeg" in h))
        bad = post("/api/camcal/fit", {"frames": [], "parts": []})
        checks.append(("la calibración con cámara del traje no aplica", bad.get("ok") is False))

        r = post("/api/start", {"subject": "PRUEBA", "condition": "CORRECTA", "operator": "prueba"})
        checks.append(("PLAY", r.get("ok") is True))
        cam = get("/api/status")["streams"]["bvh"]["camera"]
        checks.append(("durante la toma: esqueleto a 174 cm y geometría fija", cam["height_cm"] == 174 and cam["frozen"]))
        time.sleep(1.0)
        fb.squat()
        time.sleep(SQUAT_S + 1.5)
        rv = post("/api/stop")["review"]
        dur = rv.get("duration_s") or 0
        span = rv["n_frames"] / max(1e-6, rv.get("fps_measured") or 1)
        print(f"   toma: {rv.get('n_frames')} cuadros · {rv.get('fps_measured')} cuadros/s · {dur} s · "
              f"sentadillas {rv.get('squats_detected')} · cadera bajó {rv.get('hip_depth_cm')} cm")
        for w in rv.get("warnings") or []:
            print("   ! " + w)
        checks.append(("1 sentadilla detectada, ángulos calculados", rv.get("squats_detected") == 1 and bool(rv.get("kinematics"))))
        checks.append(("la toma llega completa hasta STOP (pese al retardo del suavizado)", abs(span - dur) < 0.5))
        checks.append(("cadera baja ~43 cm (40 cm del cuerpo a 174/162)", 35 <= (rv.get("hip_depth_cm") or 0) <= 55))
        kin = rv.get("kinematics") or {}
        kf = [((kin.get(s) or {}).get("bottom") or {}).get("knee_flex") for s in ("Right", "Left")]
        print(f"   rodilla abajo: derecha {kf[0]}° · izquierda {kf[1]}° (real ~120°)")
        checks.append(("rodillas ~120° abajo", all(k is not None and 105 <= k <= 135 for k in kf)))
        checks.append(("al detener se libera la geometría", not get("/api/status")["streams"]["bvh"]["camera"]["frozen"]))
        sv = post("/api/save", {"raters": [{"name": "Fisio A", "score": "0"}], "notes": "prueba cámara"})
        checks.append(("guardar", sv.get("ok") is True))
        name = sv["saved"]["name"]
        meta = json.loads((out / "PRUEBA" / f"{name}.json").read_text(encoding="utf-8"))
        checks.append(("el .json dice source=mediapipe y guarda la cámara",
                       meta.get("source") == "mediapipe" and (meta.get("camera_source") or {}).get("height_cm") == 174))
        bvh = (out / "PRUEBA" / f"{name}.bvh").read_text(encoding="utf-8")
        checks.append(("el .bvh trae el esqueleto escalado a 174 cm",
                       "OFFSET 0.000000 -45.111111 0.000000" in bvh or "-45.11" in bvh.split("MOTION")[0]))
        with open(out / "dataset_index.csv", encoding="utf-8") as f:
            row = list(csv.DictReader(f))[-1]
        checks.append(("dataset_index.csv con columna source = mediapipe y etiqueta 0",
                       row.get("source") == "mediapipe" and row.get("label") == "0"))
        n101 = (out / "PRUEBA" / f"{name}_norm101.csv").read_text(encoding="utf-8").splitlines()
        checks.append(("norm101 con 101 filas", len(n101) == 102))
    finally:
        fb.stop.set()
        app.kill()
        time.sleep(0.5)
        shutil.rmtree(out, ignore_errors=True)
    for n, ok in checks:
        print(f"   {'OK   ' if ok else 'FALLA'} {n}")
    good = bool(checks) and all(ok for _n, ok in checks)
    print("\nRESULTADO:", "TODO OK" if good else "HAY FALLAS (revisa arriba)")
    return 0 if good else 1


if __name__ == "__main__":
    sys.exit(main())
