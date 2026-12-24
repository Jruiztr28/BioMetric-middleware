"""
MediaPipe Pose -> BVH con el mismo esqueleto de Axis Neuron (versión del middleware solo con cámara)
=====================================================================================================

La versión «MediaPipe» del middleware no usa el traje: la cámara del computador y MediaPipe Pose
(en el navegador) dan 33 puntos del cuerpo en 3D, y este módulo los convierte, cuadro a cuadro, en
los MISMOS canales BVH que manda Axis Neuron (59 huesos, 354 canales, orden YXZ). Así el grabador
(app.py), los ángulos anatómicos (kinematics.py), la normalización a 101 puntos, la calificación, la
votación y las tomas guardadas funcionan sin cambios.

Pasos por cuadro:
  1. Coordenadas: MediaPipe worldLandmarks (metros, origen entre las caderas, x a la derecha de la
     imagen, y hacia abajo, z alejándose de la cámara) -> mundo BVH (cm, Y arriba, Z hacia la cámara,
     +X = izquierda de la persona, igual que Axis Neuron). La profundidad se multiplica por una escala
     k (MediaPipe la mide peor que x e y); k se estima sola porque los segmentos no cambian de largo.
     La cámara también se nivela (de pie y recto, tobillos -> hombros es la vertical).
  2. Suavizado centrado (parábola local ±0,25 s): quita el temblor sin retrasar el movimiento; cada
     cuadro sale 0,25 s después, con su propio tiempo.
  3. Largo de los huesos: la profundidad de rodillas, tobillos, codos, muñecas y hombros se combina con
     la que exige el largo de cada hueso (dz² = L² - dx² - dy²), pesando cada una por su incertidumbre.
  4. Cinemática inversa: la orientación de cada hueso sale de dos direcciones medidas (eje del segmento
     y una segunda referencia: p. ej. para el muslo, la dirección de la canilla o del pie).
  5. Ángulos locales YXZ (como Axis Neuron) y posición de la cadera por cinemática directa desde el pie
     apoyado (como hace Axis Neuron), con el esqueleto escalado a la estatura del participante.
  Fuera de las tomas (update_depth) se reestiman la escala de profundidad, la nivelación y los largos.

Solo librería estándar. Ver prueba_mediapipe.py.
"""
import math
from collections import deque

from kinematics import decompose_yxz

# --------------------------------------------------------------------------- #
# Esqueleto: el mismo por defecto de main.py (Axis Neuron, Perception Neuron 2.0)
# --------------------------------------------------------------------------- #
BASE_HEIGHT_CM = 162.0     # estatura del esqueleto por defecto (de la planta a la coronilla)


def _hand(side, k):
    s = -1 if side == "Right" else 1
    thumb3 = (f"{side}HandThumb3", (3 * s * k, 0, 0), [])
    thumb2 = (f"{side}HandThumb2", (3.5 * s * k, 0, 0), [thumb3])
    kids = [(f"{side}HandThumb1", (3 * s * k, 0, 3 * k), [thumb2])]
    for nm, z in (("Index", 3), ("Middle", 1), ("Ring", -1), ("Pinky", -3)):
        f3 = (f"{side}Hand{nm}3", (2 * s * k, 0, 0), [])
        f2 = (f"{side}Hand{nm}2", (2.5 * s * k, 0, 0), [f3])
        f1 = (f"{side}Hand{nm}1", (4 * s * k, 0, 0), [f2])
        kids.append((f"{side}InHand{nm}", (5 * s * k, 0, z * k), [f1]))
    return kids


def _arm(side, k):
    s = -1 if side == "Right" else 1
    hand = (f"{side}Hand", (25 * s * k, 0, 0), _hand(side, k))
    fore = (f"{side}ForeArm", (28 * s * k, 0, 0), [hand])
    arm = (f"{side}Arm", (14 * s * k, 0, 0), [fore])
    return (f"{side}Shoulder", (4 * s * k, 8 * k, 0), [arm])


def _leg(side, k):
    s = -1 if side == "Right" else 1
    foot = (f"{side}Foot", (0, -42 * k, 0), [])
    leg = (f"{side}Leg", (0, -42 * k, 0), [foot])
    return (f"{side}UpLeg", (9 * s * k, -4 * k, 0), [leg])


def _tree(k):
    head = ("Head", (0, 10 * k, 0), [])
    neck = ("Neck", (0, 10 * k, 0), [head])
    spine3 = ("Spine3", (0, 9 * k, 0), [neck, _arm("Right", k), _arm("Left", k)])
    spine2 = ("Spine2", (0, 9 * k, 0), [spine3])
    spine1 = ("Spine1", (0, 9 * k, 0), [spine2])
    spine = ("Spine", (0, 9 * k, 0), [spine1])
    return ("Hips", (0, 100 * k, 0), [_leg("Right", k), _leg("Left", k), spine])


def _end_offsets(k):
    return {"RightFoot": (0, -4 * k, 12 * k), "LeftFoot": (0, -4 * k, 12 * k), "Head": (0, 14 * k, 0)}


def _emit(node, depth, ends, root=False):
    name, off, kids = node
    ind = "\t" * depth
    lines = [f"{ind}{'ROOT' if root else 'JOINT'} {name}", f"{ind}{{",
             f"{ind}\tOFFSET {off[0]:.4f} {off[1]:.4f} {off[2]:.4f}",
             f"{ind}\tCHANNELS 6 Xposition Yposition Zposition Yrotation Xrotation Zrotation"]
    for c in kids:
        lines += _emit(c, depth + 1, ends)
    if not kids:
        e = ends.get(name, tuple(0.7 * v for v in off))
        lines += [f"{ind}\tEnd Site", f"{ind}\t{{", f"{ind}\t\tOFFSET {e[0]:.4f} {e[1]:.4f} {e[2]:.4f}", f"{ind}\t}}"]
    lines.append(f"{ind}}}")
    return lines


def default_hierarchy(displacement=True, scale=1.0):
    """Texto HIERARCHY del esqueleto por defecto (como build_default_hierarchy de main.py)."""
    return "HIERARCHY\n" + "\n".join(_emit(_tree(scale), 0, _end_offsets(scale), root=True)) + "\n"


def parse_hierarchy(text):
    """Texto HIERARCHY -> lista plana de articulaciones (igual que main.py)."""
    toks = text.replace("{", " { ").replace("}", " } ").split()
    joints, stack, pending, i = [], [], None, 0
    while i < len(toks):
        t = toks[i]
        if t in ("ROOT", "JOINT"):
            joints.append(dict(name=toks[i + 1], parent=stack[-1] if stack else -1,
                               offset=[0.0, 0.0, 0.0], channels=[], end=False))
            pending = len(joints) - 1
            i += 2
        elif t == "End":
            joints.append(dict(name=joints[stack[-1]]["name"] + "_end", parent=stack[-1],
                               offset=[0.0, 0.0, 0.0], channels=[], end=True))
            pending = len(joints) - 1
            i += 2
        elif t == "{":
            stack.append(pending)
            i += 1
        elif t == "}":
            stack.pop()
            i += 1
        elif t == "OFFSET":
            joints[stack[-1]]["offset"] = [float(x) for x in toks[i + 1:i + 4]]
            i += 4
        elif t == "CHANNELS":
            n = int(toks[i + 1])
            joints[stack[-1]]["channels"] = toks[i + 2:i + 2 + n]
            i += 2 + n
        else:
            i += 1
    return joints


# --------------------------------------------------------------------------- #
# Álgebra mínima
# --------------------------------------------------------------------------- #
def _sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _add(a, b):
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def _mul(a, s):
    return (a[0] * s, a[1] * s, a[2] * s)


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _norm(a):
    return math.sqrt(_dot(a, a))


def _unit(a):
    n = _norm(a)
    return (a[0] / n, a[1] / n, a[2] / n) if n > 1e-9 else None


def _mid(a, b):
    return ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2, (a[2] + b[2]) / 2)


def _perp(v, axis):
    """Componente de v perpendicular al eje unitario axis."""
    return _sub(v, _mul(axis, _dot(v, axis)))


def _mm(A, B):
    return tuple(tuple(sum(A[i][k] * B[k][j] for k in range(3)) for j in range(3)) for i in range(3))


def _mv(A, v):
    return (A[0][0] * v[0] + A[0][1] * v[1] + A[0][2] * v[2],
            A[1][0] * v[0] + A[1][1] * v[1] + A[1][2] * v[2],
            A[2][0] * v[0] + A[2][1] * v[1] + A[2][2] * v[2])


def _tr(A):
    return tuple(tuple(A[j][i] for j in range(3)) for i in range(3))


I3 = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))


def _frame(p, s):
    """Base ortonormal (columnas e1, e2, e3) con e1 a lo largo de p y e2 en el plano de p y s."""
    e1 = _unit(p)
    if e1 is None:
        return None
    e2 = _unit(_perp(s, e1))
    if e2 is None:
        return None
    e3 = _cross(e1, e2)
    return ((e1[0], e2[0], e3[0]), (e1[1], e2[1], e3[1]), (e1[2], e2[2], e3[2]))


def _rot_from(p_rest, s_rest, P, S):
    """Rotación global que lleva el eje de reposo p_rest a P (y s_rest al plano de P y S)."""
    Ft, Fr = _frame(P, S), _frame(p_rest, s_rest)
    return _mm(Ft, _tr(Fr)) if Ft and Fr else None


def _quat(M):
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
    n = math.sqrt(sum(x * x for x in q))
    return tuple(x / n for x in q)


def _mat(q):
    w, x, y, z = q
    return ((1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)),
            (2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)),
            (2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)))


def _slerp(A, B, t):
    """Interpolación de rotaciones (para repartir el giro de la columna entre sus 4 huesos)."""
    qa, qb = _quat(A), _quat(B)
    d = sum(a * b for a, b in zip(qa, qb))
    if d < 0:
        qb, d = tuple(-x for x in qb), -d
    if d > 0.9995:
        q = tuple(a + t * (b - a) for a, b in zip(qa, qb))
    else:
        th = math.acos(d)
        sa, sb = math.sin((1 - t) * th) / math.sin(th), math.sin(t * th) / math.sin(th)
        q = tuple(sa * a + sb * b for a, b in zip(qa, qb))
    n = math.sqrt(sum(x * x for x in q))
    return _mat(tuple(x / n for x in q))


def _solve3_first(S, b):
    """Primer coeficiente (valor en el centro) de S·c = b para las 3 coordenadas; None si es singular."""
    m = [[S[i][0], S[i][1], S[i][2]] for i in range(3)]
    det = (m[0][0] * (m[1][1] * m[2][2] - m[1][2] * m[2][1]) - m[0][1] * (m[1][0] * m[2][2] - m[1][2] * m[2][0])
           + m[0][2] * (m[1][0] * m[2][1] - m[1][1] * m[2][0]))
    if abs(det) < 1e-12:
        return None
    out = []
    for d in range(3):
        r = [b[0][d], b[1][d], b[2][d]]
        num = (r[0] * (m[1][1] * m[2][2] - m[1][2] * m[2][1]) - m[0][1] * (r[1] * m[2][2] - m[1][2] * r[2])
               + m[0][2] * (r[1] * m[2][1] - m[1][1] * r[2]))
        out.append(num / det)
    return tuple(out)


def _fuse_depth(m, var_m, c2, var_c2):
    """Profundidad dz que mejor cumple a la vez la de MediaPipe (dz ≈ m) y la del largo del hueso
    (dz² ≈ c2). Se minimiza (dz-m)²/var_m + (dz²-c2)²/var_c2: con el hueso casi en el plano de la imagen
    (c2 ≈ 0) la longitud dice «dz cerca de 0» sin inventar un signo; con el hueso hacia la cámara, fija
    |dz| y MediaPipe decide hacia dónde."""
    def f(z):
        return (z - m) ** 2 / var_m + (z * z - c2) ** 2 / var_c2
    best = m
    for z in {m, math.sqrt(max(c2, 0.0)), -math.sqrt(max(c2, 0.0)), 0.0}:
        for _ in range(30):                                   # Newton sobre f'(z) = 0
            d1 = 2 * (z - m) / var_m + 4 * z * (z * z - c2) / var_c2
            d2 = 2 / var_m + (12 * z * z - 4 * c2) / var_c2
            if d2 <= 1e-12:
                break
            step = d1 / d2
            z -= step
            if abs(step) < 1e-4:
                break
        if f(z) < f(best):
            best = z
    return best


# --------------------------------------------------------------------------- #
# Puntos de MediaPipe
# --------------------------------------------------------------------------- #
MP = {"nose": 0, "l_ear": 7, "r_ear": 8, "l_sh": 11, "r_sh": 12, "l_el": 13, "r_el": 14, "l_wr": 15, "r_wr": 16,
      "l_pinky": 17, "r_pinky": 18, "l_index": 19, "r_index": 20, "l_hip": 23, "r_hip": 24, "l_knee": 25,
      "r_knee": 26, "l_ankle": 27, "r_ankle": 28, "l_heel": 29, "r_heel": 30, "l_foot": 31, "r_foot": 32}
LENGTH_SEGS = [("l_hip", "l_knee"), ("l_knee", "l_ankle"), ("r_hip", "r_knee"), ("r_knee", "r_ankle"),
               ("l_sh", "l_el"), ("l_el", "l_wr"), ("r_sh", "r_el"), ("r_el", "r_wr")]
MIN_VIS = 0.5
DEPTH_MIN, DEPTH_MAX = 1.0, 2.2
# La cámara no ve la inclinación de la pelvis (las caderas solo dan la línea lateral). Se modela: la
# pelvis toma esta fracción de la inclinación del tronco (hombros respecto a caderas) y la columna el
# resto, repartido entre sus 4 huesos. En sentadillas la pelvis se inclina ~1/3 de lo que se inclina el
# tronco; con el traje esto lo mide la IMU del sacro.
PELVIS_TILT_FRACTION = 0.3
STAND_STRAIGHT_DEG = 10.0
SMOOTH_HALF_S = 0.25        # media ventana del suavizado centrado (retardo de la vista en vivo)
LOW_VIS_WEIGHT = 0.15       # peso de un punto poco visible dentro del suavizado
# Talones y puntas casi no se mueven en la sentadilla (pies apoyados) y definen el giro de la pierna y del
# muslo alrededor del hueso, que es lo que peor ve la cámara: se suavizan con más cuadros hacia atrás.
SLOW_POINTS = {"l_heel", "r_heel", "l_foot", "r_foot"}
SLOW_BACK_S = 0.75
# Restricción de longitud de los huesos de piernas y brazos. La profundidad de MediaPipe es lo menos
# preciso; el plano de la imagen (x, y) es mucho mejor. Como la longitud de cada hueso es constante, la
# profundidad del extremo se deduce de |dz| = sqrt(L^2 - dx^2 - dy^2) y se combina con la de MediaPipe
# pesando cada una por su incertidumbre (el signo lo da MediaPipe).
#   (padre, hijo, puntos que se mueven con el hijo)
LENGTH_CHAINS = [(f"{s}_{a}", f"{s}_{b}", [f"{s}_{c}" for c in rest]) for s in "rl" for a, b, rest in (
    ("hip", "knee", ("ankle", "heel", "foot")), ("knee", "ankle", ("heel", "foot")),
    ("sh", "el", ("wr", "index", "pinky")), ("el", "wr", ("index", "pinky")))]
TRUNK_CHAIN = [("mid_hip", "mid_sh", [f"{s}_{c}" for s in "rl" for c in ("sh", "el", "wr", "index", "pinky", "ear")]
                + ["nose"])]
SIGMA_XY_CM = 1.5           # incertidumbre del plano de la imagen (ya suavizado)
SIGMA_Z_CM = 4.0            # incertidumbre de la profundidad de MediaPipe (ya suavizada)
SIGMA_LEN_CM = 1.5          # incertidumbre de la longitud estimada de cada hueso   # piernas y tronco alineados (de pie) para nivelar la cámara


def smooth_frames(frames, half=7):
    """Promedio móvil (±half cuadros) de cada punto. El ruido de la profundidad de MediaPipe infla los
    largos y empuja la escala estimada hacia 1; promediando, ese sesgo casi desaparece."""
    out = []
    n = len(frames)
    for i in range(n):
        lo, hi = max(0, i - half), min(n, i + half + 1)
        f = {}
        for name in frames[i]:
            pts = [frames[j][name] for j in range(lo, hi) if name in frames[j]]
            f[name] = tuple(sum(p[c] for p in pts) / len(pts) for c in range(3))
        out.append(f)
    return out


def depth_scale(frames, k_grid=None):
    """Escala de la profundidad que hace más constantes los largos de muslos, canillas, brazos y
    antebrazos (los huesos no se estiran). frames: lista de dict nombre -> (x, y, z) en metros.
    Devuelve (k, costo(k), costo(k actual=1)) o None si no hay movimiento en profundidad suficiente."""
    k_grid = k_grid or [DEPTH_MIN + 0.05 * i for i in range(int((DEPTH_MAX - DEPTH_MIN) / 0.05) + 1)]
    segs = []
    for a, b in LENGTH_SEGS:
        d = [(_sub(f[b], f[a])) for f in frames if a in f and b in f]
        if len(d) >= 30:
            segs.append(d)
    if len(segs) < 3:
        return None
    # ¿Hay variación de profundidad? (si todo está de frente, la escala no se puede estimar)
    zr = [sum(abs(v[2]) for v in d) / len(d) / max(1e-6, sum(_norm(v) for v in d) / len(d)) for d in segs]
    if max(zr) < 0.15:
        return None

    def cost(k):
        c = 0.0
        for d in segs:
            ls = [math.log(max(1e-6, math.sqrt(v[0] ** 2 + v[1] ** 2 + (k * v[2]) ** 2))) for v in d]
            m = sum(ls) / len(ls)
            c += sum((x - m) ** 2 for x in ls) / len(ls)
        return c
    cs = [(cost(k), k) for k in k_grid]
    best = min(cs)
    return best[1], best[0], max(cs)[0]


class PoseToBVH:
    """Convierte cuadros de MediaPipe Pose en canales BVH del esqueleto de Axis Neuron."""

    def __init__(self, height_cm=None):
        self.k_depth = 1.0          # escala de la profundidad de MediaPipe (se estima sola)
        self.level = I3             # rotación que endereza la cámara (MediaPipe va alineado con la cámara)
        self.level_deg = 0.0
        self.frozen = False         # durante una toma no se cambia la escala
        self.seg_len = {}           # longitud de huesos (cm, escala MediaPipe) estimada de pie
        self.win = deque()
        self.pending = deque()
        self.prev = None            # canales del cuadro anterior (para la continuidad de los ángulos)
        self.frame = 0
        self.buf = deque(maxlen=600)   # cuadros recientes (crudos) para estimar la profundidad
        self.version = 0
        self.set_height(height_cm)

    # ---- esqueleto ------------------------------------------------------ #
    def set_height(self, height_cm):
        try:
            h = float(height_cm)
        except (TypeError, ValueError):
            h = BASE_HEIGHT_CM
        h = h if 120 <= h <= 220 else BASE_HEIGHT_CM
        self.height_cm = h
        self.scale = h / BASE_HEIGHT_CM
        self.hierarchy = default_hierarchy(True, self.scale)
        self.joints = parse_hierarchy(self.hierarchy)
        self.bones = [j for j in self.joints if not j["end"]]
        self.index = {j["name"]: i for i, j in enumerate(self.joints)}
        self.n_channels = 6 * len(self.bones)
        self.prev = None
        self.version += 1

    def skeleton_json(self):
        return {"joints": self.joints, "total": self.n_channels}

    # ---- profundidad y nivelación (fuera de las tomas) ------------------- #
    def update_depth(self):
        """Reestima la escala de profundidad y la nivelación de la cámara con los cuadros recientes.
        Durante una toma (frozen) no cambian, para que toda la toma use la misma geometría."""
        if self.frozen or len(self.buf) < 120:
            return None
        frames = smooth_frames(list(self.buf))
        r = depth_scale(frames)
        if r is not None:
            k, cmin, cmax = r
            if cmax > 0 and (cmax - cmin) / cmax > 0.15:          # mínimo claro
                self.k_depth = min(DEPTH_MAX, max(DEPTH_MIN, 0.7 * self.k_depth + 0.3 * k))
        self.update_level(frames)
        self.update_lengths(frames)
        return self.k_depth

    def update_lengths(self, frames):
        """Longitud de cada hueso: mediana de la distancia 3D con los puntos bien vistos."""
        mids = [dict(f, mid_hip=_mid(f["l_hip"], f["r_hip"]), mid_sh=_mid(f["l_sh"], f["r_sh"]))
                for f in frames if all(k in f for k in ("l_hip", "r_hip", "l_sh", "r_sh"))]
        for a, b, _ in TRUNK_CHAIN + LENGTH_CHAINS:
            src = mids if a.startswith("mid") else frames
            d = sorted(_norm(_sub(self._bvh(f[b]), self._bvh(f[a]))) for f in src if a in f and b in f)
            if len(d) >= 60:
                L = d[len(d) // 2]
                old = self.seg_len.get((a, b))
                self.seg_len[(a, b)] = L if old is None else 0.7 * old + 0.3 * L

    def _apply_lengths(self, P):
        # Tronco: centro de caderas -> centro de hombros (mueve todo el tren superior)
        if all(k in P for k in ("l_hip", "r_hip", "l_sh", "r_sh")):
            P["mid_hip"], P["mid_sh"] = _mid(P["l_hip"], P["r_hip"]), _mid(P["l_sh"], P["r_sh"])
        for a, b, kids in TRUNK_CHAIN + LENGTH_CHAINS:
            L = self.seg_len.get((a, b))
            if L is None or a not in P or b not in P:
                continue
            pa, pb = P[a], P[b]
            dx, dy, dzm = pb[0] - pa[0], pb[1] - pa[1], pb[2] - pa[2]
            r2 = dx * dx + dy * dy
            c2 = L * L - r2                                      # dz^2 según la longitud
            var_c2 = (2 * math.sqrt(r2) * SIGMA_XY_CM * math.sqrt(2)) ** 2 + (2 * L * SIGMA_LEN_CM) ** 2
            shift = _fuse_depth(dzm, 2 * SIGMA_Z_CM ** 2, c2, var_c2) - dzm
            for n in [b] + kids:
                if n in P:
                    P[n] = (P[n][0], P[n][1], P[n][2] + shift)
        P.pop("mid_hip", None)
        P.pop("mid_sh", None)
        return P

    def _bvh(self, p):
        return (p[0] * 100.0, -p[1] * 100.0, -p[2] * self.k_depth * 100.0)

    def update_level(self, frames):
        """La vertical es la dirección tobillos→hombros cuando la persona está de pie y recta. Con eso se
        corrige la inclinación de la cámara (si no, el tronco y las tibias salen inclinados de pie)."""
        acc, n = (0.0, 0.0, 0.0), 0
        for f in frames:
            if not all(k in f for k in ("l_ankle", "r_ankle", "l_hip", "r_hip", "l_sh", "r_sh", "l_knee", "r_knee")):
                continue
            q = {k: self._bvh(f[k]) for k in ("l_ankle", "r_ankle", "l_hip", "r_hip", "l_sh", "r_sh", "l_knee", "r_knee")}
            a, h, sh = _mid(q["l_ankle"], q["r_ankle"]), _mid(q["l_hip"], q["r_hip"]), _mid(q["l_sh"], q["r_sh"])
            legs, trunk = _unit(_sub(h, a)), _unit(_sub(sh, h))
            kn = [_unit(_sub(q[x + "_hip"], q[x + "_knee"])) for x in "lr"]
            sk = [_unit(_sub(q[x + "_knee"], q[x + "_ankle"])) for x in "lr"]
            if not (legs and trunk and all(kn) and all(sk)):
                continue
            straight = [math.degrees(math.acos(max(-1.0, min(1.0, _dot(u, w))))) for u, w in
                        ((legs, trunk), (kn[0], sk[0]), (kn[1], sk[1]))]
            if max(straight) < STAND_STRAIGHT_DEG:
                up = _unit(_sub(sh, a))
                acc, n = _add(acc, up), n + 1
        if n < 30:
            return None
        up = _unit(acc)
        c = max(-1.0, min(1.0, up[1]))
        ax = _unit((-up[2], 0.0, up[0]))           # up × (0,1,0): gira 'up' hacia la vertical
        th = math.acos(c)
        if ax is None or th < math.radians(0.3):
            R = I3
        else:
            h, (x, y, z) = math.sin(th / 2), ax
            R = _mat((math.cos(th / 2), x * h, y * h, z * h))
        self.level = R if self.level is I3 else _slerp(self.level, R, 0.3)
        self.level_deg = round(math.degrees(math.acos(max(-1.0, min(1.0, self.level[1][1])))), 1)
        return self.level_deg

    # ---- un cuadro ------------------------------------------------------- #
    def points(self, w, v, t):
        """Agrega un cuadro de MediaPipe a la ventana de suavizado. Devuelve los cuadros que ya se pueden
        entregar: [(t, puntos en cm en el mundo BVH)].

        Suavizado centrado (sin desfase): cada cuadro se entrega SMOOTH_HALF_S segundos después, ajustando
        una parábola local (tricube) con los cuadros de antes y de después. Un filtro causal (p. ej. One Euro,
        pasa-bajos) retrasa el movimiento y en sentadillas eso son varios grados de error; aquí la toma
        queda alineada en el tiempo y solo la vista en vivo va ~0.25 s atrasada."""
        raw, seen, wts = {}, {}, {}
        for name, i in MP.items():
            if i >= len(w):
                continue
            raw[name] = (float(w[i][0]), float(w[i][1]), float(w[i][2]))
            ok = v is None or i >= len(v) or v[i] is None or v[i] >= MIN_VIS
            wts[name] = 1.0 if ok else LOW_VIS_WEIGHT
            if ok:
                seen[name] = raw[name]
        # Para estimar la profundidad solo sirven los puntos bien vistos. Para el esqueleto se usan todos
        # (con menos peso los tapados): MediaPipe los sigue estimando de forma continua.
        if len(seen) >= 20:
            self.buf.append(seen)
        t = float(t)
        if self.win and t <= self.win[-1][0]:            # reloj que retrocede: reinicia la ventana
            self.win.clear()
            self.pending.clear()
        P = {n: _mv(self.level, self._bvh(p)) for n, p in raw.items()}
        self.win.append((t, P, wts))
        self.pending.append(t)
        while self.win and self.win[0][0] < t - SMOOTH_HALF_S - SLOW_BACK_S - 0.1:
            self.win.popleft()
        out = []
        while self.pending and t - self.pending[0] >= SMOOTH_HALF_S:
            tc = self.pending.popleft()
            out.append((tc, self._smooth_at(tc)))
        return out

    def flush(self):
        """Entrega los cuadros que quedaron esperando (al final de una toma)."""
        out = []
        while self.pending:
            tc = self.pending.popleft()
            out.append((tc, self._smooth_at(tc)))
        return out

    def _smooth_at(self, tc):
        rows = [(tt - tc, P, W) for tt, P, W in self.win if -SLOW_BACK_S <= tt - tc <= SMOOTH_HALF_S]
        names = rows[0][1].keys() if rows else ()
        P = {}
        for name in names:
            back = SLOW_BACK_S if name in SLOW_POINTS else SMOOTH_HALF_S
            S = [[0.0] * 3 for _ in range(3)]
            b = [[0.0] * 3 for _ in range(3)]
            for dt, Q, W in rows:
                if name not in Q or dt < -back:
                    continue
                u = abs(dt) / ((back if dt < 0 else SMOOTH_HALF_S) * 1.0001)
                wk = (1 - u ** 3) ** 3 * W.get(name, 1.0)
                ph = (1.0, dt, dt * dt)
                for a in range(3):
                    for c in range(3):
                        S[a][c] += wk * ph[a] * ph[c]
                    for d in range(3):
                        b[a][d] += wk * ph[a] * Q[name][d]
            P[name] = _solve3_first(S, b) or next(Q[name] for dt, Q, W in rows if dt == 0.0 and name in Q)
        return P

    def globals_from(self, P):
        """Orientación global de cada hueso (dict nombre -> matriz 3x3) a partir de los puntos."""
        need = ("l_hip", "r_hip", "l_sh", "r_sh")
        if any(n not in P for n in need):
            return None
        G = {}
        mid_hip, mid_sh = _mid(P["l_hip"], P["r_hip"]), _mid(P["l_sh"], P["r_sh"])
        up = _sub(mid_sh, mid_hip)
        lat = _sub(P["l_hip"], P["r_hip"])
        torso = _rot_from((0, 1, 0), (1, 0, 0), up, _sub(P["l_sh"], P["r_sh"]))
        # Pelvis: línea de las caderas (medida) + una fracción de la inclinación del tronco (modelada)
        upu = _unit(up) or (0.0, 1.0, 0.0)
        pel_up = _add(_mul((0.0, 1.0, 0.0), 1.0 - PELVIS_TILT_FRACTION), _mul(upu, PELVIS_TILT_FRACTION))
        hips = _rot_from((1, 0, 0), (0, 1, 0), lat, pel_up)
        if hips is None or torso is None:
            return None
        G["Hips"] = hips
        for i, b in enumerate(("Spine", "Spine1", "Spine2", "Spine3")):
            G[b] = _slerp(hips, torso, (i + 1) / 4)
        fwd = _unit(_cross(_sub(P["l_sh"], P["r_sh"]), up)) or (0.0, 0.0, 1.0)
        head = None
        if "l_ear" in P and "r_ear" in P and "nose" in P:
            head = _rot_from((1, 0, 0), (0, 0, 1), _sub(P["l_ear"], P["r_ear"]),
                             _sub(P["nose"], _mid(P["l_ear"], P["r_ear"])))
        G["Head"] = head or G["Spine3"]
        G["Neck"] = _slerp(G["Spine3"], G["Head"], 0.5)
        for side, lo, s in (("Right", "r", -1.0), ("Left", "l", 1.0)):
            sh, el, wr = P.get(lo + "_sh"), P.get(lo + "_el"), P.get(lo + "_wr")
            G[side + "Shoulder"] = _rot_from((s, 0, 0), (0, 1, 0), _sub(sh, mid_sh), up) or G["Spine3"]
            ua = fa = None
            if el is not None and wr is not None:
                a = _sub(el, sh)
                au = _unit(a)
                f = _sub(wr, el)
                if au:
                    # Giro del brazo: hacia donde se dobla el codo (el antebrazo); con el codo estirado, el frente
                    sec = _add(_perp(f, au), _mul(_perp(fwd, au), 0.15 * _norm(f)))
                    ua = _rot_from((s, 0, 0), (0, 0, 1), a, sec)
                ix, pk = P.get(lo + "_index"), P.get(lo + "_pinky")
                palm = _sub(ix, pk) if ix and pk else fwd
                fa = _rot_from((s, 0, 0), (0, 0, 1), f, _add(palm, _mul(fwd, 0.05)))
                if ix and pk:
                    G[side + "Hand"] = _rot_from((s, 0, 0), (0, 0, 1), _sub(_mid(ix, pk), wr), palm)
            G[side + "Arm"] = ua or G[side + "Shoulder"]
            G[side + "ForeArm"] = fa or G[side + "Arm"]
            G.setdefault(side + "Hand", G[side + "ForeArm"])
            G[side + "Hand"] = G[side + "Hand"] or G[side + "ForeArm"]
            hp, kn, an = P.get(lo + "_hip"), P.get(lo + "_knee"), P.get(lo + "_ankle")
            he, ft = P.get(lo + "_heel"), P.get(lo + "_foot")
            toe = _sub(ft, he) if he and ft else fwd
            th = sh_ = None
            if kn is not None and an is not None:
                t_ = _sub(kn, hp)
                tu = _unit(t_)
                g = _sub(an, kn)
                if tu:
                    # Muslo: la rodilla se dobla hacia atrás (el frente es contrario a la canilla); estirada, el pie
                    sec = _add(_mul(_perp(g, tu), -1.0), _mul(_perp(toe, tu), 0.3 * _norm(g) / max(1e-6, _norm(toe))))
                    th = _rot_from((0, -1, 0), (0, 0, 1), t_, sec)
                sh_ = _rot_from((0, -1, 0), (0, 0, 1), g, toe)
            G[side + "UpLeg"] = th or hips
            G[side + "Leg"] = sh_ or G[side + "UpLeg"]
            foot = None
            if he is not None and ft is not None and kn is not None and an is not None:
                # Pie: la planta (talón -> punta) es horizontal y hacia adelante en la pose de referencia;
                # es más larga que tobillo -> punta y por eso menos sensible al ruido de MediaPipe.
                foot = _rot_from((0, 0, 1), (0, 1, 0), _sub(ft, he), _sub(kn, an))
            G[side + "Foot"] = foot or G[side + "Leg"]
        return G

    def feed(self, t, w, v=None):
        """Un cuadro de MediaPipe -> lista de mensajes {t, frame, channels} como los del middleware de
        Axis Neuron (normalmente uno por cuadro, con SMOOTH_HALF_S de retardo)."""
        out = []
        for tc, P in self.points(w, v, t):
            m = self._message(tc, P)
            if m:
                out.append(m)
        return out

    def finish(self):
        return [m for m in (self._message(tc, P) for tc, P in self.flush()) if m]

    def convert(self, t, w, v=None):
        """Compatibilidad: el último mensaje disponible (o None)."""
        r = self.feed(t, w, v)
        return r[-1] if r else None

    def _message(self, t, P):
        G = self.globals_from(self._apply_lengths(dict(P)))
        if G is None:
            return None
        # Ángulos locales (YXZ) con continuidad respecto al cuadro anterior
        ch = [0.0] * self.n_channels
        Gall, pos = {}, {}
        for bi, j in enumerate(self.bones):
            name = j["name"]
            par = self.joints[j["parent"]]["name"] if j["parent"] >= 0 else None
            Gb = G.get(name)
            if Gb is None:                       # dedos: siguen a la mano
                Gb = Gall[par]
            Gall[name] = Gb
            L = Gb if par is None else _mm(_tr(Gall[par]), Gb)
            base = 6 * bi
            hint = self.prev[base + 5] if self.prev else None
            y, x, z = decompose_yxz(L, z_hint=hint)
            if self.prev:
                y += 360.0 * round((self.prev[base + 3] - y) / 360.0)
                z += 360.0 * round((self.prev[base + 5] - z) / 360.0)
            ch[base:base + 6] = [j["offset"][0], j["offset"][1], j["offset"][2], y, x, z]
            pos[name] = (0.0, 0.0, 0.0) if par is None else _add(pos[par], _mv(Gall[par], tuple(j["offset"])))
        # Cadera: el pie más bajo queda en el piso (como Axis Neuron) y los tobillos sobre el origen
        ends = _end_offsets(self.scale)
        lows, ank = [], []
        for side in ("Right", "Left"):
            fo = pos[side + "Foot"]
            toe = _add(fo, _mv(Gall[side + "Foot"], ends[side + "Foot"]))
            lows += [toe[1], fo[1] - 4.0 * self.scale]
            ank.append(fo)
        mid_a = _mid(ank[0], ank[1])
        ch[0], ch[1], ch[2] = -mid_a[0], -min(lows), -mid_a[2]
        self.prev = ch
        self.frame += 1
        return {"t": t, "frame": self.frame, "channels": [round(c, 4) for c in ch]}
