#!/usr/bin/env python3
"""
BioMetric — ángulos articulares anatómicos y control de calidad de la calibración.

Por qué existe
--------------
Los canales del BVH son ángulos de Euler (orden YXZ) de cada hueso RELATIVOS AL PADRE y a la
T-pose del esqueleto. No son ángulos clínicos y, en la sentadilla profunda (rodilla > 90°),
la descomposición YXZ "salta" (singularidad en X = ±90°): la flexión deja de verse en X y
aparecen ±180° falsos en Y y Z. Además, si una IMU de la pierna queda con el rumbo (heading)
desviado —interferencia magnética, IMU que se giró en la correa o calibración imperfecta—,
la flexión se proyecta en el plano frontal y la rodilla "se abre" (crosstalk).

Este módulo:
  1. Reconstruye la orientación global de pelvis, muslos, piernas (canillas), pies y tronco
     a partir de los canales BVH (cinemática directa).
  2. Calcula ángulos anatómicos sin singularidad en la sentadilla, con la secuencia
     flexión → abducción/aducción → rotación (equivalente al Joint Coordinate System de
     Grood & Suntay): rodilla, cadera, tobillo, inclinación de tibia y de tronco.
  3. Estima, por toma, la desviación de rumbo de la canilla respecto al muslo usando la
     restricción de bisagra de la rodilla (la rodilla real casi no hace varo/valgo:
     pocos grados). Entrega los ángulos de rodilla CORREGIDOS junto a los crudos y
     usa el tamaño de la corrección como alarma de calidad.
  4. Genera avisos para repetir la toma cuando la calibración es sospechosa.

Convenciones (esqueleto de Axis Neuron: +X = izquierda del sujeto, +Y = arriba, +Z = adelante)
  *_knee_flex   flexión de rodilla (+), 0 = extendida
  *_knee_var    varo (+) / valgo (−) de rodilla (abd/aducción tibio-femoral)
  *_knee_rot    rotación interna (+) / externa (−) de la tibia respecto al fémur
  *_hip_flex    flexión de cadera (+)
  *_hip_abd     abducción (+) / aducción (−) de cadera
  *_hip_rot     rotación interna (+) / externa (−) de cadera
  *_ankle_dorsi dorsiflexión (+) / plantiflexión (−)
  *_tibia_incl  inclinación de la tibia respecto a la vertical (0 = vertical)
  *_knee_track  rodilla respecto a la línea del pie, visto desde arriba: + = la rodilla
                va hacia adentro del pie (patrón de valgo), − = hacia afuera. Solo tiene
                sentido con la tibia inclinada (> 15°); fuera de eso queda vacío.
  trunk_incl    inclinación del tronco (Spine3) respecto a la vertical
  trunk_minus_tibia  trunk_incl − promedio de tibia_incl (> 0: tronco más inclinado que la tibia)
  Sufijo _corr: rodilla con la corrección de rumbo aplicada. Esa corrección da el mismo
  resultado si el error estaba en el muslo o en la canilla (solo importa el rumbo relativo),
  así que los ángulos de RODILLA corregidos son confiables. Lo que NO se puede corregir sin
  una referencia externa (video) es cuál segmento estaba girado: por eso, cuando la corrección
  supera HEADING_WARN_DEG, cadera (abd/rot) y knee_track se marcan como no confiables
  (summary[lado]['frontal_plane_reliable'] = False) y la toma debe repetirse.

Solo usa la biblioteca estándar (no necesita numpy).

Uso como programa (reprocesar tomas ya guardadas):
    py biometric\\kinematics.py "C:\\...\\BioMetric-Squat"          (todas las tomas)
    py biometric\\kinematics.py archivo_bvh.csv                       (una toma, solo informe)
"""
import csv
import json
import math
import sys
from pathlib import Path

SIDES = (("R", "Right", 1), ("L", "Left", -1))
SPINE = ("Spine", "Spine1", "Spine2", "Spine3")

# Umbrales de los avisos de calidad
HEADING_WARN_DEG = 15.0      # corrección de rumbo de la canilla por encima de esto -> repetir
CROSSTALK_R = 0.90           # correlación flexión-varo cruda por encima de esto ...
CROSSTALK_VAR_DEG = 10.0     # ... y varo/valgo crudo en el fondo mayor a esto -> crosstalk
STAND_FLEX_DEG = 10.0        # flexión de rodilla de pie (inicio de la toma) mayor a esto
KNEE_FLEX_MIN_FIT = 30.0     # solo se usa el tramo con rodilla > 30° para estimar el rumbo
TRACK_MIN_TIBIA_DEG = 15.0
RESID_WARN_DEG = 6.0         # varo/valgo que queda después de corregir el rumbo
DRIFT_WARN_DEG = 10.0        # cambio de la rotación tibia-fémur de pie entre inicio y final
HIP_ROT_STAND_DEG = 25.0     # rotación de cadera de pie (muslo girado respecto a la pelvis)
TOE_OUT_DEG, TOE_IN_DEG = 45.0, 20.0   # apertura de pie de pie fuera de esto -> IMU del pie sospechosa

ANGLE_KEYS = (["{s}_knee_flex", "{s}_knee_var", "{s}_knee_rot",
               "{s}_knee_flex_corr", "{s}_knee_var_corr", "{s}_knee_rot_corr",
               "{s}_hip_flex", "{s}_hip_abd", "{s}_hip_rot",
               "{s}_ankle_dorsi", "{s}_tibia_incl", "{s}_knee_track"])


def angle_columns():
    cols = [k.format(s=s) for s, _, _ in SIDES for k in ANGLE_KEYS]
    return cols + ["trunk_incl", "trunk_minus_tibia"]


# --------------------------------------------------------------------------- #
# Álgebra 3x3 mínima
# --------------------------------------------------------------------------- #
def _rx(a):
    c, s = math.cos(a), math.sin(a)
    return ((1.0, 0.0, 0.0), (0.0, c, -s), (0.0, s, c))


def _ry(a):
    c, s = math.cos(a), math.sin(a)
    return ((c, 0.0, s), (0.0, 1.0, 0.0), (-s, 0.0, c))


def _rz(a):
    c, s = math.cos(a), math.sin(a)
    return ((c, -s, 0.0), (s, c, 0.0), (0.0, 0.0, 1.0))


def mul(A, B):
    return tuple(tuple(A[i][0] * B[0][j] + A[i][1] * B[1][j] + A[i][2] * B[2][j] for j in range(3))
                 for i in range(3))


def tr(A):
    return tuple(tuple(A[j][i] for j in range(3)) for i in range(3))


def col(A, j):
    return (A[0][j], A[1][j], A[2][j])


def euler_yxz(y, x, z):
    """Canales BVH 'Yrotation Xrotation Zrotation' (grados) -> matriz Ry·Rx·Rz."""
    r = math.radians
    return mul(mul(_ry(r(y)), _rx(r(x))), _rz(r(z)))


def decompose_xzy(Rm):
    """R = Rx(a)·Rz(b)·Ry(c)  ->  (a, b, c) en grados. Sin singularidad mientras |b| < 90°."""
    b = math.asin(max(-1.0, min(1.0, -Rm[0][1])))
    a = math.atan2(Rm[2][1], Rm[1][1])
    c = math.atan2(Rm[0][2], Rm[0][0])
    return math.degrees(a), math.degrees(b), math.degrees(c)


def decompose_yxz(Rm, z_hint=None):
    """R = Ry(y)·Rx(x)·Rz(z) -> (y, x, z) en grados: los canales BVH de Axis Neuron.

    Con x = ±90° (p. ej. la rodilla flexionada justo 90°) hay bloqueo de cardán: y y z por separado
    quedan indeterminados (solo y−z, o y+z, está definido) y calcularlos cada uno con atan2 da ruido.
    Ahí se fija z (z_hint: el valor original del traje, para no saltar) y se despeja y exacto."""
    sx = max(-1.0, min(1.0, -Rm[1][2]))
    x = math.asin(sx)
    if math.sqrt(Rm[0][2] ** 2 + Rm[2][2] ** 2) < 1e-6:
        z = math.radians(z_hint) if z_hint is not None else 0.0
        if sx > 0:      # x = +90°: m00 = cos(y−z), m01 = sin(y−z)
            y = z + math.atan2(Rm[0][1], Rm[0][0])
        else:           # x = −90°: m00 = cos(y+z), m01 = −sin(y+z)
            y = -z + math.atan2(-Rm[0][1], Rm[0][0])
        return math.degrees(y), math.degrees(x), math.degrees(z)
    y = math.atan2(Rm[0][2], Rm[2][2])
    z = math.atan2(Rm[1][0], Rm[1][1])
    return math.degrees(y), math.degrees(x), math.degrees(z)


def jcs_matrix(a, b, c):
    """Inverso de decompose_xzy: Rx(a)·Rz(b)·Ry(c), en grados."""
    r = math.radians
    return mul(mul(_rx(r(a)), _rz(r(b))), _ry(r(c)))


def _heading(v):
    """Rumbo (grados) de la proyección horizontal de v; 0 = +Z."""
    return math.degrees(math.atan2(v[0], v[2]))


def _wrap(d):
    return (d + 180.0) % 360.0 - 180.0


def _corr(a, b):
    n = len(a)
    if n < 3:
        return None
    ma, mb = sum(a) / n, sum(b) / n
    sa = math.sqrt(sum((x - ma) ** 2 for x in a))
    sb = math.sqrt(sum((x - mb) ** 2 for x in b))
    if sa < 1e-9 or sb < 1e-9:
        return None
    return sum((x - ma) * (y - mb) for x, y in zip(a, b)) / (sa * sb)


# --------------------------------------------------------------------------- #
# Cinemática directa
# --------------------------------------------------------------------------- #
class Layout:
    """Índices de los canales de rotación de los huesos que se necesitan."""

    BONES = ("Reference", "Hips", "RightUpLeg", "RightLeg", "RightFoot",
             "LeftUpLeg", "LeftLeg", "LeftFoot") + SPINE

    def __init__(self, names):
        idx = {n: i for i, n in enumerate(names)}
        self.rot = {}
        for b in self.BONES:
            keys = [f"{b}_{a}rotation" for a in "YXZ"]
            if all(k in idx for k in keys):
                self.rot[b] = tuple(idx[k] for k in keys)
        need = {"Hips", "RightUpLeg", "RightLeg", "RightFoot", "LeftUpLeg", "LeftLeg", "LeftFoot"}
        self.ok = need <= set(self.rot)
        self.has_spine = all(b in self.rot for b in SPINE)

    def local(self, ch, bone):
        iy, ix, iz = self.rot[bone]
        return euler_yxz(ch[iy], ch[ix], ch[iz])


def segments(layout, ch):
    """Orientaciones globales de los segmentos para un frame."""
    H = layout.local(ch, "Hips")
    if "Reference" in layout.rot:
        H = mul(layout.local(ch, "Reference"), H)
    out = {"pelvis": H}
    for s, side, _ in SIDES:
        T = mul(H, layout.local(ch, f"{side}UpLeg"))
        S = mul(T, layout.local(ch, f"{side}Leg"))
        F = mul(S, layout.local(ch, f"{side}Foot"))
        out[s] = (T, S, F)
    if layout.has_spine:
        G = H
        for b in SPINE:
            G = mul(G, layout.local(ch, b))
        out["trunk"] = G
    return out


def _knee(T, S, sign):
    a, b, c = decompose_xzy(mul(tr(T), S))
    return a, sign * b, sign * c


def _track(S, F, sign):
    """Rumbo de la inclinación de la tibia (tobillo->rodilla) respecto al rumbo del pie."""
    up = col(S, 1)                       # eje del segmento, de tobillo a rodilla
    tib = math.degrees(math.acos(max(-1.0, min(1.0, up[1]))))
    if tib < TRACK_MIN_TIBIA_DEG:
        return None
    d = _wrap(_heading(up) - _heading(col(F, 2)))
    # +X = izquierda: en la pierna derecha, hacia adentro = +; en la izquierda = −
    return sign * d


def _rot_world_y(psi_deg, A):
    return mul(_ry(math.radians(psi_deg)), A)


def fit_shank_heading(T_list, S_list, sign, mask):
    """Corrección de rumbo (giro alrededor de la vertical) de la canilla que minimiza el
    varo/valgo de rodilla en el tramo con flexión. Devuelve (psi, rms_antes, rms_despues)."""
    pairs = [(T, S) for T, S, m in zip(T_list, S_list, mask) if m]
    if len(pairs) < 10:
        return 0.0, None, None
    step = max(1, len(pairs) // 150)
    pairs = pairs[::step]

    def cost(psi):
        Ry = _ry(math.radians(psi))
        return math.sqrt(sum(_knee(T, mul(Ry, S), sign)[1] ** 2 for T, S in pairs) / len(pairs))

    grid = [(cost(p), p) for p in range(-70, 71, 2)]
    c, best = min(grid)
    for width, st in ((2.0, 0.25),):
        cand = [best + k * st for k in range(int(-width / st), int(width / st) + 1)]
        c, best = min((cost(p), p) for p in cand)
    return best, cost(0.0), c


# --------------------------------------------------------------------------- #
# Cálculo principal
# --------------------------------------------------------------------------- #
def compute(names, rows, seg=None):
    """names: nombres de canales BVH; rows: lista de listas de valores (un frame por fila).
    seg: (i0, i1) del tramo de la sentadilla (para ajustar la corrección y los avisos).
    Devuelve dict con 'columns', 'values' (lista de filas), 'summary' y 'warnings'."""
    lay = Layout(names)
    if not lay.ok or not rows:
        return {"columns": [], "values": [], "summary": {"error": "faltan huesos de pierna en el BVH"},
                "warnings": []}
    n = len(rows)
    i0, i1 = seg if seg else (0, n - 1)
    segs = [segments(lay, r) for r in rows]
    cols = angle_columns()
    data = {c: [None] * n for c in cols}
    summary, warnings = {"method": "JCS flexión-abd-rot desde BVH; rumbo de canilla por restricción de bisagra"}, []

    for s, side, sign in SIDES:
        T_l = [g[s][0] for g in segs]
        S_l = [g[s][1] for g in segs]
        F_l = [g[s][2] for g in segs]
        raw = [_knee(T, S, sign) for T, S in zip(T_l, S_l)]
        mask = [i0 <= i <= i1 and raw[i][0] > KNEE_FLEX_MIN_FIT for i in range(n)]
        psi, rms0, rms1 = fit_shank_heading(T_l, S_l, sign, mask)
        Ry = _ry(math.radians(psi))
        for i in range(n):
            T, S, F = T_l[i], S_l[i], F_l[i]
            Sc = mul(Ry, S)
            kf, kv, kr = raw[i]
            cf, cv, cr = _knee(T, Sc, sign)
            ha, hb, hc = decompose_xzy(mul(tr(segs[i]["pelvis"]), T))
            aa, _ab, _ac = decompose_xzy(mul(tr(S), F))
            up = col(S, 1)
            vals = {"knee_flex": kf, "knee_var": kv, "knee_rot": kr,
                    "knee_flex_corr": cf, "knee_var_corr": cv, "knee_rot_corr": cr,
                    "hip_flex": -ha, "hip_abd": -sign * hb, "hip_rot": sign * hc,
                    "ankle_dorsi": -aa,
                    "tibia_incl": math.degrees(math.acos(max(-1.0, min(1.0, up[1])))),
                    "knee_track": _track(S, F, sign)}
            for k, v in vals.items():
                data[f"{s}_{k}"][i] = v

        # Resumen y avisos por pierna
        kf = data[f"{s}_knee_flex"]
        win = list(range(i0, i1 + 1))
        ib = max(win, key=lambda i: kf[i]) if win else 0
        rng = [i for i in win if kf[i] > KNEE_FLEX_MIN_FIT]
        r = _corr([kf[i] for i in rng], [data[f"{s}_knee_var"][i] for i in rng]) if rng else None
        n_st = max(1, min(i0 + 1, 15))           # hasta 15 frames de pie antes de bajar
        stand = sum(kf[:n_st]) / n_st
        # Rotación tibia-fémur de pie al inicio y al final: con la pierna vertical es justo el rumbo
        # relativo canilla-muslo. Si cambia entre el inicio y el final, el rumbo derivó durante la toma.
        n_end = max(1, min(n - i1, 15))
        kr = data[f"{s}_knee_rot"]
        rot_start = sum(kr[:n_st]) / n_st
        rot_end = sum(kr[n - n_end:]) / n_end
        hip_rot_stand = sum(data[f"{s}_hip_rot"][:n_st]) / n_st
        # Apertura del pie de pie (respecto a la pelvis): + = punta hacia afuera
        pf = [_heading(col(segs[i]["pelvis"], 2)) for i in range(n_st)]
        ff = [_heading(col(F_l[i], 2)) for i in range(n_st)]
        toe_out = -sign * sum(_wrap(a - b) for a, b in zip(ff, pf)) / n_st
        sm = {
            "shank_heading_corr_deg": round(psi, 1),
            "knee_var_rms_raw": round(rms0, 1) if rms0 is not None else None,
            "knee_var_rms_corr": round(rms1, 1) if rms1 is not None else None,
            "corr_flex_var_raw": round(r, 2) if r is not None else None,
            "bottom": {k: (round(data[f"{s}_{k}"][ib], 1) if data[f"{s}_{k}"][ib] is not None else None)
                       for k in ("knee_flex", "knee_var", "knee_var_corr", "hip_flex", "hip_abd", "hip_rot",
                                 "ankle_dorsi", "tibia_incl", "knee_track")},
            "standing_knee_flex": round(stand, 1),
            "standing_knee_rot_start_end": [round(rot_start, 1), round(rot_end, 1)],
            "standing_hip_rot": round(hip_rot_stand, 1),
            "standing_foot_toe_out": round(toe_out, 1),
            # Si la canilla y el muslo no coinciden en rumbo, no se sabe cuál de los dos está mal:
            # la rodilla corregida es confiable, pero cadera (abd/rot) y knee_track no.
            "frontal_plane_reliable": abs(psi) <= HEADING_WARN_DEG,
        }
        summary[side] = sm
        lado = "derecha" if s == "R" else "izquierda"
        if abs(psi) > HEADING_WARN_DEG:
            warnings.append(
                f"Rodilla {lado}: la IMU de la pierna (canilla) parece girada {psi:+.0f}° de rumbo respecto al muslo "
                "(interferencia magnética o IMU movida en la correa). Se guardan ángulos corregidos, pero lo mejor "
                "es recalibrar y repetir.")
        elif r is not None and r > CROSSTALK_R and abs(sm["bottom"]["knee_var"] or 0) > CROSSTALK_VAR_DEG:
            warnings.append(f"Rodilla {lado}: el varo/valgo crece igual que la flexión (crosstalk de calibración).")
        if rms1 is not None and abs(psi) > HEADING_WARN_DEG / 2 and rms1 > RESID_WARN_DEG:
            warnings.append(f"Rodilla {lado}: aun corrigiendo el rumbo queda {rms1:.0f}° de varo/valgo; el error "
                            "cambió durante la toma (deriva o correa que se movió). Repite.")
        if abs(stand) > STAND_FLEX_DEG:
            warnings.append(f"Rodilla {lado}: de pie marca {stand:.0f}° de flexión. Revisa la calibración.")
        if i1 < n - 1 and abs(_wrap(rot_end - rot_start)) > DRIFT_WARN_DEG:
            warnings.append(f"Rodilla {lado}: de pie, la rotación tibia-fémur cambió {rot_end - rot_start:+.0f}° "
                            "entre el inicio y el final de la toma (deriva del rumbo). Recalibra.")
        if abs(hip_rot_stand) > HIP_ROT_STAND_DEG:
            warnings.append(f"Muslo {lado}: de pie aparece rotado {hip_rot_stand:+.0f}° respecto a la pelvis. "
                            "Revisa la correa del muslo o recalibra.")
        if not -TOE_IN_DEG <= toe_out <= TOE_OUT_DEG:
            warnings.append(f"Pie {lado}: de pie apunta {toe_out:+.0f}° respecto a la pelvis (+ = hacia afuera). "
                            "Si los pies estaban derechos, la IMU del pie tiene el rumbo desviado.")

    # Tronco
    if lay.has_spine:
        for i, g in enumerate(segs):
            up = col(g["trunk"], 1)
            ti = math.degrees(math.acos(max(-1.0, min(1.0, up[1]))))
            data["trunk_incl"][i] = ti
            data["trunk_minus_tibia"][i] = ti - (data["R_tibia_incl"][i] + data["L_tibia_incl"][i]) / 2.0

    lengths = segment_lengths(names, rows)
    if lengths:
        summary["segment_lengths_cm"] = lengths

    values = [[data[c][i] for c in cols] for i in range(n)]
    return {"columns": cols, "values": values, "summary": summary, "warnings": warnings}


def segment_lengths(names, rows):
    """Largo de muslo y pierna que está usando Axis Neuron (canales Displacement: la traslación local de
    la rodilla es el largo del muslo; la del tobillo, el de la pierna). Mediana de la toma, en cm."""
    idx = {nm: i for i, nm in enumerate(names)}
    out = {}
    for s, side, _ in SIDES:
        for key, bone in (("thigh", f"{side}Leg"), ("shank", f"{side}Foot")):
            ks = [f"{bone}_{a}position" for a in "XYZ"]
            if not all(k in idx for k in ks) or not rows:
                return {}
            vals = sorted(math.sqrt(sum(r[idx[k]] ** 2 for k in ks)) for r in rows[::max(1, len(rows) // 200)])
            out[f"{s}_{key}"] = round(vals[len(vals) // 2], 1)
    return out


def check_lengths(lengths, participant, tol=0.20):
    """Compara los largos de Axis Neuron con los medidos en la ficha. Devuelve avisos."""
    if not lengths or not participant:
        return []
    warn = []
    for key, field, label in (("thigh", "upper_leg_cm", "muslo"), ("shank", "lower_leg_cm", "pierna")):
        meas = participant.get(field)
        if not isinstance(meas, (int, float)) or meas <= 0:
            continue
        axis = (lengths.get(f"R_{key}", 0) + lengths.get(f"L_{key}", 0)) / 2.0
        if axis and abs(axis - meas) / meas > tol:
            warn.append(f"Axis Neuron usa {axis:.0f} cm de {label} y en la ficha hay {meas:g} cm. "
                        "¿Se actualizaron las medidas del participante en Axis Neuron (Body Size)?")
    return warn


def fmt(v, d=2):
    return "" if v is None else f"{v:.{d}f}"


# --------------------------------------------------------------------------- #
# Calculation Data: nombres de columnas
# --------------------------------------------------------------------------- #
CALC_FIELDS = ("px", "py", "pz", "vx", "vy", "vz", "qw", "qx", "qy", "qz", "ax", "ay", "az", "gx", "gy", "gz")


def calc_column_names(bones, n):
    """Calculation Data de Axis Neuron: 16 valores por hueso, en el orden de la jerarquía BVH:
    posición (m), velocidad, cuaternión (w,x,y,z según Noitom), aceleración (g), giroscopio.
    Verificado con datos reales: 59 huesos x 16 = 944 (+2 valores finales en cero)."""
    nb = n // 16
    if not bones or len(bones) < nb or nb == 0:
        return [f"calc_{i:03d}" for i in range(n)]
    names = [f"{b}_{f}" for b in bones[:nb] for f in CALC_FIELDS]
    return names + [f"calc_extra_{i}" for i in range(n - len(names))]


# --------------------------------------------------------------------------- #
# Reprocesar tomas guardadas (CLI)
# --------------------------------------------------------------------------- #
def _segment_from_json(meta, ts):
    q = (meta or {}).get("quality") or {}
    a, b = q.get("squat_start_s"), q.get("squat_end_s")
    if a is None or b is None:
        return None
    i0 = min(range(len(ts)), key=lambda i: abs(ts[i] - a))
    i1 = min(range(len(ts)), key=lambda i: abs(ts[i] - b))
    return (i0, i1) if i1 > i0 else None


def _resample(ts, cols_vals, t0, t1, npts=101):
    tq = [t0 + (t1 - t0) * k / (npts - 1) for k in range(npts)]
    rows, j = [], 0
    for t in tq:
        while j < len(ts) - 2 and ts[j + 1] < t:
            j += 1
        ta, tb = ts[j], ts[j + 1]
        w = 0.0 if tb == ta else min(1.0, max(0.0, (t - ta) / (tb - ta)))
        row = []
        for c in cols_vals:
            a, b = c[j], c[j + 1]
            row.append(None if a is None or b is None else a + w * (b - a))
        rows.append(row)
    return tq, rows


def write_outputs(folder, base, ts, res, seg):
    """Escribe <base>_angles.csv (por frame) y <base>_angles101.csv (0..100 %)."""
    cols = res["columns"]
    files = {}
    with open(folder / f"{base}_angles.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["t_rel"] + cols)
        for t, row in zip(ts, res["values"]):
            w.writerow([f"{t:.4f}"] + [fmt(v) for v in row])
    files["angles_csv"] = f"{base}_angles.csv"
    if seg:
        i0, i1 = seg
        part_t = ts[i0:i1 + 1]
        series = [[row[k] for row in res["values"][i0:i1 + 1]] for k in range(len(cols))]
        if len(part_t) >= 2:
            tq, rows = _resample(part_t, series, part_t[0], part_t[-1])
            with open(folder / f"{base}_angles101.csv", "w", newline="", encoding="utf-8") as fh:
                w = csv.writer(fh)
                w.writerow(["pct", "t_s"] + cols)
                for k, (t, row) in enumerate(zip(tq, rows)):
                    w.writerow([k, f"{t - tq[0]:.4f}"] + [fmt(v) for v in row])
            files["angles101_csv"] = f"{base}_angles101.csv"
    return files


def _fix_fps(folder, meta, files, rows, wrap=512):
    """Corrige dos errores de las versiones anteriores del grabador:
    - fps medido con la mediana de llegada de paquetes (salía ~298 en vez de ~120), que dejaba
      el 'Frame Time' del .bvh guardado ~2,5 veces más rápido de lo real;
    - el aviso falso «el índice de frame se reinició», que era el contador de Axis Neuron
      dando la vuelta (511 -> 0)."""
    if len(rows) < 2:
        return
    frames = [int(r[2]) for r in rows]
    dropped = wraps = resets = 0
    for a, b in zip(frames, frames[1:]):
        d = b - a
        if d <= 0 and a >= wrap - 8 and b < 8:
            wraps += 1
            d = b + wrap - a
        if d <= 0:
            resets += 1
        dropped += d - 1 if d > 1 else 0
    span = rows[-1][0] - rows[0][0]
    if span <= 0:
        return
    fps = (len(rows) - 1 + dropped) / span
    q = meta.setdefault("quality", {})
    q["fps_measured"], q["frame_wraps"], q["discontinuities"] = round(fps, 2), wraps, resets
    if not resets:
        meta["warnings"] = [w for w in meta.get("warnings") or [] if "índice de frame se reinició" not in w]
    bvh = folder / (files.get("bvh") or "")
    if files.get("bvh") and bvh.exists():
        txt = bvh.read_text(encoding="utf-8")
        head, sep, rest = txt.partition("Frame Time:")
        if sep:
            line_end = rest.find("\n")
            bvh.write_text(f"{head}{sep} {1.0 / fps:.6f}{rest[line_end:]}", encoding="utf-8")


def reprocess_trial(json_path, verbose=True):
    json_path = Path(json_path)
    meta = json.loads(json_path.read_text(encoding="utf-8"))
    files = meta.get("files") or {}
    # Si la toma se grabó con la calibración de cámara, los ángulos salen de la versión corregida
    src = files.get("bvh_corr_csv") or files.get("bvh_csv")
    bvh_csv = json_path.parent / (src or "")
    if not src or not bvh_csv.exists():
        return None
    with open(bvh_csv, newline="", encoding="utf-8") as fh:
        rd = csv.reader(fh)
        head = next(rd)
        rows = [[float(x) for x in r] for r in rd if r]
    ts = [r[1] for r in rows]
    names = head[3:]
    chans = [r[3:] for r in rows]
    seg = _segment_from_json(meta, ts)
    res = compute(names, chans, seg)
    res["warnings"] += check_lengths(res["summary"].get("segment_lengths_cm"), meta.get("participant"))
    base = json_path.stem
    new_files = write_outputs(json_path.parent, base, ts, res, seg)
    _fix_fps(json_path.parent, meta, files, rows)
    files.update(new_files)
    meta["files"] = files
    meta["kinematics"] = {**res["summary"], "warnings": res["warnings"], "reprocessed": True}
    json_path.write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
    if verbose:
        print(f"\n== {json_path.name}  (etiqueta {meta.get('label')})")
        for side in ("Right", "Left"):
            sm = res["summary"].get(side) or {}
            b = sm.get("bottom") or {}
            print(f"  {side:5s} fondo: rodilla {b.get('knee_flex')}°  varo crudo {b.get('knee_var')}° -> "
                  f"corregido {b.get('knee_var_corr')}°  | corrección rumbo canilla {sm.get('shank_heading_corr_deg')}°"
                  f"  | cadera flex {b.get('hip_flex')}° abd {b.get('hip_abd')}°")
        for w in res["warnings"]:
            print("  ! " + w)
    return res


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 1
    target = Path(argv[1])
    if target.is_dir():
        jsons = sorted(p for p in target.rglob("*.json") if p.name != "sujeto.json")
        n = 0
        for p in jsons:
            try:
                if reprocess_trial(p) is not None:
                    n += 1
            except Exception as e:  # noqa: BLE001
                print(f"  ! {p.name}: {e}")
        print(f"\nListo: {n} tomas reprocesadas (se agregaron _angles.csv y _angles101.csv).")
        try:  # actualizar dataset_index.csv con las columnas nuevas
            import types
            from app import Recorder
            Recorder(types.SimpleNamespace(out=str(target), vote_admin="http://127.0.0.1:8096",
                                           min_correct=10)).rebuild_index()
            print("dataset_index.csv actualizado.")
        except Exception as e:  # noqa: BLE001
            print(f"(dataset_index.csv se actualizará la próxima vez que guardes una toma: {e})")
        return 0
    with open(target, newline="", encoding="utf-8") as fh:
        rd = csv.reader(fh)
        head = next(rd)
        rows = [[float(x) for x in r] for r in rd if r]
    res = compute(head[3:], [r[3:] for r in rows])
    print(json.dumps(res["summary"], indent=2, ensure_ascii=False))
    for w in res["warnings"]:
        print("! " + w)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
