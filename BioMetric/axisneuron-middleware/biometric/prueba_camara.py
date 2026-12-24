#!/usr/bin/env python3
"""
Prueba de la calibración con cámara SIN traje y SIN cámara.

1. Genera la rutina de calibración de la app (quieto, brazos al frente, brazos en cruz, rodillas
   arriba, giro del tronco, piernas al lado, pies en V, 3 sentadillas) con el esqueleto de 59 huesos de Axis Neuron.
2. Simula lo que haría Axis Neuron con sensores desviados: rumbos girados (interferencia
   magnética: canilla izquierda −45°, muslo derecho +20°…), el tronco girado 90° respecto a la
   cadera, un pie izquierdo «quebrado» (30° inclinado y 35° girado) y las escápulas y brazos
   inclinados como en la T-pose del 30 nov 2026 (rotación fija en el marco del sensor).
3. Simula lo que vería MediaPipe con una cámara frontal: los puntos del cuerpo REAL, con la
   cámara girada, retardo, ruido y la profundidad comprimida (como pasa en MediaPipe).
4. Ajusta la corrección (camcalib.fit) y comprueba que recupera los errores y que, al
   aplicarla, las rodillas dejan de "abrirse" (kinematics.py).

    py biometric\\prueba_camara.py          (o doble clic en prueba_camara.bat)
"""
import json
import math
import re
import os
import random
import sys
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, ".."))

import camcalib as cc  # noqa: E402
import kinematics as kin  # noqa: E402
try:                                   # carpeta del middleware de Axis Neuron
    from main import build_default_hierarchy, parse_hierarchy  # noqa: E402
except ImportError:                    # carpeta MediaPipe (sin main.py ni pyzmq): mismo esqueleto
    from pose_bvh import parse_hierarchy, default_hierarchy as build_default_hierarchy  # noqa: E402

FPS, CAM_FPS, LAG = 120.0, 30.0, 0.12
CAM_YAW, CAM_TILT = 15.0, 6.0     # cámara girada 15° respecto al frente y 6° de inclinación
# Errores de rumbo (marco del mundo, como la interferencia magnética) …
ERRORS = {"L_canilla": -45.0, "R_muslo": 20.0, "pelvis": 8.0, "L_antebrazo": 30.0, "R_pie": -25.0,
          "tronco": 90.0}   # tronco girado 90° respecto a la cadera (visto en Axis Neuron, nov 2026)
# … y un pie izquierdo «quebrado»: inclinado 30° hacia un lado y girado 35° (marco del sensor)
FOOT_ERR = {"LeftFoot": (30.0, 35.0)}
# … y hombros/brazos como en la T-pose del 30 nov 2026: las dos escápulas inclinadas 35° (una arriba,
# la otra abajo), el brazo izquierdo subido 25° y el derecho desviado 20° (marco del sensor)
DIR_ERR = {"RightShoulder": ("z", 35.0), "LeftShoulder": ("z", 35.0), "LeftArm": ("z", 25.0), "RightArm": ("y", 20.0)}

# Rutina de la app (camara.js): por ejercicio, READ_S s de instrucción + PREP_S s de cuenta regresiva
# (de pie, sin grabar) y REC_S s grabando. La cámara solo manda los cuadros de la grabación.
READ_S, PREP_S, REC_S = 4.0, 5.0, 10.0
STEPS = cc.routine_for(None)      # igual que ROUTINE de camara.js (se cambia con --partes)
STEP_S = READ_S + PREP_S + REC_S
DURATION = len(STEPS) * STEP_S


def phase_at(t):
    """(fase, avance 0..1) en el instante t; "prep" mientras se lee la instrucción y en la cuenta."""
    i = int(t // STEP_S)
    if i >= len(STEPS):
        return "prep", 0.0
    r = t - i * STEP_S - READ_S - PREP_S
    if r < 0:
        return "prep", 0.0
    return STEPS[i], r / REC_S


def foot_err_matrices():
    """Rotaciones fijas en el marco del sensor que simula Axis Neuron (pies y hombros/brazos)."""
    out = {b: kin.mul(kin._rz(math.radians(r)), kin._ry(math.radians(y))) for b, (r, y) in FOOT_ERR.items()}
    for b, (ax, ang) in DIR_ERR.items():
        out[b] = (kin._rz if ax == "z" else kin._ry)(math.radians(ang))
    return out


def true_row(skel, names, t):
    idx = {n: i for i, n in enumerate(names)}
    row = [0.0] * len(names)
    for it in skel.items:                      # con displacement: traslación local = OFFSET
        if it["pos"]:
            for k, v in zip(it["pos"], it["offset"]):
                row[k] = v
    ph, u = phase_at(t)
    bump = lambda n: 0.5 - 0.5 * math.cos(2 * math.pi * n * u)      # n subidas y bajadas en la fase
    s = 0.0
    if ph == "sentadillas":                      # tres sentadillas de 3 s en los 10 s
        c = (u * REC_S) % (REC_S / 3)
        s = 0.5 - 0.5 * math.cos(2 * math.pi * c / 3.0) if c < 3.0 else 0.0
    sway = 2.0 * math.sin(0.7 * t)

    def put(bone, R):
        y, x, z = kin.decompose_yxz(R)
        row[idx[f"{bone}_Yrotation"]], row[idx[f"{bone}_Xrotation"]], row[idx[f"{bone}_Zrotation"]] = y, x, z

    row[idx["Hips_Yposition"]] = 100.0 - 40.0 * s
    body = {"t_45_der": -45.0, "lado_der": -80.0, "t_45_izq": 45.0, "lado_izq": 80.0}.get(ph, 0.0)  # la persona gira
    put("Hips", kin.mul(kin._ry(math.radians(sway + body)), kin._rx(math.radians(10 * s))))
    for side, sign, lo in (("Right", 1, "der"), ("Left", -1, "izq")):
        lift = bump(2) if ph == f"rodilla_{lo}" else 0.0
        abd = bump(2) if ph == f"pierna_{lo}_lado" else 0.0
        vee = bump(2) if ph == "pies_v" else 0.0
        Ru = kin.jcs_matrix(-90 * s - 85 * lift, sign * (4.0 + 30 * abd), sign * (6.0 + 25 * vee))
        Rl = kin.jcs_matrix(120 * s + 90 * lift, 0.0, 0.0)
        put(f"{side}UpLeg", Ru)
        put(f"{side}Leg", Rl)
        if lift > 0.02 or abd > 0.02:            # pie en el aire
            put(f"{side}Foot", kin.jcs_matrix(-30 * s, 0.0, 0.0))
        else:                                    # pie apoyado: planta plana, punta hacia donde mira el cuerpo
            Hg = kin.mul(kin._ry(math.radians(sway + body)), kin._rx(math.radians(10 * s)))
            want = kin._ry(math.radians(sway + body + sign * 25 * vee))
            put(f"{side}Foot", kin.mul(kin.tr(kin.mul(Hg, kin.mul(Ru, Rl))), want))
    twist = 45.0 * math.sin(2 * math.pi * 2 * u) if ph == "giro_tronco" else 0.0   # derecha/izquierda ×2
    put("Spine", kin.mul(kin._ry(math.radians(twist)), kin._rx(math.radians(25 * s))))
    arms = {"t_frente": "side", "hombros_frente": "side", "t_45_der": "side", "t_45_izq": "side",
            "abd_frente": "abd", "lado_der": "up", "lado_izq": "up", "sentadillas": "front"}.get(ph, "down")
    for side, sgn in (("Right", 1), ("Left", -1)):
        if arms == "down":
            R = kin._rz(math.radians(sgn * 80))
        elif arms == "front":
            R = kin._ry(math.radians(sgn * 88))
        elif arms == "abd":                      # de abajo a la T y de vuelta, dos veces
            R = kin._rz(math.radians(sgn * (80 - 75 * bump(2))))
        elif arms == "up":                       # de lado: al frente -> arriba -> al frente -> abajo (y quieto)
            th = 90 + 90 * math.sin(2 * math.pi * min(u, 0.75))     # flexión del hombro: 90 frente, 180 arriba, 0 abajo
            R = kin.mul(kin._rx(math.radians(-th)), kin._rz(math.radians(sgn * 90)))
        else:                                    # T
            R = kin._rz(math.radians(sgn * 5))
        elev = 25.0 * bump(2) if ph == "hombros_frente" else 0.0           # encoger los hombros
        put(f"{side}Shoulder", kin._rz(math.radians(-sgn * elev)))
        put(f"{side}Arm", R)
        put(f"{side}ForeArm", kin._ry(math.radians(sgn * 10)))
    return row


def cam_landmarks(skel, row, rng):
    """Puntos de MediaPipe (worldLandmarks) a partir del cuerpo REAL."""
    G = skel.globals(row)
    P = skel.positions(row, G)
    pts = {}
    for side, lo in (("Right", "r"), ("Left", "l")):
        pts[lo + "_hip"] = P[f"{side}UpLeg"]
        pts[lo + "_kn"] = P[f"{side}Leg"]
        pts[lo + "_an"] = P[f"{side}Foot"]
        F = G[f"{side}Foot"]
        pts[lo + "_heel"] = cc._add(P[f"{side}Foot"], cc._mv(F, (0, -5, -5)))
        pts[lo + "_toe"] = cc._add(P[f"{side}Foot"], cc._mv(F, (0, -5, 15)))
        pts[lo + "_sh"] = P[f"{side}Arm"]
        pts[lo + "_el"] = P[f"{side}ForeArm"]
        pts[lo + "_wr"] = P[f"{side}Hand"]
        Hd = G[f"{side}Hand"]
        sx = -1 if side == "Right" else 1
        pts[lo + "_index"] = cc._add(P[f"{side}Hand"], cc._mv(Hd, (8 * sx, 0, 3)))
        pts[lo + "_pinky"] = cc._add(P[f"{side}Hand"], cc._mv(Hd, (8 * sx, 0, -3)))
        pts[lo + "_ear"] = cc._add(P["Head"], cc._mv(G["Head"], (7 * sx, 4, 0)))
    pts["nose"] = cc._add(P["Head"], cc._mv(G["Head"], (0, 3, 9)))
    mid = cc._scale(cc._add(pts["r_hip"], pts["l_hip"]), 0.5)
    # Cámara frente al sujeto: x_img = +X (izq. del sujeto a la derecha de la imagen),
    # y hacia abajo, z alejándose de la cámara; girada 15° y con 6° de inclinación.
    Rc = kin.mul(kin._rx(math.radians(CAM_TILT)), kin._ry(math.radians(CAM_YAW)))
    w = [[0.0, 0.0, 0.0] for _ in range(33)]
    v = [0.1] * 33
    arm_pts = {f"{lo}_{n}" for lo in "rl" for n in ("sh", "el", "wr", "index", "pinky")}
    for name, p in pts.items():
        q = cc._mv(Rc, cc._sub(p, mid))
        x, y, z = q[0] / 100, -q[1] / 100, -q[2] / 100
        w[cc.LM[name]] = [x + rng.gauss(0, 0.012), y + rng.gauss(0, 0.012), 0.7 * z + rng.gauss(0, 0.035)]
        v[cc.LM[name]] = 0.95 if rng.random() > 0.03 else 0.2
        if name in arm_pts and z > 0.12:        # brazo detrás del cuerpo (persona de lado): no se ve
            v[cc.LM[name]] = 0.25
    hy = 0.5 + (100 - mid[1]) / 250.0
    return w, v, hy


def set_routine(parts):
    """Rutina parcial: solo los ejercicios de las partes elegidas (como la app)."""
    global STEPS, DURATION
    STEPS = cc.routine_for(parts)
    DURATION = len(STEPS) * STEP_S


def routine_matches_js():
    """La rutina de camara.js (ids y "need") debe ser la misma que ROUTINE_PARTS de camcalib.py."""
    js = (Path(__file__).with_name("camara.js")).read_text(encoding="utf-8")
    got = []
    for m in re.finditer(r'\{ id: "(\w+)", need: (\[[^\]]*\]|"base")', js):
        need = "base" if m.group(2) == '"base"' else tuple(json.loads(m.group(2)))
        got.append((m.group(1), need))
    return got == [(a, b if b == "base" else tuple(b)) for a, b in cc.ROUTINE_PARTS]


def main(parts=None):
    only = cc.parse_parts(parts) if parts else None
    set_routine(parts)
    print("Partes:", "todas (rutina completa)" if only is None else ", ".join(parts),
          f"· {len(STEPS)} ejercicios: {' · '.join(STEPS)}")
    rng = random.Random(7)
    joints = parse_hierarchy(build_default_hierarchy(True))
    names = [f"{j['name']}_{c}" for j in joints for c in j["channels"]]
    skel = cc.Skeleton(joints, names)
    t0 = 1_700_000_000.0
    dur = DURATION
    true_rows = [(t0 + k / FPS, true_row(skel, names, k / FPS)) for k in range(int(dur * FPS))]
    fe = {b: cc._mat_to_quat(M) for b, M in foot_err_matrices().items()}
    bad = cc.Corrector(skel, ERRORS, fe)             # lo que entregaría Axis Neuron con sensores desviados
    imu = [(t, bad.apply(r)) for t, r in true_rows]
    cam = []
    for k in range(int(dur * CAM_FPS)):
        t = k / CAM_FPS
        if phase_at(t)[0] == "prep":            # la app no graba durante la instrucción ni la cuenta
            continue
        row = true_row(skel, names, t)
        w, v, hy = cam_landmarks(skel, row, rng)
        cam.append({"t": t0 + t + LAG, "w": w, "v": v, "hy": hy, "ph": phase_at(t)[0]})

    rep = cc.fit(skel, imu, cam, only=only)
    ok = rep.get("ok")
    chosen = (lambda g: True) if only is None else (lambda g: g in only)
    print("Ajuste:", "OK" if ok else rep.get("error"))
    print(f"  retardo cámara estimado {rep.get('lag_s')} s (real {LAG}) · corr {rep.get('lag_corr')} · escala de profundidad {rep.get('camera_depth_scale')} (real {1 / 0.7:.2f})")
    print(f"  error mediano cámara vs traje: antes {rep.get('error_before_deg')}° -> después {rep.get('error_after_deg')}°")
    fails = []
    if not routine_matches_js():
        fails.append("rutina distinta en camara.js")
        print("  ! La rutina de camara.js no coincide con ROUTINE_PARTS de camcalib.py")
    for g, d in rep["groups"].items():
        expect = -ERRORS.get(g, 0.0)
        flag = ""
        if not chosen(g):          # no elegido: no se corrige aunque tenga error
            bad_apply = g in (rep.get("psi_apply") or {}) or d["status"] != "no_sel"
            if bad_apply:
                fails.append(g + " (no elegido pero corregido)")
            print(f"  {d['label']:28s} no elegido{'  <-- SE CORRIGIÓ' if bad_apply else ''}")
            continue
        if d.get("foot_full"):     # pies: corrección completa; se verifica abajo contra el cuerpo real
            print(f"  {d['label']:28s} de pie estaba inclinado {d['tilt_deg']:4.1f}° y girado {-d['yaw_standing_deg']:+6.1f}° "
                  f"-> rumbo {d['psi_deg']:+.1f}° + inclinación  [{d['status']}]")
            continue
        if g in cc.FULL_GROUPS:     # dirección completa: se verifica abajo contra el cuerpo real
            print(f"  {d['label']:28s} rumbo {d['psi_deg']:+6.1f}° · dirección {d.get('dir_deg') or 0:5.1f}°  "
                  f"error {d['error_before_deg']:5.1f}° -> {d['error_after_deg']:5.1f}°  [{d['status']}]")
            continue
        if d["status"] != "sin_datos" and abs(d["psi_deg"] - expect) > 6:
            flag = "  <-- NO COINCIDE"
            fails.append(g)
        print(f"  {d['label']:28s} corrección {d['psi_deg']:+6.1f}° (esperada {expect:+5.1f}°)  "
              f"error {d['error_before_deg']:5.1f}° -> {d['error_after_deg']:5.1f}°  [{d['status']}]{flag}")
    tt = rep.get("trunk_twist") or {}
    print(f"  Tronco respecto a la cadera (de pie): {tt.get('before_deg')}° -> {tt.get('after_deg')}°")
    if chosen("tronco") and chosen("pelvis") and (tt.get("after_deg") is None or abs(tt["after_deg"]) > 6):
        fails.append("tronco vs cadera")
    for b in (rep.get("bone_apply") or {}):
        if not chosen(cc.group_of(b)):
            fails.append(b + " (pie no elegido pero corregido)")
    for wmsg in rep["warnings"]:
        print("  ! " + wmsg)

    # Aplicar la corrección y comparar las rodillas con kinematics.py
    fix = cc.Corrector(skel, rep.get("psi_apply") or {}, rep.get("bone_apply") or {})
    rows_bad = [r for _t, r in imu]
    rows_fix = [fix.apply(r) for r in rows_bad]
    sq0 = STEPS.index("sentadillas") * STEP_S + READ_S + PREP_S      # primera sentadilla de la rutina
    seg = (int(sq0 * FPS), int((sq0 + 3.0) * FPS))
    kb = kin.compute(names, rows_bad, seg)
    kf = kin.compute(names, rows_fix, seg)
    for side in ("Right", "Left"):
        b, f = kb["summary"][side], kf["summary"][side]
        print(f"  Rodilla {side:5s}: rumbo de canilla detectado {b['shank_heading_corr_deg']:+.1f}° sin corregir -> "
              f"{f['shank_heading_corr_deg']:+.1f}° con la cámara · varo/valgo en el fondo "
              f"{b['bottom']['knee_var']:+.1f}° -> {f['bottom']['knee_var']:+.1f}°")
        if chosen("R_canilla") and abs(f["shank_heading_corr_deg"]) > 6:
            fails.append("rodilla " + side)
    # Aplicar la corrección con los errores reales debe devolver el cuerpo real
    worst, worst_dir, worst_body_other, worst_other = 0.0, {}, 0.0, {}
    child = {"RightShoulder": "RightArm", "LeftShoulder": "LeftArm", "RightArm": "RightForeArm",
             "LeftArm": "LeftForeArm", "RightForeArm": "RightHand", "LeftForeArm": "LeftHand"}
    for (_t, tr_row), fr in zip(true_rows[::60], rows_fix[::60]):
        Gt, Gf = skel.globals(tr_row), skel.globals(fr)
        for b in ("LeftLeg", "RightUpLeg", "Hips", "Spine3", "RightFoot", "LeftFoot"):
            if not chosen(cc.group_of(b)):
                continue
            d = kin.mul(kin.tr(Gt[b]), Gf[b])
            ang = math.degrees(math.acos(max(-1.0, min(1.0, (d[0][0] + d[1][1] + d[2][2] - 1) / 2))))
            worst = max(worst, ang)
            worst_body_other = max(worst_body_other, ang)
            worst_other[b] = max(worst_other.get(b, 0.0), ang)
        # hombros, brazos y antebrazos: la DIRECCIÓN del segmento (el giro alrededor de su eje no se ve)
        for b, c in child.items():
            if not chosen(cc.group_of(b)):
                continue
            dl = cc._unit(skel.by_name[c]["offset"])
            ang = cc._angle(cc._mv(Gt[b], dl), cc._mv(Gf[b], dl))
            worst_dir[b] = max(worst_dir.get(b, 0.0), ang)
            worst = max(worst, ang)
    print("  Real vs corregido (peor cuadro): " + " · ".join(f"{b} {v:.1f}°" for b, v in worst_other.items()))
    if worst_dir:
        print("  Dirección real vs corregida (peor cuadro): " +
              " · ".join(f"{b} {v:.1f}°" for b, v in worst_dir.items()))
    print(f"  Diferencia máxima entre el cuerpo real y el corregido (segmentos elegidos con error): {worst:.1f}°")
    # Hombros, brazos y antebrazos: ≤ 10° en cualquier pose (el giro del sensor sobre el brazo solo se
    # distingue bien en algunas poses; en T y con brazos al frente queda en ~1°). El resto: ≤ 8°.
    if worst_body_other > 8 or any(v > 10 for v in worst_dir.values()):
        fails.append("cuerpo corregido")
    print("\nRESULTADO:", "TODO OK" if ok and not fails else "FALLÓ: " + ", ".join(fails or ["ajuste"]))
    return 0 if ok and not fails else 1


if __name__ == "__main__":
    # Uso: py prueba_camara.py                 (rutina completa)
    #      py prueba_camara.py --partes pies,cadera   (calibración parcial)
    arg = sys.argv[sys.argv.index("--partes") + 1].split(",") if "--partes" in sys.argv else None
    sys.exit(main(arg))
