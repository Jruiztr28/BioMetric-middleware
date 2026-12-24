#!/usr/bin/env python3
"""
BioMetric — calibración con cámara (MediaPipe Pose como patrón) para corregir el RUMBO de
cada sensor del Perception Neuron.

El problema
-----------
Cada Neuron estima su orientación con acelerómetro + giroscopio + magnetómetro. La inclinación
(respecto a la gravedad) suele salir bien; el RUMBO (giro alrededor de la vertical) depende del
campo magnético, y en un laboratorio con metal cada sensor puede "ver" un norte distinto. Así,
Axis Neuron arma el cuerpo con segmentos girados alrededor de la vertical: de pie casi no se
nota, pero al agacharse la rodilla "se abre", el tronco se tuerce o los brazos apuntan mal.

La idea
-------
Una cámara frontal con MediaPipe Pose da, en cada cuadro, la dirección real de los segmentos
(muslo = cadera→rodilla, canilla = rodilla→tobillo, línea de hombros, etc.). Durante una rutina
corta (quieto, brazos al frente, brazos a los lados, sentadillas lentas) se comparan esas
direcciones con las del esqueleto de Axis Neuron y se estima, para cada grupo de sensores,
el giro alrededor de la vertical ψ que mejor las hace coincidir:

    dirección_cámara ≈ R_cam · Rumbo(ψ_grupo) · dirección_IMU

R_cam (orientación de la cámara respecto al mundo del traje) y los ψ se ajustan juntos por
mínimos cuadrados robustos (alternando una solución cerrada para cada parte). Luego cada
cuadro del traje se corrige girando la orientación GLOBAL de los huesos de ese grupo y
recalculando los canales BVH. Las inclinaciones no se tocan: solo el rumbo.

Qué NO corrige: un sensor que se mueve en la correa durante la toma, un rumbo que cambia
(deriva) después de la calibración, o errores de inclinación. Por eso: calibrar con cámara
justo después de calibrar en Axis Neuron, sin cambiar de lugar, y repetir si se recalibra.

Convenciones del esqueleto de Axis Neuron: +X = izquierda del sujeto, +Y = arriba, +Z = adelante.
Solo usa la biblioteca estándar.
"""
import bisect
import math
import statistics

from kinematics import _rx, _ry, _rz, decompose_yxz, mul, tr

# --------------------------------------------------------------------------- #
# MediaPipe Pose: índices de los 33 puntos (izquierda/derecha = del sujeto)
# --------------------------------------------------------------------------- #
LM = dict(nose=0, l_ear=7, r_ear=8, l_sh=11, r_sh=12, l_el=13, r_el=14, l_wr=15, r_wr=16,
          l_pinky=17, r_pinky=18, l_index=19, r_index=20, l_hip=23, r_hip=24, l_kn=25, r_kn=26,
          l_an=27, r_an=28, l_heel=29, r_heel=30, l_toe=31, r_toe=32)

# Grupos de sensores que se corrigen juntos (un ψ por grupo)
GROUP_LABELS = {
    "pelvis": "Pelvis", "tronco": "Tronco", "cabeza": "Cabeza",
    "R_hombro": "Hombro (escápula) derecho", "L_hombro": "Hombro (escápula) izquierdo",
    "R_muslo": "Muslo derecho", "L_muslo": "Muslo izquierdo",
    "R_canilla": "Pierna (canilla) derecha", "L_canilla": "Pierna (canilla) izquierda",
    "R_pie": "Pie derecho", "L_pie": "Pie izquierdo",
    "R_brazo": "Brazo derecho", "L_brazo": "Brazo izquierdo",
    "R_antebrazo": "Antebrazo derecho", "L_antebrazo": "Antebrazo izquierdo",
    "R_mano": "Mano derecha", "L_mano": "Mano izquierda",
}
GROUPS = tuple(GROUP_LABELS)

# Partes que el operador puede elegir calibrar (casillas de la ventana de la cámara) y los grupos de
# sensores de cada una. Las partes no elegidas no se corrigen: sirven solo de referencia.
PARTS = {
    "cadera": ("Cadera (pelvis)", ["pelvis"]),
    "tronco": ("Tronco y cabeza", ["tronco", "cabeza"]),
    "hombros": ("Hombros (escápulas)", ["R_hombro", "L_hombro"]),
    "brazos": ("Brazos y manos", ["R_brazo", "L_brazo", "R_antebrazo", "L_antebrazo", "R_mano", "L_mano"]),
    "piernas": ("Piernas (muslos y canillas)", ["R_muslo", "L_muslo", "R_canilla", "L_canilla"]),
    "pies": ("Pies", ["R_pie", "L_pie"]),
}
# Ejercicios de la rutina (en orden; igual que ROUTINE de camara.js) y para qué parte sirve cada uno.
# "base" se hace siempre: quieto (referencia de los pies), sentadillas (sincroniza la cámara con el
# traje y da la escala de profundidad) y quieto final.
# Brazos y hombros se ven desde varios ángulos (la persona gira; la cámara no se mueve): lo que de
# frente queda en la profundidad (lo que peor mide MediaPipe), de lado queda en el plano de la imagen.
ROUTINE_PARTS = [
    ("quieto", "base"),
    ("t_frente", ("brazos", "hombros")), ("hombros_frente", ("hombros",)), ("abd_frente", ("brazos",)),
    ("t_45_der", ("brazos", "hombros")), ("lado_der", ("brazos", "hombros")),
    ("t_45_izq", ("brazos", "hombros")), ("lado_izq", ("brazos", "hombros")),
    ("giro_tronco", ("tronco", "cadera")), ("rodilla_der", ("piernas",)), ("rodilla_izq", ("piernas",)),
    ("pierna_der_lado", ("piernas",)), ("pierna_izq_lado", ("piernas",)), ("pies_v", ("pies",)),
    ("sentadillas", "base"), ("quieto_fin", "base"),
]


def parse_parts(parts):
    """Lista de partes elegidas -> set de grupos a corregir, o None si son todas (rutina completa)."""
    if parts is None:
        return None
    sel = [p for p in parts if p in PARTS]
    if not sel:
        raise ValueError("Elige al menos una parte del cuerpo para calibrar.")
    if set(sel) == set(PARTS):
        return None
    return {g for p in sel for g in PARTS[p][1]}


def routine_for(parts=None):
    """Ejercicios de la rutina para las partes elegidas (None = todas)."""
    sel = set(PARTS) if parts is None else set(parts)
    return [step for step, need in ROUTINE_PARTS if need == "base" or sel & set(need)]

MIN_VIS = 0.5            # visibilidad mínima de MediaPipe para usar un punto
MIN_INFO = 4.0           # Σ peso·|horizontal|² mínimo para estimar el rumbo (~4 cuadros con el segmento horizontal)
CORE_GROUPS = {"pelvis", "tronco", "R_muslo", "L_muslo", "R_canilla", "L_canilla", "R_brazo", "L_brazo",
               "R_antebrazo", "L_antebrazo"}   # segmentos que sirven de referencia
FLAG_GROUPS = CORE_GROUPS - {"pelvis"}   # segmentos largos: un error grande después de corregir no es ruido
MIN_SAMPLES = 15
# Segmentos con corrección de DIRECCIÓN COMPLETA (no solo rumbo): además del giro de rumbo del mundo
# (brújula), una rotación fija en el marco del sensor (sensor mal puesto o mal calibrado en Axis Neuron),
# que es lo que deja un brazo inclinado o un hombro subido cuando la persona está en T.
FULL_GROUPS = {"R_hombro", "L_hombro", "R_brazo", "L_brazo", "R_antebrazo", "L_antebrazo"}
DIR_OK_DEG = 6.0         # corrección de dirección menor a esto: el sensor estaba bien
DIR_PRIOR = 0.05         # peso (relativo) de "no cambiar" cuando un movimiento no se ve bien
OK_DEG = 6.0             # corrección menor a esto: el sensor estaba bien
RESID_WARN_DEG = 14.0    # error que queda después de corregir: algo más que rumbo
MAX_LAG_S = 0.6
MAX_PSI = 150.0          # giro de rumbo máximo que se acepta para un sensor (respecto a la mayoría).
                         # El tronco puede llegar girado ~90° (se ha visto en Axis Neuron).


def group_of(bone):
    """Grupo de corrección de un hueso del BVH de Axis Neuron (None = no se corrige)."""
    if bone == "Hips":
        return "pelvis"
    if bone in ("Spine", "Spine1", "Spine2", "Spine3"):
        return "tronco"
    if bone.startswith("Neck") or bone == "Head":
        return "cabeza"
    for side, s in (("Right", "R"), ("Left", "L")):
        if bone == f"{side}UpLeg":
            return f"{s}_muslo"
        if bone == f"{side}Leg":
            return f"{s}_canilla"
        if bone.startswith(f"{side}Foot") or bone.startswith(f"{side}Toe"):
            return f"{s}_pie"
        if bone == f"{side}Shoulder":           # sensor sobre la escápula
            return f"{s}_hombro"
        if bone == f"{side}Arm":
            return f"{s}_brazo"
        if bone == f"{side}ForeArm":
            return f"{s}_antebrazo"
        if bone.startswith(f"{side}Hand") or bone.startswith(f"{side}InHand"):
            return f"{s}_mano"
    return None


# --------------------------------------------------------------------------- #
# Vectores 3D mínimos
# --------------------------------------------------------------------------- #
def _add(a, b):
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def _sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _scale(a, k):
    return (a[0] * k, a[1] * k, a[2] * k)


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _norm(a):
    return math.sqrt(_dot(a, a))


def _unit(a):
    n = _norm(a)
    return None if n < 1e-9 else (a[0] / n, a[1] / n, a[2] / n)


def _mv(M, v):
    return (M[0][0] * v[0] + M[0][1] * v[1] + M[0][2] * v[2],
            M[1][0] * v[0] + M[1][1] * v[1] + M[1][2] * v[2],
            M[2][0] * v[0] + M[2][1] * v[1] + M[2][2] * v[2])


def _angle(a, b):
    return math.degrees(math.acos(max(-1.0, min(1.0, _dot(a, b)))))


def _yaw(psi_deg):
    return _ry(math.radians(psi_deg))


def _yaw_vec(psi_deg, a):
    c, s = math.cos(math.radians(psi_deg)), math.sin(math.radians(psi_deg))
    return (c * a[0] + s * a[2], a[1], -s * a[0] + c * a[2])


_AX = {"X": _rx, "Y": _ry, "Z": _rz}


# --------------------------------------------------------------------------- #
# Esqueleto y cinemática directa (todos los huesos)
# --------------------------------------------------------------------------- #
class Skeleton:
    """Esqueleto del middleware (/skeleton) + nombres de columnas de los canales."""

    def __init__(self, joints, names):
        idx = {n: i for i, n in enumerate(names)}
        self.items, self.by_name, self.ends = [], {}, {}
        jmap = {}
        for ji, j in enumerate(joints or []):
            name = j["name"]
            if j.get("end"):
                parent = joints[j["parent"]]["name"] if j.get("parent", -1) >= 0 else None
                if parent:
                    self.ends[parent] = tuple(j.get("offset") or (0, 0, 0))
                continue
            rot = [c for c in j.get("channels", []) if c.endswith("rotation")]
            order = "".join(c[0] for c in rot)
            rot_idx = [idx.get(f"{name}_{c}") for c in rot]
            pos_idx = [idx.get(f"{name}_{a}position") for a in "XYZ"]
            pj = j.get("parent", -1)
            parent = joints[pj]["name"] if pj is not None and pj >= 0 else None
            it = {"name": name, "parent": parent, "offset": tuple(j.get("offset") or (0, 0, 0)),
                  "order": order, "rot": rot_idx if rot and None not in rot_idx else None,
                  "pos": pos_idx if None not in pos_idx else None, "group": group_of(name)}
            jmap[name] = len(self.items)
            self.items.append(it)
            self.by_name[name] = it
        self.ok = "Hips" in self.by_name and all(
            b in self.by_name for b in ("RightUpLeg", "RightLeg", "RightFoot", "LeftUpLeg", "LeftLeg", "LeftFoot"))
        self.writable = all(it["order"] == "YXZ" for it in self.items if it["rot"])

    def local_rot(self, it, row):
        if not it["rot"]:
            return ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))
        R = None
        for ax, k in zip(it["order"], it["rot"]):
            M = _AX[ax](math.radians(row[k]))
            R = M if R is None else mul(R, M)
        return R

    def globals(self, row):
        """Orientación global de cada hueso (dict nombre -> 3x3)."""
        G = {}
        for it in self.items:
            L = self.local_rot(it, row)
            G[it["name"]] = L if it["parent"] is None else mul(G[it["parent"]], L)
        return G

    def positions(self, row, G):
        """Posición de cada articulación con los OFFSET del esqueleto (cm)."""
        P = {}
        for it in self.items:
            if it["parent"] is None:
                P[it["name"]] = tuple(row[k] for k in it["pos"]) if it["pos"] else it["offset"]
            else:
                P[it["name"]] = _add(P[it["parent"]], _mv(G[it["parent"]], it["offset"]))
        return P


# --------------------------------------------------------------------------- #
# Pares de vectores IMU ↔ cámara
# --------------------------------------------------------------------------- #
def _lm(w, i):
    return (w[i][0], w[i][1], w[i][2])


def _mid(w, i, j):
    return _scale(_add(_lm(w, i), _lm(w, j)), 0.5)


def _end_dir(skel, bone, fallback):
    off = skel.ends.get(bone)
    if off and _norm(off) > 1e-6:
        return off
    return fallback


def _hand_dir(skel, side):
    """Dirección muñeca -> nudillos en el esqueleto: promedio de los OFFSET de los dedos."""
    acc = (0.0, 0.0, 0.0)
    for nm in ("Index", "Middle", "Ring", "Pinky"):
        for cand in (f"{side}InHand{nm}", f"{side}Hand{nm}1"):
            it = skel.by_name.get(cand)
            if it and it["parent"] == f"{side}Hand":
                acc = _add(acc, it["offset"])
                break
    return acc if _norm(acc) > 1e-6 else (-1.0 if side == "Right" else 1.0, 0.0, 0.0)


class _Dir(tuple):
    """Vector unitario del traje que además recuerda de qué hueso sale (bone), su orientación global
    en ese cuadro (G) y la dirección del segmento en el marco del hueso (d). Se usa para corregir la
    dirección completa de hombros, brazos y antebrazos sin cambiar la forma (g, w, a, b) de las muestras."""


def _probe_dir(G, bone, d):
    v = _Dir(_mv(G[bone], d))
    v.bone, v.G, v.d = bone, G[bone], d
    return v


def _child_dir(skel, bone, child):
    off = skel.by_name[child]["offset"]
    return _unit(off) or (1.0, 0.0, 0.0)


def pair_defs(skel):
    """Lista de (grupo, peso, f_imu(G, P) -> vector, f_cam(w) -> vector, puntos de MediaPipe, sonda).
    sonda = (hueso, dirección local) en los segmentos de dirección completa (FULL_GROUPS), si no None."""
    B = skel.by_name
    defs = []

    def have(*names):
        return all(n in B for n in names)

    if have("RightUpLeg", "LeftUpLeg"):
        defs.append(("pelvis", 1.0, lambda G, P: _sub(P["RightUpLeg"], P["LeftUpLeg"]),
                     lambda w: _sub(_lm(w, LM["r_hip"]), _lm(w, LM["l_hip"])), ("r_hip", "l_hip")))
    if have("Spine3"):
        # Rumbo del tronco con SU sensor (eje lateral de Spine3; +x apunta a la izquierda) frente a la
        # línea de los hombros. Antes se usaba la posición de los hombros, que depende de los sensores
        # de las escápulas: si esos estaban mal, también salía mal el tronco.
        defs.append(("tronco", 1.0, lambda G, P: _mv(G["Spine3"], (-1.0, 0.0, 0.0)),
                     lambda w: _sub(_lm(w, LM["r_sh"]), _lm(w, LM["l_sh"])), ("r_sh", "l_sh")))
    elif have("RightArm", "LeftArm"):
        defs.append(("tronco", 1.0, lambda G, P: _sub(P["RightArm"], P["LeftArm"]),
                     lambda w: _sub(_lm(w, LM["r_sh"]), _lm(w, LM["l_sh"])), ("r_sh", "l_sh")))
    if have("Spine", "Neck"):
        defs.append(("tronco", 0.5, lambda G, P: _sub(P["Neck"], P["Spine"]),
                     lambda w: _sub(_mid(w, LM["r_sh"], LM["l_sh"]), _mid(w, LM["r_hip"], LM["l_hip"])),
                     ("r_sh", "l_sh", "r_hip", "l_hip")))
    if have("Head"):
        defs.append(("cabeza", 0.7, lambda G, P: _mv(G["Head"], (-1.0, 0.0, 0.0)),
                     lambda w: _sub(_lm(w, LM["r_ear"]), _lm(w, LM["l_ear"])), ("r_ear", "l_ear")))
    for side, s, lo in (("Right", "R", "r"), ("Left", "L", "l")):
        up, leg, foot = f"{side}UpLeg", f"{side}Leg", f"{side}Foot"
        if have(up, leg):
            defs.append((f"{s}_muslo", 1.0, lambda G, P, up=up, leg=leg: _sub(P[leg], P[up]),
                         lambda w, lo=lo: _sub(_lm(w, LM[lo + "_kn"]), _lm(w, LM[lo + "_hip"])),
                         (lo + "_kn", lo + "_hip")))
        if have(leg, foot):
            defs.append((f"{s}_canilla", 1.0, lambda G, P, leg=leg, foot=foot: _sub(P[foot], P[leg]),
                         lambda w, lo=lo: _sub(_lm(w, LM[lo + "_an"]), _lm(w, LM[lo + "_kn"])),
                         (lo + "_an", lo + "_kn")))
        if have(foot):
            fd = _end_dir(skel, foot, (0.0, 0.0, 1.0))
            fd = (fd[0], 0.0, fd[2]) if abs(fd[0]) + abs(fd[2]) > 1e-6 else (0.0, 0.0, 1.0)
            defs.append((f"{s}_pie", 0.8, lambda G, P, foot=foot, fd=fd: _mv(G[foot], fd),
                         lambda w, lo=lo: _sub(_lm(w, LM[lo + "_toe"]), _lm(w, LM[lo + "_heel"])),
                         (lo + "_toe", lo + "_heel")))
        sh, arm, fore, hand = f"{side}Shoulder", f"{side}Arm", f"{side}ForeArm", f"{side}Hand"
        if have(sh, arm):
            # Escápula: del centro de los hombros (base del cuello) al hombro de ese lado
            d = _child_dir(skel, sh, arm)
            defs.append((f"{s}_hombro", 0.8, lambda G, P, sh=sh, d=d: _probe_dir(G, sh, d),
                         lambda w, lo=lo: _sub(_lm(w, LM[lo + "_sh"]), _mid(w, LM["r_sh"], LM["l_sh"])),
                         ("r_sh", "l_sh"), (sh, d)))
        if have(arm, fore):
            d = _child_dir(skel, arm, fore)
            defs.append((f"{s}_brazo", 1.0, lambda G, P, arm=arm, d=d: _probe_dir(G, arm, d),
                         lambda w, lo=lo: _sub(_lm(w, LM[lo + "_el"]), _lm(w, LM[lo + "_sh"])),
                         (lo + "_el", lo + "_sh"), (arm, d)))
        if have(fore, hand):
            d = _child_dir(skel, fore, hand)
            defs.append((f"{s}_antebrazo", 1.0, lambda G, P, fore=fore, d=d: _probe_dir(G, fore, d),
                         lambda w, lo=lo: _sub(_lm(w, LM[lo + "_wr"]), _lm(w, LM[lo + "_el"])),
                         (lo + "_wr", lo + "_el"), (fore, d)))
        if have(hand):
            hd = _hand_dir(skel, side)
            defs.append((f"{s}_mano", 0.4, lambda G, P, hand=hand, hd=hd: _mv(G[hand], hd),
                         lambda w, lo=lo: _sub(_mid(w, LM[lo + "_index"], LM[lo + "_pinky"]), _lm(w, LM[lo + "_wr"])),
                         (lo + "_index", lo + "_pinky", lo + "_wr")))
    return defs


# --------------------------------------------------------------------------- #
# Rotación óptima (Horn, con cuaterniones) y ajuste de rumbo cerrado
# --------------------------------------------------------------------------- #
def _jacobi_max_eigvec(A, iters=60):
    """Vector propio del mayor valor propio de una matriz simétrica 4x4 (Jacobi)."""
    n = 4
    a = [list(r) for r in A]
    v = [[1.0 if i == j else 0.0 for j in range(n)] for i in range(n)]
    for _ in range(iters):
        off = sum(a[i][j] ** 2 for i in range(n) for j in range(n) if i != j)
        if off < 1e-18:
            break
        for p in range(n - 1):
            for q in range(p + 1, n):
                if abs(a[p][q]) < 1e-15:
                    continue
                th = (a[q][q] - a[p][p]) / (2 * a[p][q])
                t = (1.0 if th >= 0 else -1.0) / (abs(th) + math.sqrt(th * th + 1))
                c = 1 / math.sqrt(t * t + 1)
                s = t * c
                for k in range(n):
                    akp, akq = a[k][p], a[k][q]
                    a[k][p], a[k][q] = c * akp - s * akq, s * akp + c * akq
                for k in range(n):
                    apk, aqk = a[p][k], a[q][k]
                    a[p][k], a[q][k] = c * apk - s * aqk, s * apk + c * aqk
                for k in range(n):
                    vkp, vkq = v[k][p], v[k][q]
                    v[k][p], v[k][q] = c * vkp - s * vkq, s * vkp + c * vkq
    best = max(range(n), key=lambda i: a[i][i])
    return [v[k][best] for k in range(n)]


def best_rotation(samples):
    """R que minimiza Σ w·|b − R·a|² (a, b unitarios). samples: (w, a, b)."""
    S = [[0.0] * 3 for _ in range(3)]
    for w, a, b in samples:
        for i in range(3):
            for j in range(3):
                S[i][j] += w * a[i] * b[j]
    (xx, xy, xz), (yx, yy, yz), (zx, zy, zz) = S
    N = [[xx + yy + zz, yz - zy, zx - xz, xy - yx],
         [yz - zy, xx - yy - zz, xy + yx, zx + xz],
         [zx - xz, xy + yx, -xx + yy - zz, yz + zy],
         [xy - yx, zx + xz, yz + zy, -xx - yy + zz]]
    w, x, y, z = _jacobi_max_eigvec(N)
    nq = math.sqrt(w * w + x * x + y * y + z * z) or 1.0
    w, x, y, z = w / nq, x / nq, y / nq, z / nq
    return ((1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)),
            (2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)),
            (2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)))


def best_yaw(samples):
    """ψ (grados) que maximiza Σ w·c·Rumbo(ψ)·a, con c = b ya llevado al mundo del traje."""
    C = S = 0.0
    for w, a, c in samples:
        C += w * (c[0] * a[0] + c[2] * a[2])
        S += w * (c[0] * a[2] - c[2] * a[0])
    return math.degrees(math.atan2(S, C))


def _quat_to_mat(q):
    w, x, y, z = q
    return ((1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)),
            (2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)),
            (2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)))


def _mat_to_quat(M):
    t = M[0][0] + M[1][1] + M[2][2]
    if t > 0:
        s = math.sqrt(t + 1.0) * 2
        q = (0.25 * s, (M[2][1] - M[1][2]) / s, (M[0][2] - M[2][0]) / s, (M[1][0] - M[0][1]) / s)
    elif M[0][0] > M[1][1] and M[0][0] > M[2][2]:
        s = math.sqrt(1.0 + M[0][0] - M[1][1] - M[2][2]) * 2
        q = ((M[2][1] - M[1][2]) / s, 0.25 * s, (M[0][1] + M[1][0]) / s, (M[0][2] + M[2][0]) / s)
    elif M[1][1] > M[2][2]:
        s = math.sqrt(1.0 + M[1][1] - M[0][0] - M[2][2]) * 2
        q = ((M[0][2] - M[2][0]) / s, (M[0][1] + M[1][0]) / s, 0.25 * s, (M[1][2] + M[2][1]) / s)
    else:
        s = math.sqrt(1.0 + M[2][2] - M[0][0] - M[1][1]) * 2
        q = ((M[1][0] - M[0][1]) / s, (M[0][2] + M[2][0]) / s, (M[1][2] + M[2][1]) / s, 0.25 * s)
    n = math.sqrt(sum(c * c for c in q)) or 1.0
    return tuple(c / n for c in q)


def _quat_mean(qs):
    """Promedio de rotaciones (cuaterniones alineados en signo y normalizados)."""
    ref = qs[0]
    acc = [0.0] * 4
    for q in qs:
        sgn = 1.0 if sum(a * b for a, b in zip(q, ref)) >= 0 else -1.0
        for i in range(4):
            acc[i] += sgn * q[i]
    n = math.sqrt(sum(c * c for c in acc)) or 1.0
    return tuple(c / n for c in acc)


def _rot_between(d, u):
    """Rotación mínima que lleva el vector unitario d a u (sin giro alrededor del segmento: ese giro
    no se ve con un solo vector y no cambia dónde quedan las articulaciones)."""
    c = max(-1.0, min(1.0, _dot(d, u)))
    ax = (d[1] * u[2] - d[2] * u[1], d[2] * u[0] - d[0] * u[2], d[0] * u[1] - d[1] * u[0])
    n = _norm(ax)
    if n < 1e-9:
        return ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))
    th = math.atan2(n, c)
    h = math.sin(th / 2) / n
    return _quat_to_mat((math.cos(th / 2), ax[0] * h, ax[1] * h, ax[2] * h))


def _rot_angle(M):
    return math.degrees(math.acos(max(-1.0, min(1.0, (M[0][0] + M[1][1] + M[2][2] - 1) / 2))))


# --------------------------------------------------------------------------- #
# Sincronización cámara ↔ traje
# --------------------------------------------------------------------------- #
def _interp(ts, vs, t):
    k = bisect.bisect_left(ts, t)
    if k <= 0:
        return vs[0]
    if k >= len(ts):
        return vs[-1]
    t0, t1 = ts[k - 1], ts[k]
    f = 0.0 if t1 == t0 else (t - t0) / (t1 - t0)
    return vs[k - 1] + f * (vs[k] - vs[k - 1])


def _zs(v):
    m = sum(v) / len(v)
    s = math.sqrt(sum((x - m) ** 2 for x in v) / len(v))
    return [(x - m) / s for x in v] if s > 1e-9 else None


def estimate_lag(imu_t, imu_h, cam_t, cam_h):
    """Retardo de la cámara (s): t_traje = t_cámara − lag. Compara la altura de la cadera
    (traje) con la altura de la cadera en la imagen (cámara)."""
    if len(cam_t) < 20 or len(imu_t) < 20:
        return 0.0, None
    cz = _zs(cam_h)
    if cz is None:
        return 0.0, None
    best = (-2.0, 0.0)
    lag = -MAX_LAG_S
    while lag <= MAX_LAG_S + 1e-9:
        iv = [_interp(imu_t, imu_h, t - lag) for t in cam_t]
        iz = _zs(iv)
        if iz:
            r = sum(a * b for a, b in zip(cz, iz)) / len(cz)
            if r > best[0]:
                best = (r, lag)
        lag += 0.01
    return round(best[1], 3), round(best[0], 3)


# --------------------------------------------------------------------------- #
# Ajuste principal
# --------------------------------------------------------------------------- #
def _samples(skel, defs, imu_frames, cam_frames, lag):
    """Muestras (grupo, peso_base, a_imu_unitario, b_cam_crudo). b queda sin normalizar porque la
    escala de profundidad de MediaPipe (z) se ajusta después."""
    ts = [f[0] for f in imu_frames]
    out, used_frames = [], 0
    for cf in cam_frames:
        t = cf["t"] - lag
        k = bisect.bisect_left(ts, t)
        cand = [i for i in (k - 1, k) if 0 <= i < len(ts)]
        if not cand:
            continue
        i = min(cand, key=lambda j: abs(ts[j] - t))
        if abs(ts[i] - t) > 0.05:
            continue
        row = imu_frames[i][1]
        G = skel.globals(row)
        P = skel.positions(row, G)
        w = cf["w"]
        vis = cf.get("v") or [1.0] * 33
        got = False
        turned = cf.get("ph") in TURN_PHASES
        for grp, wb, f_imu, f_cam, lms, *_probe in defs:
            if turned and grp not in FULL_GROUPS:
                continue
            v = min(vis[LM[n]] for n in lms)
            if v < MIN_VIS:
                continue
            raw_a, b = f_imu(G, P), f_cam(w)
            a = raw_a if isinstance(raw_a, _Dir) else _unit(raw_a)
            if a is None or _norm(b) < 1e-6:
                continue
            out.append((grp, wb * v, a, b))
            got = True
        used_frames += got
    return out, used_frames


def _with_depth(samples, k, flip):
    """Aplica la escala de profundidad k (y el sentido de z) a los vectores de la cámara."""
    kz = -k if flip else k
    out = []
    for g, w, a, b in samples:
        u = _unit((b[0], b[1], kz * b[2]))
        if u is not None:
            out.append((g, w, a, u))
    return out


def _consensus(vals, tol=OK_DEG):
    """Referencia común de rumbo = el valor en el que coinciden MÁS sensores (cada uno vale un voto).

    vals: [(psi, peso)]. Antes era una mediana ponderada por información, pero el tronco y la pelvis
    (líneas de hombros y caderas, siempre horizontales) pesan tanto que un tronco girado 90° más un par
    de sensores desviados la arrastraban y corrían a todos los demás. Aquí gana el grupo más grande de
    sensores que están de acuerdo (±tol); el peso solo desempata y promedia dentro del grupo."""
    if not vals:
        return 0.0
    best = None
    for c, _w in vals:
        ins = [(v, w) for v, w in vals if abs(v - c) <= tol]
        key = (len(ins), sum(w for _v, w in ins))
        if best is None or key > best[0]:
            best = (key, ins)
    # Refinar: la ventana alrededor de un sensor puede abarcar hasta 2·tol y meter a un vecino desviado;
    # se centra en la mediana del grupo (sin pesos, para que tronco/pelvis no dominen) y se repite.
    m = statistics.median(v for v, _w in best[1])
    for _ in range(5):
        ins = [v for v, _w in vals if abs(v - m) <= tol] or [m]
        m2 = statistics.median(ins)
        if abs(m2 - m) < 1e-6:
            break
        m = m2
    return m


def _solve(samples, groups, iters=10, psi0=None, core_excl=()):
    """Ajuste alternado robusto: R_cam y un ψ por grupo. Devuelve (R, psi, pesos, error mediano).
    core_excl: grupos que no votan en la referencia común (los de dirección completa: su rumbo se
    puede intercambiar en parte con la corrección de dirección)."""
    psi = dict(psi0) if psi0 else {g: 0.0 for g in groups}
    rw = [1.0] * len(samples)
    R = None
    for _outer in range(3):
        for _ in range(iters):
            R = best_rotation([(w * r, _yaw_vec(psi.get(g, 0.0), a), b) for (g, w, a, b), r in zip(samples, rw)])
            Rt = tr(R)
            by = {g: [] for g in groups}
            for (g, w, a, b), r in zip(samples, rw):
                by[g].append((w * r, a, _mv(Rt, b)))
            for g in groups:
                if by[g]:
                    psi[g] = best_yaw(by[g])
            # El rumbo de la cámara y los ψ solo se conocen salvo un giro común: se fija con la mayoría
            # de los sensores (consenso) y recién ahí se limita cada ψ. Así el límite se aplica respecto
            # a "los sensores que están bien" y no respecto a una referencia arbitraria.
            core = ([g for g in groups if g in CORE_GROUPS and g not in core_excl and by[g]] or
                    [g for g in groups if g in CORE_GROUPS and by[g]] or [g for g in groups if by[g]])
            m = _consensus([(psi[g], len(by[g])) for g in core])
            R = mul(R, _yaw(m))
            for g in groups:
                # un sensor no puede estar girado más de MAX_PSI: evita confundir "hacia la cámara"
                # con "alejándose de la cámara" (la profundidad es lo menos preciso de MediaPipe)
                psi[g] = max(-MAX_PSI, min(MAX_PSI, psi[g] - m))
        # pesos robustos: los cuadros con error grande (oclusión, punto mal detectado) pesan menos
        res = [_angle(b, _mv(R, _yaw_vec(psi[g], a))) for (g, _w, a, b) in samples]
        rw = [1.0 / (1.0 + (x / 20.0) ** 2) for x in res]
    # Puntaje para elegir la escala de profundidad: error cuadrático medio ponderado (truncado),
    # sensible a errores sistemáticos (la mediana no lo es).
    tw = sum(w for (_g, w, _a, _b) in samples) or 1.0
    score = math.sqrt(sum(w * min(x, 30.0) ** 2 for (_g, w, _a, _b), x in zip(samples, res)) / tw)
    return R, psi, rw, score


def _wmedian(vals):
    """Mediana ponderada de [(valor, peso)]."""
    vals = sorted(vals)
    tot = sum(w for _v, w in vals)
    acc = 0.0
    for v, w in vals:
        acc += w
        if acc >= tot / 2:
            return v
    return 0.0


STAND_PHASES = {"quieto", "quieto_fin"}
# Ejercicios con la persona girada respecto a la cámara: sirven para hombros, brazos y antebrazos. Para el
# resto (caderas, hombros como línea, piernas) dejan su dirección en la profundidad, lo que peor mide
# MediaPipe, así que esos cuadros no se usan para los demás grupos.
TURN_PHASES = {"t_45_der", "lado_der", "t_45_izq", "lado_izq"}
FOOT_TILT_OK = 5.0       # inclinación del pie (de pie, apoyado) por debajo de esto = bien
FOOT_TILT_SENSOR = 8.0   # inclinación desde la que se asume sensor mal puesto/calibrado (no brújula)


def foot_offsets(skel, imu_frames, cam_frames, lag, R, k, flip, psi):
    """Corrección COMPLETA de cada pie (no solo rumbo).

    Axis Neuron a veces deja el pie "quebrado": inclinado o girado sin sentido. Cuando la persona
    está de pie y quieta, con el pie apoyado en el piso, se sabe cómo DEBE estar: plano (planta
    horizontal) y apuntando hacia donde la cámara ve el talón→punta. Primero se aplica el rumbo
    estimado con toda la rutina (ψ, marco del mundo) y lo que falte se corrige con una rotación fija
    en el marco del sensor: G_corregida = Rumbo(ψ) · G_medida · C, con C promediada en los cuadros quietos."""
    ts = [f[0] for f in imu_frames]
    labeled = [c for c in cam_frames if c.get("ph")]
    stand = [c for c in labeled if c.get("ph") in STAND_PHASES] if labeled else []
    if not labeled:                       # sin etiquetas de fase: cuadros con la cadera arriba y quieta
        hips = skel.by_name["Hips"]
        if hips["pos"]:
            hy = sorted(f[1][hips["pos"][1]] for f in imu_frames)
            top = hy[int(0.95 * (len(hy) - 1))]
            for c in cam_frames:
                i = max(0, min(len(ts) - 1, bisect.bisect_left(ts, c["t"] - lag)))
                if imu_frames[i][1][hips["pos"][1]] >= top - 2.0:
                    stand.append(c)
    kz = -k if flip else k
    Rt = tr(R)

    def match(c):
        i = bisect.bisect_left(ts, c["t"] - lag)
        cand = [j for j in (i - 1, i) if 0 <= j < len(ts)]
        if not cand:
            return None
        j = min(cand, key=lambda jj: abs(ts[jj] - (c["t"] - lag)))
        return j if abs(ts[j] - (c["t"] - lag)) <= 0.05 else None

    def foot_vec(c, lo):
        vis = c.get("v") or [1.0] * 33
        if min(vis[LM[lo + "_toe"]], vis[LM[lo + "_heel"]]) < MIN_VIS:
            return None
        b = _sub(_lm(c["w"], LM[lo + "_toe"]), _lm(c["w"], LM[lo + "_heel"]))
        return _unit((b[0], b[1], kz * b[2]))

    stand_set = {id(c) for c in stand}
    # cuadros con el pie visible: los quietos para la referencia, todos para elegir el modelo
    rows = []
    for c in cam_frames:
        j = match(c)
        if j is not None:
            rows.append((c, skel.globals(imu_frames[j][1]), id(c) in stand_set))
    out = {}
    for side, s, lo in (("Right", "R", "r"), ("Left", "L", "l")):
        foot = f"{side}Foot"
        if foot not in skel.by_name:
            continue
        fd = _end_dir(skel, foot, (0.0, 0.0, 1.0))
        # dirección talón→punta del pie apoyado = parte horizontal del hueso del pie (como en pair_defs)
        fd = (fd[0], 0.0, fd[2]) if abs(fd[0]) + abs(fd[2]) > 1e-6 else (0.0, 0.0, 1.0)
        th0 = math.degrees(math.atan2(fd[0], fd[2]))
        fdu = _unit(fd)
        Yg = _yaw(psi.get(f"{s}_pie", 0.0))
        I3 = _yaw(0.0)
        q_a, q_b, tilts, yaws, dyn = [], [], [], [], []
        for c, Gall, is_stand in rows:
            b = foot_vec(c, lo)
            if b is None:
                continue
            G = Gall[foot]
            dyn.append((G, b))
            if not is_stand:
                continue
            cw = _mv(Rt, b)
            if math.hypot(cw[0], cw[2]) < 1e-6:
                continue
            th = math.degrees(math.atan2(cw[0], cw[2]))
            T = _yaw(th - th0)                                  # pie plano apuntando a donde lo ve la cámara
            q_a.append(_mat_to_quat(mul(tr(mul(Yg, G)), T)))   # (a) rumbo del mundo + resto fijo
            q_b.append(_mat_to_quat(mul(tr(G), T)))            # (b) todo fijo en el marco del sensor
            up = _mv(G, (0.0, 1.0, 0.0))
            tilts.append(math.degrees(math.acos(max(-1.0, min(1.0, up[1])))))
            fwd = _mv(G, fd)
            yaws.append(((math.degrees(math.atan2(fwd[0], fwd[2])) - th + 180) % 360) - 180)
        if len(q_a) < 8:
            continue
        Ca, Cb = _quat_to_mat(_quat_mean(q_a)), _quat_to_mat(_quat_mean(q_b))
        # Se elige el modelo que mejor sigue a la cámara durante TODA la rutina (pies en V, piernas
        # al lado, sentadillas): rumbo magnético (a) o sensor mal puesto/calibrado (b).
        ea = statistics.median(_angle(b, _mv(R, _mv(mul(Yg, mul(G, Ca)), fdu))) for G, b in dyn)
        eb = statistics.median(_angle(b, _mv(R, _mv(mul(I3, mul(G, Cb)), fdu))) for G, b in dyn)
        e0 = statistics.median(_angle(b, _mv(R, _mv(G, fdu))) for G, b in dyn)
        tilt, yaw = statistics.median(tilts), statistics.median(yaws)
        # La brújula solo puede girar el pie alrededor de la vertical: si de pie está además
        # INCLINADO, el problema es del sensor (mal puesto o mal calibrado) → todo en el marco del
        # sensor, salvo que el rumbo del mundo siga claramente mejor a la cámara.
        # Pie sin inclinación: con el pie plano los dos modelos explican igual los cuadros quietos; se asume
        # brújula (rumbo del mundo), que es lo habitual, salvo que el sensor mal puesto sea claramente mejor.
        # Con el pie inclinado (≥ 8°) se asume sensor mal puesto, salvo que la brújula sea claramente mejor.
        use_yaw = not (eb + 3.0 < ea) if tilt < FOOT_TILT_SENSOR else (ea + 3.0 < eb)
        C = Ca if use_yaw else Cb
        out[f"{s}_pie"] = {"bone": foot, "q": [round(x, 6) for x in _mat_to_quat(C)], "use_yaw": use_yaw,
                          "tilt_deg": round(tilt, 1), "yaw_deg": round(-yaw, 1), "n": len(q_a),
                          "error_before_deg": round(e0, 1), "error_after_deg": round(min(ea, eb), 1),
                          "needed": tilt >= FOOT_TILT_OK or abs(yaw) >= OK_DEG or _rot_angle(C) >= FOOT_TILT_OK,
                          "angle_deg": round(_rot_angle(C), 1)}
    return out


LENGTH_GROUPS = {"R_brazo", "L_brazo", "R_antebrazo", "L_antebrazo", "R_muslo", "L_muslo", "R_canilla", "L_canilla"}


def depth_scale(raw):
    """Escala de la profundidad de MediaPipe: la k que hace más constante el largo de cada segmento
    a lo largo de la rutina (log-varianza mínima). 1.0 si no hay datos para estimarla."""
    by = {}
    for g, w, _a, b in raw:
        if g in LENGTH_GROUPS:
            by.setdefault(g, []).append((w, b[0] ** 2 + b[1] ** 2, b[2] ** 2))
    by = {g: v for g, v in by.items() if len(v) >= 20}
    if not by:
        return 1.0

    def cost(k):
        tot = 0.0
        for v in by.values():
            ls = [(w, math.log(max(1e-9, xy + k * k * z))) for w, xy, z in v]
            sw = sum(w for w, _ in ls) or 1.0
            m = sum(w * l for w, l in ls) / sw
            tot += sum(w * (l - m) ** 2 for w, l in ls) / sw
        return tot

    ks = [0.5 + 0.02 * i for i in range(76)]          # 0.5 … 2.0
    best = min(ks, key=cost)
    fine = [best + 0.002 * i for i in range(-10, 11)]
    return min(fine, key=cost)


def trunk_vs_pelvis(skel, imu_frames, cam_frames, lag, corr=None):
    """Giro del tronco respecto a la cadera (°) con la persona de pie y quieta: mediana de la diferencia
    de rumbo entre el hueso más alto del tronco y Hips. En una persona de pie es ~0°; Axis Neuron a veces
    lo deja en ~90° ("siempre torcidos"). corr: Corrector para medirlo después de corregir."""
    top = next((b for b in ("Spine3", "Spine2", "Spine1", "Spine") if b in skel.by_name), None)
    if top is None or "Hips" not in skel.by_name or not imu_frames:
        return None
    ts = [f[0] for f in imu_frames]
    stand = [c["t"] for c in cam_frames if c.get("ph") in STAND_PHASES]
    if not stand:
        return None
    stand = stand[::max(1, len(stand) // 60)]
    diffs = []
    for t in stand:
        i = max(0, min(len(ts) - 1, bisect.bisect_left(ts, t - lag)))
        row = imu_frames[i][1]
        if corr is not None:
            row = corr.apply(row)
        G = skel.globals(row)
        h = [math.degrees(math.atan2(G[b][0][2], G[b][2][2])) for b in (top, "Hips")]
        diffs.append((h[0] - h[1] + 180.0) % 360.0 - 180.0)
    return round(statistics.median(diffs), 1) if diffs else None


def fit(skel, imu_frames, cam_frames, max_cam_fps=15.0, only=None):
    """Calibración con cámara.

    only: set de grupos a corregir (calibración parcial elegida por el operador) o None = todos.
    Los grupos no elegidos se usan igual como referencia (orientación de la cámara y consenso del
    rumbo), pero quedan con estado "no_sel" y no entran en psi_apply ni en bone_apply.

    bone_apply: {hueso: cuaternión} rotación fija en el marco del hueso (pies «quebrados» y dirección
    completa de hombros, brazos y antebrazos).

    imu_frames: [(t, canales)] del traje (t = time.time() del computador).
    cam_frames: [{"t": s, "w": 33×[x,y,z] (worldLandmarks, m), "v": 33×visibilidad, "hy": y de la cadera
                  en la imagen (0..1, hacia abajo)}].
    Devuelve un dict (JSON) con la corrección por grupo y los errores antes/después."""
    rep = {"ok": False, "warnings": [], "groups": {}, "n_cam_frames": len(cam_frames),
           "n_imu_frames": len(imu_frames), "only": sorted(only) if only else None}
    chosen = (lambda g: True) if not only else (lambda g: g in only)
    if not skel.ok:
        rep["error"] = "El esqueleto del traje no tiene pelvis y piernas: no se puede calibrar."
        return rep
    if not skel.writable:
        rep["error"] = "Los canales del BVH no están en orden YXZ (Axis Neuron): no se puede aplicar la corrección."
        return rep
    if len(cam_frames) < 30 or len(imu_frames) < 30:
        rep["error"] = "Muy pocos datos: la cámara o el traje no enviaron suficientes cuadros."
        return rep
    imu_frames = sorted(imu_frames, key=lambda f: f[0])
    cam_frames = sorted((c for c in cam_frames if c.get("w") and len(c["w"]) >= 33), key=lambda c: c["t"])

    # 1) Sincronización por la altura de la cadera (las sentadillas de la rutina)
    hips = skel.by_name["Hips"]
    if hips["pos"]:
        imu_h = [f[1][hips["pos"][1]] for f in imu_frames]
    else:
        imu_h = [skel.positions(f[1], skel.globals(f[1]))["Hips"][1] for f in imu_frames]
    ch = [(c["t"], -c["hy"]) for c in cam_frames if c.get("hy") is not None]
    lag, lag_r = estimate_lag([f[0] for f in imu_frames], imu_h, [a for a, _ in ch], [b for _, b in ch])
    rep["lag_s"], rep["lag_corr"] = lag, lag_r
    if lag_r is None or lag_r < 0.6:
        rep["warnings"].append("No se pudo sincronizar bien la cámara con el traje (¿se hicieron las sentadillas "
                               "de la rutina?). Se usó la hora del computador sin ajuste.")
        lag = 0.0

    # 2) Pares de vectores (como mucho ~15 cuadros/s de cámara: suficiente y más rápido)
    step, last, sel = 1.0 / max_cam_fps, -1e9, []
    for c in cam_frames:
        if c["t"] - last >= step * 0.9:
            sel.append(c)
            last = c["t"]
    defs = pair_defs(skel)
    raw, used = _samples(skel, defs, imu_frames, sel, lag)
    if len(raw) < 50:
        rep["error"] = "La cámara no vio el cuerpo completo (o con poca visibilidad). Revisa el encuadre y la luz."
        return rep
    groups = sorted({s[0] for s in raw})
    rep["n_frames_used"] = used

    # 3) Sentido y escala de la profundidad de MediaPipe (z es la coordenada menos precisa)
    tried = {}

    excl = {g for g in FULL_GROUPS if chosen(g)}

    def run(k, flip, psi0=None):
        key = (round(k, 3), flip)
        if key not in tried:
            S = _with_depth(raw, k, flip)
            tried[key] = (S,) + _solve(S, groups, psi0=psi0, core_excl=excl | ignore)
        return tried[key]

    # k multiplica la z de MediaPipe (k > 1 = MediaPipe "aplastó" la profundidad). Se estima con el
    # largo de los segmentos, que no cambia: el mismo brazo apunta a la cámara (brazos al frente) y de
    # lado (en cruz); el muslo pasa de vertical a apuntar a la cámara en la sentadilla.
    k_best = depth_scale(raw)
    # Hombros, brazos y antebrazos NO elegidos: pueden tener un error de dirección (no solo de rumbo) que
    # aquí no se corrige; si entraran al ajuste inclinarían la orientación de la cámara para todos. Se
    # quedan en la tabla (como «No elegido») pero con peso 0.
    ignore = {g for g in FULL_GROUPS if not chosen(g)}
    if ignore:
        raw = [(g, 0.0 if g in ignore else w, a, b) for (g, w, a, b) in raw]
    flip = min((False, True), key=lambda f: run(k_best, f)[4])
    k_best = (round(k_best, 3), flip)
    samples, R, psi, rw, _med = tried[k_best]
    rep["camera_depth_flipped"], rep["camera_depth_scale"] = flip, k_best[0]

    # 3b) Dirección completa de hombros, brazos y antebrazos elegidos. Para cada hueso se busca la
    #     dirección u del segmento en el marco del sensor que mejor explica lo que ve la cámara:
    #         b ≈ R·Rumbo(ψ)·G·u   =>   u ∝ Σ w·Gᵀ·Rumbo(−ψ)·Rᵀ·b   (+ un poco de "no cambiar")
    #     y se alterna con R y ψ. Con la persona girada (45°, de lado) se separa lo que es rumbo del
    #     mundo (brújula) de lo que es el sensor mal puesto o mal calibrado.
    samples0 = samples
    full = [g for g in groups if g in FULL_GROUPS and chosen(g)]
    U, Ud = {}, {}
    for _it in range(4 if full else 0):
        Rt = tr(R)
        acc, wt = {}, {}
        for (g, w, a, b), r in zip(samples, rw):
            if g not in full or not isinstance(a, _Dir):
                continue
            v = _mv(tr(a.G), _yaw_vec(-psi.get(g, 0.0), _mv(Rt, b)))
            acc[a.bone] = _add(acc.get(a.bone, (0.0, 0.0, 0.0)), _scale(v, w * r))
            wt[a.bone] = wt.get(a.bone, 0.0) + w * r
            Ud[a.bone] = a.d
        for bone, x in acc.items():
            U[bone] = _unit(_add(x, _scale(Ud[bone], DIR_PRIOR * wt[bone]))) or Ud[bone]
        new = []
        for (g, w, a, b) in samples0:
            if isinstance(a, _Dir) and a.bone in U:
                a2 = _probe_dir({a.bone: a.G}, a.bone, U[a.bone])
                a2.d = a.d                      # se conserva la dirección original del esqueleto
                a = a2
            new.append((g, w, a, b))
        samples = new
        R, psi, rw, _ = _solve(samples, groups, psi0=psi, core_excl=excl | ignore)

    # 4) Error antes (solo la mejor orientación de cámara, sin corregir rumbos ni direcciones)
    R0 = best_rotation([(w, a, b) for (_g, w, a, b) in samples0])
    for _ in range(3):
        res0 = [_angle(b, _mv(R0, a)) for (_g, _w, a, b) in samples0]
        rw0 = [1.0 / (1.0 + (x / 20.0) ** 2) for x in res0]
        R0 = best_rotation([(w * r, a, b) for (_g, w, a, b), r in zip(samples0, rw0)])

    # 5) Observabilidad: el rumbo solo se ve si el segmento tiene componente horizontal.
    #    info = Σ peso·|a_horizontal|² (equivale a "cuadros con el segmento horizontal").
    stats = {}
    for g in groups:
        S = [(w * r, a) for (gg, w, a, _b), r in zip(samples, rw) if gg == g]
        info = sum(w * (a[0] ** 2 + a[2] ** 2) for w, a in S)
        stats[g] = {"n": len(S), "info": info,
                    "sd": math.degrees(0.15 / math.sqrt(info)) if info > 1e-9 else None}
    observable = [g for g in groups if stats[g]["n"] >= MIN_SAMPLES and stats[g]["info"] >= MIN_INFO]

    # 6) Referencia: la mayoría de sensores (consenso) se toma como "bien"; se reportan los que se apartan
    # Los segmentos de dirección completa votan solo si su corrección de dirección salió pequeña: ahí su
    # rumbo es confiable (no se mezcló con la dirección). Así no quedan muy pocos votos.
    bone_of = {it["name"]: it["group"] for it in skel.items}
    dir_of = {}
    for b, u in U.items():
        g = bone_of.get(b)
        dir_of[g] = max(dir_of.get(g, 0.0), _angle(Ud[b], u))
    # Votan todos los segmentos que se ven (también cabeza, manos y pies): el consenso es por mayoría, así
    # que unos pocos votos malos no lo mueven, y con pocos votantes el ruido de cada uno sí lo movería.
    # Hombros, brazos y antebrazos solo votan si se calibró su dirección en esta rutina y salió pequeña:
    # si no se eligieron, su rumbo puede venir mezclado con un error de dirección que nadie midió.
    voters = [g for g in observable if g not in FULL_GROUPS or (g in excl and dir_of.get(g, 0.0) < DIR_OK_DEG)]
    m = _consensus([(psi[g], stats[g]["info"]) for g in voters] or
                   [(psi[g], stats[g]["info"]) for g in observable if g in CORE_GROUPS] or
                   [(psi[g], stats[g]["info"]) for g in observable]) if observable else 0.0
    R = mul(R, _yaw(m))
    for g in groups:
        psi[g] = psi[g] - m if g in observable else 0.0
    rep["camera_yaw_deg"] = round(math.degrees(math.atan2(R[0][2], R[2][2])), 1)

    for g in groups:
        S = [(a, b) for (gg, _w, a, b) in samples if gg == g]
        S0 = [(a, b) for (gg, _w, a, b) in samples0 if gg == g]
        before = statistics.median(_angle(b, _mv(R0, a)) for a, b in S0)
        after = statistics.median(_angle(b, _mv(R, _yaw_vec(psi[g], a))) for a, b in S)
        obs = g in observable
        if not chosen(g):
            status = "no_sel"
        elif not obs:
            status = "sin_datos"
        elif after > RESID_WARN_DEG and g in FLAG_GROUPS:
            status = "revisar"
        elif abs(psi[g]) < OK_DEG and max((_angle(Ud[b], U[b]) for b in U if bone_of.get(b) == g),
                                          default=0.0) < DIR_OK_DEG:
            status = "bien"
        else:
            status = "corregido"
        dirs = [_angle(Ud[b], U[b]) for b in U if bone_of.get(b) == g]
        rep["groups"][g] = {"label": GROUP_LABELS.get(g, g), "psi_deg": round(psi[g], 1),
                            "dir_deg": round(max(dirs), 1) if dirs else None,
                            "error_before_deg": round(before, 1), "error_after_deg": round(after, 1),
                            "n": stats[g]["n"], "info": round(stats[g]["info"], 1),
                            "precision_deg": round(stats[g]["sd"], 1) if stats[g]["sd"] else None,
                            "status": status}
        if status == "revisar":
            rep["warnings"].append(
                f"{GROUP_LABELS.get(g, g)}: aun corrigiendo el rumbo queda {after:.0f}° de diferencia con la cámara. "
                "Ese sensor tiene otro problema (correa suelta, sensor en otra posición del traje o calibración "
                "de Axis Neuron mal hecha): revísalo y recalibra.")
    missing = [GROUP_LABELS[g] for g in GROUPS if g in rep["groups"] and rep["groups"][g]["status"] == "sin_datos"]
    if missing:
        rep["warnings"].append("Sin datos suficientes para: " + ", ".join(missing) +
                               ". Esos segmentos no se corrigen (en la rutina deben moverse y verse en la cámara).")
    # 7) Pies: corrección completa (inclinación + rumbo) con los cuadros de pie y quieto
    feet = foot_offsets(skel, imu_frames, cam_frames, lag, R, k_best[0], flip, psi)
    rep["bone_apply"] = {}
    for g, f in feet.items():
        d = rep["groups"].get(g)
        if d is None:
            continue
        d["tilt_deg"], d["yaw_standing_deg"] = f["tilt_deg"], f["yaw_deg"]
        d["error_before_deg"], d["error_after_deg"] = f["error_before_deg"], f["error_after_deg"]
        d["foot_full"] = True
        if not f["use_yaw"]:
            d["psi_deg"] = 0.0          # todo el error va en la rotación fija del sensor
        if not chosen(g):
            d["status"] = "no_sel"
        elif f["needed"]:
            d["status"] = "corregido"
            if f["angle_deg"] >= 2.0:
                rep["bone_apply"][f["bone"]] = f["q"]
            if f["tilt_deg"] >= 25 or abs(f["yaw_deg"]) >= 45:
                rep["warnings"].append(
                    f"{d['label']}: Axis Neuron lo tenía {f['tilt_deg']:.0f}° inclinado y {abs(f['yaw_deg']):.0f}° girado "
                    "estando de pie (pie «quebrado»). Se corrige, pero revisa que el sensor del pie esté firme sobre el "
                    "empeine y apuntando hacia los dedos.")
        else:
            d["status"] = "bien"
    for bone, u in U.items():
        d = rep["groups"].get(bone_of.get(bone))
        if d and d["status"] in ("corregido", "revisar") and _angle(Ud[bone], u) >= 2.0:
            rep["bone_apply"][bone] = _mat_to_quat(_rot_between(Ud[bone], u))
    rep["psi"] = {g: rep["groups"][g]["psi_deg"] for g in groups}
    # Solo se aplican las correcciones claras: las de pocos grados son ruido de la cámara
    rep["psi_apply"] = {g: d["psi_deg"] for g, d in rep["groups"].items() if d["status"] in ("corregido", "revisar")}
    rep["error_before_deg"] = round(statistics.median(_angle(b, _mv(R0, a)) for (_g, _w, a, b) in samples0), 1)
    rep["error_after_deg"] = round(statistics.median(
        _angle(b, _mv(R, _yaw_vec(psi[g], a))) for (g, _w, a, b) in samples), 1)
    # 8) Tronco respecto a la cadera estando de pie (lo que se ve como "siempre torcidos")
    try:
        before = trunk_vs_pelvis(skel, imu_frames, cam_frames, lag)
        after = trunk_vs_pelvis(skel, imu_frames, cam_frames, lag,
                                Corrector(skel, rep["psi_apply"], rep["bone_apply"]))
    except Exception:          # noqa: BLE001 - es solo informativo
        before = after = None
    if before is not None and after is not None:
        rep["trunk_twist"] = {"before_deg": before, "after_deg": after}
        if abs(after) >= 20 and chosen("tronco") and chosen("pelvis"):   # en parcial lo avisa app.py
            rep["warnings"].append(
                f"El tronco sigue girado {abs(after):.0f}° respecto a la cadera estando de pie. Revisa los sensores del "
                "tronco y de la cadera (que estén centrados y firmes en la espalda) y repite la rutina; en el giro del "
                "tronco los pies deben quedar quietos apuntando a la cámara.")
    rep["ok"] = True
    return rep


# --------------------------------------------------------------------------- #
# Aplicar la corrección a cada cuadro
# --------------------------------------------------------------------------- #
class Corrector:
    """Gira la orientación global de los huesos de cada grupo alrededor de la vertical y
    recalcula los canales de rotación (YXZ). Las posiciones no se tocan."""

    def __init__(self, skel, psi_by_group, bone_offsets=None):
        """psi_by_group: giro de rumbo (°) por grupo, en el marco del mundo.
        bone_offsets: {hueso: cuaternión [w,x,y,z]} rotación fija en el marco del hueso (pies, hombros,
        brazos y antebrazos)."""
        self.skel = skel
        self.psi = {g: float(v) for g, v in (psi_by_group or {}).items() if abs(float(v)) >= 0.05}
        self.Y = {g: _yaw(v) for g, v in self.psi.items()}
        self.C = {b: _quat_to_mat(q) for b, q in (bone_offsets or {}).items() if b in skel.by_name}
        self.active = bool(self.Y or self.C) and skel.writable

    def apply(self, row):
        if not self.active:
            return row
        sk = self.skel
        out = list(row)
        G, Gn = {}, {}
        changed = {}
        for it in sk.items:
            name, parent = it["name"], it["parent"]
            L = sk.local_rot(it, row)
            G[name] = L if parent is None else mul(G[parent], L)
            Y = self.Y.get(it["group"])
            Gn[name] = mul(Y, G[name]) if Y is not None else G[name]
            if name in self.C:
                Gn[name] = mul(Gn[name], self.C[name])
            mine = Y is not None or name in self.C
            ch = mine or (parent is not None and changed.get(parent, False))
            changed[name] = mine
            if not ch or not it["rot"]:
                continue
            Ln = Gn[name] if parent is None else mul(tr(Gn[parent]), Gn[name])
            iy, ix, iz = it["rot"]
            y, x, z = decompose_yxz(Ln, z_hint=row[iz])
            # mantener la continuidad con los canales originales (sin saltos de 360°)
            out[iy] = y + 360.0 * round((row[iy] - y) / 360.0)
            out[ix] = x
            out[iz] = z + 360.0 * round((row[iz] - z) / 360.0)
        return out


def summary_for_meta(rep, applied_at):
    """Resumen corto para guardar en el .json de cada toma."""
    if not rep:
        return None
    return {"applied_at": applied_at, "psi_deg": rep.get("psi_apply"), "psi_all_deg": rep.get("psi"),
            "bone_offsets": rep.get("bone_apply"), "trunk_twist": rep.get("trunk_twist"),
            "error_before_deg": rep.get("error_before_deg"),
            "error_after_deg": rep.get("error_after_deg"), "lag_s": rep.get("lag_s"),
            "parts": rep.get("parts"), "merged_with": rep.get("merged_with"),
            "method": "MediaPipe Pose (cámara frontal) como patrón; corrección de rumbo por grupo de sensores"}
