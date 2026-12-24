"""
Prueba de la versión con cámara (MediaPipe -> BVH), sin cámara ni traje
=======================================================================

1. Un cuerpo «real» simulado hace la rutina de prueba_camara.py (quieto, brazos, giro del tronco,
   rodillas arriba, piernas al lado, pies, 3 sentadillas lentas…).
2. Se genera lo que vería MediaPipe Pose: 33 puntos con ruido, profundidad comprimida (×0,7) y la
   cámara un poco girada e inclinada.
3. pose_bvh.py lo convierte al esqueleto BVH de Axis Neuron y kinematics.py calcula los ángulos.
4. Se comparan con los ángulos del cuerpo real (flexión de rodilla y cadera, varo/valgo, dorsiflexión,
   inclinación del tronco) y la bajada de la cadera.

Uso:  py prueba_mediapipe.py      (o prueba_mediapipe.bat). Termina en «TODO OK» si todo está bien.
"""
import math
import os
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import camcalib as cc            # noqa: E402
import kinematics as kin         # noqa: E402
import pose_bvh                  # noqa: E402
import prueba_camara as pc       # noqa: E402

FPS = 30.0                       # MediaPipe en el navegador va a ~25-30 cuadros/s
# Tolerancias (RMS en el tramo de las sentadillas, grados)
TOL = {"knee_flex": 6.0, "hip_flex": 8.0, "knee_var": 5.0, "ankle_dorsi": 8.0, "trunk_incl": 6.0}


def main():
    pose = pose_bvh.PoseToBVH()                         # esqueleto por defecto (162 cm)
    joints = pose.joints
    names = [f"{j['name']}_{c}" for j in joints for c in j["channels"]]
    skel = cc.Skeleton(joints, names)
    pc.set_routine(None)
    pc.CAM_YAW = float(os.environ.get("BM_CAM_YAW", pc.CAM_YAW))   # p. ej. 40 = cámara en diagonal
    rng = random.Random(int(os.environ.get("BM_SEED", "11")))
    n = int(pc.DURATION * FPS)
    true_by_t, true_rows, out_rows, ts = {}, [], [], []
    T0 = 1.7e9

    def take(msgs):                                    # los mensajes salen con retardo, con su propio t
        for m in msgs:
            t = round(m["t"] - T0, 6)
            true_rows.append(true_by_t.pop(t))
            out_rows.append(m["channels"])
            ts.append(t)

    for k in range(n):
        t = round(k / FPS, 6)
        row = pc.true_row(skel, names, t)
        true_by_t[t] = row
        w, v, _hy = pc.cam_landmarks(skel, row, rng)
        take(pose.feed(T0 + t, w, v))
        if k % 60 == 0:
            pose.update_depth()
    take(pose.finish())
    print(f"Cuadros convertidos: {len(out_rows)} de {n} · canales por cuadro: {len(out_rows[0])} "
          f"(Axis Neuron: 354) · escala de profundidad estimada: {pose.k_depth:.2f} (real: {1 / 0.7:.2f}) · nivelación {pose.level_deg}° (real {pc.CAM_TILT:g}°) · cámara a {pc.CAM_YAW:g}°")
    fails = []
    if len(out_rows[0]) != 354:
        fails.append("canales")
    if abs(pose.k_depth - 1 / 0.7) > 0.2:
        fails.append("profundidad")

    # Tramo de las sentadillas (lo que importa en BioMetric)
    sq0 = pc.STEPS.index("sentadillas") * pc.STEP_S + pc.READ_S + pc.PREP_S
    idx = [i for i, t in enumerate(ts) if sq0 <= t <= sq0 + pc.REC_S]
    seg = (idx[0], idx[-1])
    A = kin.compute(names, true_rows, seg)
    B = kin.compute(names, out_rows, seg)
    ca, cb = A["columns"], B["columns"]
    print("Ángulos en las sentadillas (cámara vs cuerpo real):")
    for key, tol in TOL.items():
        for side in (("R", "L") if key != "trunk_incl" else ("",)):
            col = f"{side}_{key}" if side else key
            ia, ib = ca.index(col), cb.index(col)
            d = [B["values"][i][ib] - A["values"][i][ia] for i in idx
                 if A["values"][i][ia] is not None and B["values"][i][ib] is not None]
            rms = math.sqrt(sum(x * x for x in d) / len(d))
            peak_a = max(A["values"][i][ia] for i in idx)
            peak_b = max(B["values"][i][ib] for i in idx)
            flag = "" if rms <= tol else "   <-- FUERA DE TOLERANCIA"
            if flag:
                fails.append(col)
            print(f"  {col:16s} error RMS {rms:4.1f}° (tolerancia {tol:.0f}°) · máximo real {peak_a:6.1f}° vs cámara {peak_b:6.1f}°{flag}")
    # Bajada de la cadera
    hy_a = [skel.positions(true_rows[i], skel.globals(true_rows[i]))["Hips"][1] for i in idx]
    hy_b = [out_rows[i][1] for i in idx]
    drop_a, drop_b = max(hy_a) - min(hy_a), max(hy_b) - min(hy_b)
    print(f"  bajada de la cadera: real {drop_a:.1f} cm · cámara {drop_b:.1f} cm")
    if abs(drop_a - drop_b) > 8:
        fails.append("bajada de cadera")
    print("RESULTADO:", "TODO OK" if not fails else "FALLAS: " + ", ".join(fails))
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())
