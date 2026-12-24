#!/usr/bin/env python3
"""
BioMetric — grabador de sentadillas para el Perception Neuron.

Regla: UNA TOMA = UNA SENTADILLA. Al detener, el programa estima cuántas sentadillas
hubo (por la bajada de la cadera) y avisa si detecta 0 o más de 1.

Calificación: los fisioterapeutas (o grupos) dan cada uno un puntaje 0-3. La ETIQUETA
de la sentadilla es UN SOLO número: el promedio redondeado al entero más cercano
(0.5 -> 1, 1.5 -> 2, 2.5 -> 3). Así la etiqueta significa lo mismo aunque otro día
vengan más o menos fisioterapeutas.

Qué se guarda por cada sentadilla (S01_CORRECTA_01...):

  Para la IA (todas las sentadillas quedan del mismo tamaño):
    _norm101.csv   101 filas (0..100 % del movimiento) x canales. Columna t_s = tiempo real.
    _vel101.csv    101 filas x canales: velocidad de cada canal (°/s, cm/s) en cada %.
    .json          etiqueta final, duración, calidad de datos, inicio/fin de la sentadilla.
    dataset_index.csv (en la raíz): una fila por sentadilla guardada, con su etiqueta.

  En fotogramas (lo que llegó del traje, para revisar y reproducir):
    _bvh.csv       1 fila por frame (60 por segundo).
    .bvh           el mismo movimiento en BVH: se reproduce en la pestaña "Tomas guardadas"
                   o en Blender.
    _calc.csv / _calc_norm101.csv   Calculation Data, si está activo.
    _events.csv    marca de sincronización, si se usó.

Uso (con main.py ya corriendo):
    python biometric/app.py          -> abrir http://127.0.0.1:8090

Versión SOLO CÁMARA (sin traje, carpeta BioMetric\\MediaPipe):
    python app.py --fuente camara    -> el navegador corre MediaPipe Pose y manda los puntos a /api/pose;
                                        pose_bvh.py los convierte al MISMO esqueleto BVH de Axis Neuron
                                        (354 canales), así que todo lo demás (ángulos, normalización,
                                        calificación, votación, tomas guardadas) funciona igual.
"""
import argparse
from array import array
import csv
import hashlib
import json
import math
import os
import re
import statistics
import threading
import time
import urllib.request
from collections import deque
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote

try:
    import zmq          # solo para la fuente "axis" (traje); la versión de cámara no lo necesita
except ImportError:     # pragma: no cover
    zmq = None

import camcalib     # biometric/camcalib.py: calibración con cámara (MediaPipe) del rumbo de cada sensor
import kinematics   # biometric/kinematics.py: ángulos anatómicos + control de calidad de la calibración
import pose_bvh     # biometric/pose_bvh.py: MediaPipe -> BVH del esqueleto de Axis Neuron (versión solo cámara)

SCHEMA = "biometric/trial/v3"
# Versión del middleware (se muestra al pie de la Ayuda y se guarda en cada toma). Historial en README.
VERSION = "v12 · 4 dic 2026"
CAM_MIN_FPS = 20.0       # versión solo cámara: por debajo, la sentadilla queda con pocos cuadros
CAM_STOP_WAIT_S = 1.2    # al detener, espera los cuadros que vienen en camino (suavizado de ~0,25 s)
# Condición de ejecución pedida a la persona: código (va en los nombres de archivo) y descripción
CONDITION_LABELS = {
    "CORRECTA": "Correcta · técnica de referencia",
    "VALGO_RODILLA": "Valgo de rodilla · las rodillas se van hacia adentro",
    "TALONES_ELEVADOS": "Talones elevados · el peso se va a la punta de los pies",
    "FLEXION_LUMBAR": "Flexión lumbar · la espalda baja se redondea en el fondo",
    "TRONCO_INCLINADO": "Tronco inclinado · el pecho se va muy adelante (espalda recta)",
    "LIBRE": "Libre · sin instrucción, como la hace normalmente",
}
CONDITIONS = list(CONDITION_LABELS)
ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,20}$")
MAX_DROP_PCT = 2.0      # por encima de esto se sugiere repetir la toma
RING_S = 300            # segundos de BVH que se guardan siempre en memoria (la rutina de cámara dura ~3 min)
FRAME_WRAP = 512        # el índice de frame de Axis Neuron vuelve a 0 después de 511
MIN_DURATION_S = 2.0
MIN_DEPTH_CM = 10.0     # bajada mínima de la cadera para contar una sentadilla
N_POINTS = 101          # 0 %, 1 %, ..., 100 % del movimiento
LABELS = {0: "Correcta", 1: "Leve", 2: "Moderada", 3: "Severa"}
UNRATED_WARNING = "Se guardó sin calificar (se puede calificar después en «Tomas guardadas»)."
YES_NO = ["No", "Sí"]
# Ficha del participante: se llena UNA vez por persona. Las descripciones se muestran en la
# página y en el tutorial. Todo queda en participantes.csv y en cada fila de dataset_index.csv,
# para filtrar la base de datos según la necesidad de cada proyecto.
PARTICIPANT_FIELDS = [
    {"key": "id", "label": "Código del participante", "type": "id", "required": True,
     "help": "Código anónimo (P001, P002…). No uses nombres: la relación código–nombre se guarda "
             "aparte, junto con el consentimiento firmado."},
    {"key": "consent", "label": "Consentimiento informado firmado", "type": "select", "options": YES_NO,
     "required": True, "help": "Debe ser «Sí» para poder grabar."},
    {"key": "sex", "label": "Sexo", "type": "select", "required": True,
     "options": ["Femenino", "Masculino", "Intersexual", "Prefiere no decir"],
     "help": "Sexo biológico. Influye en la biomecánica de la rodilla (p. ej., mayor valgo dinámico "
             "reportado en mujeres)."},
    {"key": "age_years", "label": "Edad (años)", "type": "number", "min": 14, "max": 90, "required": True,
     "help": "Edad cumplida el día del registro."},
    {"key": "height_cm", "label": "Estatura (cm)", "type": "number", "min": 100, "max": 230, "required": True,
     "help": "Medida descalzo. Es también el dato principal de tamaño corporal en Axis Neuron."},
    {"key": "weight_kg", "label": "Peso (kg)", "type": "number", "min": 25, "max": 250, "required": True,
     "help": "Con ropa ligera. El IMC se calcula solo."},
    {"key": "dominant_leg", "label": "Pierna dominante", "type": "select", "options": ["Derecha", "Izquierda"],
     "required": True, "help": "La que usaría para patear un balón."},
    {"key": "activity_level", "label": "Nivel de actividad física", "type": "select", "required": True,
     "options": ["Sedentario", "Recreativo (1–2 días/sem)", "Activo (3+ días/sem)", "Competitivo", "Élite"],
     "help": "Actividad física habitual de los últimos 6 meses."},
    {"key": "sport", "label": "Deporte o actividad principal", "type": "text",
     "help": "Ej.: fútbol, crossfit, ninguno."},
    {"key": "squat_experience", "label": "Experiencia con sentadilla", "type": "select", "required": True,
     "options": ["Ninguna", "Menos de 1 año", "1–3 años", "Más de 3 años"],
     "help": "Tiempo entrenando sentadilla de forma regular."},
    {"key": "injury_ankle_foot", "label": "Lesión previa: tobillo o pie", "type": "select", "options": YES_NO,
     "required": True, "help": "Esguinces, fracturas, tendinopatías, etc., en cualquier momento."},
    {"key": "injury_knee", "label": "Lesión previa: rodilla", "type": "select", "options": YES_NO,
     "required": True, "help": "Ligamentos (LCA, LCM), meniscos, dolor patelofemoral, tendinopatía rotuliana…"},
    {"key": "injury_hip", "label": "Lesión previa: cadera o muslo", "type": "select", "options": YES_NO,
     "required": True, "help": "Desgarros de isquiotibiales o aductores, choque femoroacetabular…"},
    {"key": "injury_spine", "label": "Lesión previa: columna lumbar", "type": "select", "options": YES_NO,
     "required": True, "help": "Lumbalgia que limitó la actividad, hernia discal, espondilólisis…"},
    {"key": "injury_other", "label": "Otra lesión musculoesquelética", "type": "select", "options": YES_NO,
     "required": True, "help": "Hombro, columna cervical, etc."},
    {"key": "injury_detail", "label": "Detalle de lesiones", "type": "text",
     "help": "Qué lesión, lado y hace cuánto. Ej.: «esguince tobillo derecho, 2024»."},
    {"key": "surgery", "label": "Cirugía en miembro inferior o columna", "type": "select", "options": YES_NO,
     "required": True, "help": "Si responde «Sí», describirla en el detalle de lesiones."},
    {"key": "upper_leg_cm", "label": "Largo del muslo (cm)", "type": "number", "min": 20, "max": 80,
     "help": "Opcional. Trocánter mayor a epicóndilo lateral del fémur. Úsalo también en Axis Neuron."},
    {"key": "lower_leg_cm", "label": "Largo de la pierna (cm)", "type": "number", "min": 20, "max": 80,
     "help": "Opcional. Epicóndilo lateral a maléolo lateral."},
    {"key": "foot_cm", "label": "Largo del pie (cm)", "type": "number", "min": 15, "max": 35,
     "help": "Opcional. Talón a la punta del dedo más largo."},
    {"key": "notes", "label": "Observaciones", "type": "text", "help": "Cualquier dato relevante."},
]
# Datos de cada TOMA (pueden cambiar entre tomas de la misma persona)
SESSION_FIELDS = ["arms", "footwear", "external_load_kg", "stance", "pain_now", "operator"]
FOOTWEAR = ["Descalzo", "Zapatilla deportiva", "Zapato de levantamiento"]
STANCE = ["Ancho de hombros", "Ancho (sumo)", "Estrecho"]
P_INDEX = [f["key"] for f in PARTICIPANT_FIELDS if f["key"] not in ("id", "consent", "notes", "injury_detail")]
INDEX_COLS = (["subject", "subject_rep", "condition", "trial", "label", "label_name", "label_mean", "n_raters", "rater_scores",
               "label_timing"]
              + [f"p_{k}" for k in P_INDEX] + ["p_bmi"]
              + ["arms_position", "footwear", "external_load_kg", "stance", "pain_now",
                 "squat_duration_s", "fps_measured", "dropped_pct", "hip_depth_cm",
                 "started_at", "norm101_csv", "vel101_csv", "angles101_csv", "calc_norm101_csv", "bvh",
                 "knee_heading_corr_R", "knee_heading_corr_L", "kin_warnings", "camera_corrected", "source"])


def camera_kin_warnings(ws):
    """Versión solo cámara: los avisos de kinematics.py sobre IMUs (rumbo, correas, crosstalk, pies
    girados) no aplican: con la cámara salen del giro de cada segmento alrededor de su hueso, que es lo que
    peor ve MediaPipe, y no dicen nada de la flexión. Devuelve (avisos que sí aplican, notas informativas)."""
    imu = ("rumbo", "IMU", "correa", "crosstalk", "respecto a la pelvis", "rotación tibia-fémur")
    out, notes = [], []
    for w in ws:
        if any(k in w for k in imu):
            notes.append(w)
        else:
            out.append(w.replace("Revisa la calibración.", "Revisa que la persona se vea completa y que la "
                                 "cámara esté quieta (la nivelación se aprende de pie, fuera de la toma)."))
    return out, notes


def round_half_up(x):
    """Redondeo al entero más cercano; los empates suben (0.5 -> 1). Python's round() no hace esto."""
    return int(math.floor(x + 0.5))


# --------------------------------------------------------------------------- #
# Suscripción a un stream del middleware
# --------------------------------------------------------------------------- #
class Stream:
    """Recibe [topic, json] del middleware y guarda estadísticas en vivo."""

    def __init__(self, name, endpoint, topic, on_frame):
        self.name, self.endpoint, self.topic = name, endpoint, topic
        self.on_frame = on_frame
        self.last_rx = 0.0
        self.fps = 0.0
        self.n_channels = 0
        self.error = ""

    def run(self, stop):
        if zmq is None:
            self.error = "Falta pyzmq (pip install pyzmq): no se puede leer el middleware del traje."
            return
        sock = zmq.Context.instance().socket(zmq.SUB)
        sock.setsockopt(zmq.RCVTIMEO, 200)
        sock.setsockopt(zmq.LINGER, 0)
        sock.setsockopt(zmq.SUBSCRIBE, self.topic)
        try:
            sock.connect(self.endpoint)
        except zmq.ZMQError as e:
            self.error = f"no se pudo conectar a {self.endpoint}: {e}"
            return
        arrivals = deque()           # llegadas de los últimos 2 s, para los Hz en vivo
        while not stop.is_set():
            try:
                parts = sock.recv_multipart()
            except zmq.Again:
                continue
            except zmq.ZMQError as e:
                self.error = str(e)
                time.sleep(0.2)
                continue
            if len(parts) < 2 or parts[0] != self.topic:   # "bvh.raw" no es "bvh"
                continue
            try:
                msg = json.loads(parts[1])
            except ValueError:
                continue
            now = time.monotonic()
            arrivals.append(now)
            while arrivals and now - arrivals[0] > 2.0:
                arrivals.popleft()
            span = arrivals[-1] - arrivals[0]
            self.fps = (len(arrivals) - 1) / span if span > 0.2 else 0.0
            self.last_rx = now
            self.n_channels = len(msg.get("channels", []))
            self.error = ""
            self.on_frame(self.name, msg)
        sock.close()

    def live(self):
        age = time.monotonic() - self.last_rx if self.last_rx else None
        return {"endpoint": self.endpoint, "receiving": age is not None and age < 0.5,
                "fps": round(self.fps, 1), "channels": self.n_channels, "error": self.error}


class PoseStream:
    """Fuente «cámara» (versión sin traje). El navegador corre MediaPipe Pose y manda lotes de cuadros
    ({t, w: worldLandmarks, v: visibilidad}) a /api/pose; aquí se convierten al mismo BVH del Axis Neuron
    (pose_bvh.PoseToBVH) y entran al grabador exactamente como los frames del traje."""

    def __init__(self, name, on_frame):
        self.name, self.on_frame = name, on_frame
        self.endpoint = "cámara (MediaPipe en el navegador)"
        self.pose = pose_bvh.PoseToBVH()
        self.lock = threading.Lock()
        self.stamps = deque()            # t (reloj de la cámara) de los últimos 2 s, para los cuadros/s
        self.last_rx = 0.0
        self.last_t = None               # t del último cuadro entregado al grabador
        self.fps = 0.0
        self.n_channels = 0
        self.error = ""
        self.last_calib = 0.0
        self.client = {}

    def run(self, stop):                 # no hay hilo: los cuadros llegan por HTTP
        return

    def ingest(self, form):
        frames = form.get("frames") or []
        n = 0
        with self.lock:
            for f in frames:
                try:
                    t, w, v = float(f["t"]), f["w"], f.get("v")
                    if len(w) < 33:
                        continue
                    msgs = self.pose.feed(t, w, v)
                except (KeyError, TypeError, ValueError, IndexError):
                    continue
                for m in msgs:
                    self.stamps.append(m["t"])
                    while self.stamps and m["t"] - self.stamps[0] > 2.0:
                        self.stamps.popleft()
                    span = self.stamps[-1] - self.stamps[0]
                    self.fps = (len(self.stamps) - 1) / span if span > 0.2 else 0.0
                    self.n_channels = len(m["channels"])
                    self.last_t = m["t"]
                    self.on_frame(self.name, m)
                    n += 1
            if frames:
                self.last_rx = time.monotonic()
                self.error = ""
            self.client = form.get("client") or self.client
            now = time.monotonic()
            if not self.pose.frozen and now - self.last_calib > 2.0:   # profundidad, nivelación, huesos
                self.last_calib = now
                try:
                    self.pose.update_depth()
                except Exception as e:  # noqa: BLE001
                    self.error = f"No se pudo estimar la profundidad: {e}"
        return n

    def set_height(self, height_cm):
        with self.lock:
            self.pose.set_height(height_cm)

    def freeze(self, on):
        self.pose.frozen = bool(on)

    def skeleton(self):
        with self.lock:
            return self.pose.skeleton_json(), self.pose.hierarchy.strip(), self.pose.version

    def info(self):
        p = self.pose
        return {"k_depth": round(p.k_depth, 2), "level_deg": p.level_deg, "height_cm": p.height_cm,
                "bones_ready": len(p.seg_len), "frozen": p.frozen, "delay_s": pose_bvh.SMOOTH_HALF_S,
                "client": self.client}

    def live(self):
        age = time.monotonic() - self.last_rx if self.last_rx else None
        return {"endpoint": self.endpoint, "receiving": age is not None and age < 1.0,
                "fps": round(self.fps, 1), "channels": self.n_channels, "error": self.error,
                "camera": self.info()}


# --------------------------------------------------------------------------- #
# Procesamiento de una sentadilla
# --------------------------------------------------------------------------- #
def hips_y(frames):
    """Altura de la cadera por frame (suavizada con media móvil de 5), o None."""
    n_ch = len(frames[-1][2])
    if n_ch not in (180, 186, 354, 360):
        return None
    n_ref = 6 if n_ch in (186, 360) else 0
    y = [f[2][n_ref + 1] if len(f[2]) == n_ch else float("nan") for f in frames]
    return smooth(y)


def smooth(v, k=2):
    out = []
    for i in range(len(v)):
        win = [x for x in v[max(0, i - k):i + k + 1] if x == x]
        out.append(sum(win) / len(win) if win else 0.0)
    return out


def count_squats(frames):
    """Una sentadilla = la cadera baja del 60 % de su bajada y vuelve a subir del 30 %."""
    y = hips_y(frames)
    if y is None:
        return {"squats_detected": None, "hip_depth_cm": None}
    top, depth = max(y), max(y) - min(y)
    if depth < MIN_DEPTH_CM:
        return {"squats_detected": 0, "hip_depth_cm": round(depth, 1)}
    low, high = top - 0.6 * depth, top - 0.3 * depth
    count, down = 0, False
    for v in y:
        if not down and v < low:
            down, count = True, count + 1
        elif down and v > high:
            down = False
    return {"squats_detected": count, "hip_depth_cm": round(depth, 1)}


def segment_squat(frames):
    """(i_inicio, i_fin, avisos) de la sentadilla más profunda, o None.

    Inicio: último instante antes del fondo con la cadera a su altura de pie (menos 5 % de
    la bajada). Fin: primer instante después del fondo en que vuelve a esa altura.
    """
    y = hips_y(frames)
    if not y or len(y) < 5:
        return None
    i_min = min(range(len(y)), key=y.__getitem__)
    top_pre, top_post = max(y[:i_min + 1]), max(y[i_min:])
    if min(top_pre, top_post) - y[i_min] < MIN_DEPTH_CM:
        return None
    thr_pre = top_pre - max(1.0, 0.05 * (top_pre - y[i_min]))
    thr_post = top_post - max(1.0, 0.05 * (top_post - y[i_min]))
    warn = []
    i0 = i_min
    while i0 > 0 and y[i0] < thr_pre:
        i0 -= 1
    if i0 == 0 and y[0] < thr_pre:
        warn.append("La toma empezó con la persona ya bajando: dale PLAY con la persona quieta de pie.")
    i1 = i_min
    while i1 < len(y) - 1 and y[i1] < thr_post:
        i1 += 1
    if i1 == len(y) - 1 and y[i1] < thr_post:
        warn.append("Se dio STOP antes de que la persona terminara de subir.")
    return i0, i1, warn


def unwrap_deg(vals):
    """Evita saltos falsos de ±360° (179° -> -179°) antes de interpolar o derivar."""
    out, off = [vals[0]], 0.0
    for a, b in zip(vals, vals[1:]):
        d = b - a
        off += -360 if d > 180 else 360 if d < -180 else 0
        out.append(b + off)
    return out


def derivative(ts, v):
    """Derivada respecto al tiempo real (diferencias centradas), unidades/s."""
    n = len(v)
    out = []
    for i in range(n):
        a, b = max(0, i - 1), min(n - 1, i + 1)
        dt = ts[b] - ts[a]
        out.append((v[b] - v[a]) / dt if dt > 0 else 0.0)
    return out


def resample(ts, cols_vals, t0, t1, n=N_POINTS):
    """Interpolación lineal de cada columna a n instantes equiespaciados entre t0 y t1."""
    tq = [t0 + (t1 - t0) * k / (n - 1) for k in range(n)]
    rows, j = [], 0
    for t in tq:
        while j < len(ts) - 2 and ts[j + 1] < t:
            j += 1
        ta, tb = ts[j], ts[j + 1]
        w = 0.0 if tb == ta else min(1.0, max(0.0, (t - ta) / (tb - ta)))
        rows.append([c[j] + w * (c[j + 1] - c[j]) for c in cols_vals])
    return tq, rows


def column_names(sk, n):
    """Nombres <hueso>_<canal> según la jerarquía del middleware. Devuelve (nombres, n_ref)."""
    names = [f"{j['name']}_{c}" for j in (sk or {}).get("joints", []) for c in j["channels"]]
    extra = n - len(names)
    if names and extra == 6:
        return [f"Reference_{c}" for c in ("Xposition", "Yposition", "Zposition",
                                           "Yrotation", "Xrotation", "Zrotation")] + names, 6
    if names and extra == 0:
        return names, 0
    return [f"ch_{i:03d}" for i in range(n)], 0


def parse_raters(raw):
    """[{'name': 'Fisio 1', 'score': '0'}, ...] -> (etiqueta, promedio, detalle).

    Los puntajes vacíos no cuentan. Etiqueta = promedio redondeado (empates suben).
    """
    if not isinstance(raw, list):
        raise ValueError("Formato de calificaciones inválido.")
    detail = []
    for r in raw:
        name = str((r or {}).get("name", "")).strip()[:40] or "Sin nombre"
        score = str((r or {}).get("score", "")).strip()
        if score == "":
            continue
        if score not in ("0", "1", "2", "3"):
            raise ValueError(f"El puntaje de {name} debe ser 0, 1, 2 o 3.")
        src = str((r or {}).get("source", "presencial"))
        detail.append({"name": name, "score": int(score), "source": "remota" if src == "remota" else "presencial"})
    return label_of(detail) + (detail,)


def label_of(detail):
    """(etiqueta, promedio) de una lista de puntajes [{'score': 0-3, ...}]; (None, None) si está vacía."""
    if not detail:
        return None, None
    mean = sum(d["score"] for d in detail) / len(detail)
    return min(3, round_half_up(mean)), round(mean, 3)


def label_timing(detail):
    """'en vivo', 'diferida', 'mixta' o '' según cuándo se calificó la toma."""
    whens = {d.get("when", "en_vivo") for d in detail or []}
    if not whens:
        return ""
    if whens == {"en_vivo"}:
        return "en vivo"
    if whens == {"diferida"}:
        return "diferida"
    return "mixta"


def bvh_downsample(text, max_fps=30, decimals=2):
    """BVH más liviano para la votación remota: máximo max_fps cuadros/s y valores redondeados."""
    head, sep, motion = text.partition("MOTION")
    if not sep:
        return ""
    lines = [ln for ln in motion.strip().splitlines() if ln.strip()]
    try:
        dt = float(lines[1].split(":", 1)[1])
    except (IndexError, ValueError):
        return ""
    rows = lines[2:]
    step = max(1, math.ceil(round((1.0 / dt) / max_fps, 3))) if dt > 0 else 1   # 120 Hz -> cada 4 = 30 Hz
    keep = rows[::step]
    fmt = f"{{:.{decimals}f}}"
    out = [" ".join(fmt.format(float(v)) for v in r.split()) for r in keep]
    return (head + "MOTION\n" + f"Frames: {len(out)}\n" + f"Frame Time: {dt * step:.6f}\n" + "\n".join(out) + "\n")


def write_csv(path, header, rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


# --------------------------------------------------------------------------- #
# Enlace con la votación remota (vote.py, proceso aparte)
# --------------------------------------------------------------------------- #
class VoteLink:
    """Habla con vote.py por su puerto de administración local.

    Todo va en hilos aparte y con timeouts cortos: si vote.py no está abierto, se cae o
    responde lento, la grabación no se entera. Nunca lanza excepciones hacia afuera.
    """

    def __init__(self, admin_url):
        self.url = (admin_url or "").rstrip("/")
        self.cache, self.cache_t = {"available": False}, 0.0
        self.current = None

    def _post(self, path, payload, timeout=3.0):
        req = urllib.request.Request(self.url + path, data=json.dumps(payload).encode(),
                                     headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.load(r)

    def _bg(self, fn):
        if self.url:
            threading.Thread(target=fn, daemon=True).start()

    def open(self, poll_id, title, bvh, seg):
        self.current = poll_id

        def go():
            try:
                self._post("/admin/open", {"id": poll_id, "title": title, "bvh": bvh or "", "seg": seg})
            except Exception:  # noqa: BLE001 - la votación es opcional
                pass
        self._bg(go)

    def close(self):
        pid, self.current = self.current, None
        if pid is None:
            return

        def go():
            try:
                self._post("/admin/close", {"id": pid})
            except Exception:  # noqa: BLE001
                pass
        self._bg(go)

    def status(self):
        """Estado para la página (cacheado 1 s; timeout de 0,4 s)."""
        if not self.url:
            return {"available": False}
        if time.time() - self.cache_t < 1.0:
            return self.cache
        try:
            with urllib.request.urlopen(self.url + "/admin/info", timeout=0.4) as r:
                info = json.load(r)
            poll = info.get("poll") or {}
            same = poll.get("id") is not None and poll.get("id") == self.current
            self.cache = {"available": True, "pin": info.get("pin"), "public_url": info.get("public_url"),
                          "lan_urls": info.get("lan_urls", []), "poll_open": bool(same and poll.get("open")),
                          "votes": info.get("votes", []) if same else []}
        except Exception:  # noqa: BLE001
            self.cache = {"available": False}
        self.cache_t = time.time()
        return self.cache


# --------------------------------------------------------------------------- #
# Sesión de grabación
# --------------------------------------------------------------------------- #
class Recorder:
    def __init__(self, args):
        self.args = args
        self.out = Path(args.out).resolve()
        self.lock = threading.Lock()
        self.state = "idle"          # idle -> recording -> review -> idle
        self.info = {}
        self.buf = {"bvh": [], "calc": []}
        self.events = []
        self.t_start = self.t_stop = self.mono_start = 0.0
        self.review = None
        self.kin = None
        self.skel = (None, None, "")  # (skeleton json, texto HIERARCHY, error)
        self.live_skel = (None, None, "", 0.0, 0)  # igual + momento de lectura + n canales
        self.latest = None            # último frame BVH, para la vista en vivo
        self.votes = VoteLink(args.vote_admin)
        self.last_saved = None
        # (t, canales) de los últimos ~5 min del traje. Los canales van en array('f') (4 bytes por valor)
        # para que 5 min a 120 fps ocupen ~60 MB y no ~450 MB como listas de Python.
        self.ring = deque(maxlen=int(RING_S * 130))
        self.camcal = None            # corrección de rumbo activa (calibración con cámara)
        self.camcal_pending = None    # resultado de la última calibración, aún sin aplicar
        self.buf_corr = None          # frames de la toma con la corrección aplicada
        self.lib_poll = None          # toma guardada con votación remota abierta (calificación posterior)
        self.pose = None              # PoseStream en la versión solo cámara (--fuente camara)

    def on_frame(self, name, msg):
        if name == "bvh":
            self.latest = msg
            try:
                self.ring.append((msg.get("t", time.time()), array("f", msg.get("channels") or [])))
            except (TypeError, ValueError):
                pass
        if self.state != "recording":
            return
        with self.lock:
            if self.state == "recording":
                self.buf[name].append((msg.get("t", time.time()), msg.get("frame"), msg.get("channels", [])))

    # ---- acciones -------------------------------------------------------- #
    def start(self, form):
        subj = (form.get("subject") or "").strip().upper()
        cond = (form.get("condition") or "").strip().upper()
        if not ID_RE.match(subj):
            raise ValueError("Elige un participante registrado.")
        if cond not in CONDITIONS:
            raise ValueError(f"Condición inválida. Opciones: {', '.join(CONDITIONS)}.")
        part = self.participant(subj)
        if not part:
            raise ValueError(f"El participante {subj} no está registrado. Regístralo primero.")
        if part.get("consent") != "Sí":
            raise ValueError(f"{subj} no tiene consentimiento informado firmado: no se puede grabar.")
        session = self.parse_session(form)
        if self.pose:
            if self.state != "idle":
                raise ValueError("Ya hay una toma en curso o pendiente de guardar.")
            # Esqueleto a la estatura del participante y profundidad/nivelación fijas durante la toma
            self.pose.set_height(part.get("height_cm"))
            self.pose.freeze(True)
        with self.lock:
            if self.state != "idle":
                raise ValueError("Ya hay una toma en curso o pendiente de guardar.")
            if self.lib_poll:                       # una votación de toma guardada no puede quedar abierta
                self.lib_poll = None
                self.votes.close()
            self.info = {
                "subject": subj, "condition": cond, "trial": self.next_trial(subj, cond),
                "operator": session["operator"], "arms": session["arms"],
                "session": session, "participant": part,
            }
            self.buf = {"bvh": [], "calc": []}
            self.buf_corr = None
            self.events = []
            self.t_start, self.mono_start = time.time(), time.monotonic()
            self.review = None
            self.state = "recording"
        return self.info

    # ---- participantes --------------------------------------------------- #
    @staticmethod
    def parse_session(form):
        def num(key, lo, hi, default):
            raw = str(form.get(key, "")).strip().replace(",", ".")
            if raw == "":
                return default
            try:
                v = float(raw)
            except ValueError:
                raise ValueError(f"Valor inválido en «{key}»: {raw}") from None
            if not lo <= v <= hi:
                raise ValueError(f"«{key}» debe estar entre {lo} y {hi}.")
            return v
        footwear = (form.get("footwear") or FOOTWEAR[0]).strip()
        stance = (form.get("stance") or STANCE[0]).strip()
        if footwear not in FOOTWEAR or stance not in STANCE:
            raise ValueError("Calzado o apertura de pies inválidos.")
        return {"arms": (form.get("arms") or "").strip(), "footwear": footwear, "stance": stance,
                "external_load_kg": num("external_load_kg", 0, 400, 0.0),
                "pain_now": num("pain_now", 0, 10, None),
                "operator": (form.get("operator") or "").strip()[:60]}

    def participant(self, pid):
        f = self.out / pid / "sujeto.json"
        try:
            return json.loads(f.read_text(encoding="utf-8")) if f.exists() else None
        except (OSError, ValueError):
            return None

    def participants(self):
        out = []
        if self.out.exists():
            for f in sorted(self.out.glob("*/sujeto.json")):
                try:
                    d = json.loads(f.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    continue
                if "id" in d:            # fichas nuevas (las de versiones anteriores no tienen "id")
                    out.append(d)
        return out

    def save_participant(self, form):
        rec = {}
        for fdef in PARTICIPANT_FIELDS:
            k, raw = fdef["key"], str(form.get(fdef["key"], "")).strip()
            if fdef["type"] == "id":
                raw = raw.upper()
                if not ID_RE.match(raw):
                    raise ValueError("El código solo puede tener letras, números, _ o - (ej. P001).")
            if fdef.get("required") and raw == "":
                raise ValueError(f"Falta: {fdef['label']}.")
            if raw and fdef["type"] == "select" and raw not in fdef["options"]:
                raise ValueError(f"Valor inválido en {fdef['label']}.")
            if raw and fdef["type"] == "number":
                try:
                    v = float(raw.replace(",", "."))
                except ValueError:
                    raise ValueError(f"{fdef['label']} debe ser un número.") from None
                if not fdef["min"] <= v <= fdef["max"]:
                    raise ValueError(f"{fdef['label']} debe estar entre {fdef['min']} y {fdef['max']}.")
                raw = int(v) if v.is_integer() else round(v, 1)
            rec[k] = raw[:300] if isinstance(raw, str) else raw
        rec["bmi"] = round(rec["weight_kg"] / (rec["height_cm"] / 100) ** 2, 1)
        # Coherencia de las medidas segmentarias con la estatura (antropometría de Winter / Drillis):
        # muslo y pierna ≈ 0,245·estatura, pie ≈ 0,152·estatura. Un error aquí (p. ej. 80 cm de pierna
        # para 174 cm de estatura) suele ser una medida tomada entre otros puntos.
        for key, lo, hi, txt in (("upper_leg_cm", 0.18, 0.32, "trocánter mayor → epicóndilo lateral"),
                                 ("lower_leg_cm", 0.18, 0.32, "epicóndilo lateral → maléolo lateral"),
                                 ("foot_cm", 0.12, 0.19, "talón → punta del dedo más largo")):
            v, h = rec.get(key), rec["height_cm"]
            if isinstance(v, (int, float)) and not lo * h <= v <= hi * h:
                label = next(f["label"] for f in PARTICIPANT_FIELDS if f["key"] == key)
                raise ValueError(f"{label} = {v} cm no es coherente con una estatura de {h} cm "
                                 f"(lo esperable es {lo * h:.0f}–{hi * h:.0f} cm). Mide {txt}.")
        old = self.participant(rec["id"]) or {}
        now = datetime.now().isoformat(timespec="seconds")
        rec["created_at"], rec["updated_at"] = old.get("created_at", now), now
        folder = self.out / rec["id"]
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "sujeto.json").write_text(json.dumps(rec, indent=2, ensure_ascii=False), encoding="utf-8")
        self.rebuild_participants()
        return rec

    def rebuild_participants(self):
        keys = [f["key"] for f in PARTICIPANT_FIELDS] + ["bmi", "created_at", "updated_at"]
        write_csv(self.out / "participantes.csv", keys,
                  ([p.get(k, "") for k in keys] for p in self.participants()))

    def mark(self, kind):
        if kind != "sync":
            raise ValueError("Tipo de marca inválido.")
        with self.lock:
            if self.state != "recording":
                raise ValueError("Solo se puede marcar durante la grabación.")
            n = sum(1 for e in self.events if e["type"] == kind) + 1
            self.events.append({"t": time.time(), "type": kind, "n": n})
            return n

    def stop(self):
        if self.pose:
            # Los cuadros de la cámara llegan con ~0,3 s de retardo (suavizado centrado + lotes): se sigue
            # grabando hasta que llegue el del momento de STOP y luego se recorta la toma a [inicio, STOP].
            with self.lock:
                if self.state != "recording":
                    raise ValueError("No hay una grabación en curso.")
                t_stop = time.time()
            t_end = time.monotonic() + CAM_STOP_WAIT_S
            while time.monotonic() < t_end and (self.pose.last_t or 0) < t_stop:
                time.sleep(0.05)
        with self.lock:
            if self.state != "recording":
                raise ValueError("No hay una grabación en curso.")
            self.state = "review"
            self.t_stop = time.time()
            if self.pose:
                self.t_stop = t_stop
                self.buf = {k: [f for f in v if self.t_start <= f[0] <= t_stop] for k, v in self.buf.items()}
        if self.pose:
            self.pose.freeze(False)
        self.skel = self.fetch_skeleton()      # fuera del lock: es una petición HTTP
        with self.lock:
            self.review = self.quality()
            info, q = dict(self.info), dict(self.review)
            bvh_small = self.bvh_text(self.buf_corr or self.buf["bvh"], max_fps=30, decimals=2)
        self.votes.open(f"{info['subject']}_{info['condition']}_{info['trial']:02d}",
                        f"{info['subject']} · {CONDITION_LABELS.get(info['condition'], info['condition']).split(' · ')[0]} · toma {info['trial']:02d}",
                        bvh_small, [q.get("squat_start_s"), q.get("squat_end_s")])
        return self.review

    def finish(self, keep, form):
        with self.lock:
            if self.state != "review":
                raise ValueError("No hay una toma pendiente.")
            label = parse_raters(form.get("raters") or [])
            notes = (form.get("notes") or "").strip()
            path = self.write(keep, label, notes)
            self.state = "idle"
            self.last_saved = {"path": str(path), "kept": keep, "name": path.stem,
                               "label": label[0], "label_name": LABELS.get(label[0], "sin calificar")}
        self.votes.close()
        if keep:
            self.rebuild_index()
        return self.last_saved

    def cancel(self):
        if self.pose:
            self.pose.freeze(False)
        with self.lock:
            self.state = "idle"
            self.buf = {"bvh": [], "calc": []}
            self.events = []
        self.votes.close()

    # ---- control de calidad --------------------------------------------- #
    def quality(self):
        frames = self.buf["bvh"]
        n = len(frames)
        q = {"n_frames": n, "duration_s": round(self.t_stop - self.t_start, 2), "warnings": []}
        if n < 2:
            q.update(fps_measured=0.0, dropped_frames=0, dropped_pct=0.0, channels=0,
                     squats_detected=None, hip_depth_cm=None, squat_duration_s=None, ok=False)
            q["warnings"].append("No llegaron datos de la cámara. Revisa que la cámara esté encendida y que la "
                                 "persona se vea completa." if self.pose else
                                 "No llegaron datos del traje. Revisa Axis Neuron y el middleware.")
            return q
        # El índice de frame de Axis Neuron da la vuelta cada FRAME_WRAP frames (511 -> 0): no es un reinicio.
        dropped = disc = wraps = 0
        for a, b in zip(frames, frames[1:]):
            if a[1] is None or b[1] is None:
                continue
            d = b[1] - a[1]
            if d <= 0 and a[1] >= FRAME_WRAP - 8 and b[1] < 8:
                wraps += 1
                d = b[1] + FRAME_WRAP - a[1]
            dropped += d - 1 if d > 1 else 0
            disc += 1 if d <= 0 else 0
        pct = 100.0 * dropped / (n + dropped)
        # fps = frames recibidos (más los perdidos) / duración. La mediana de los tiempos de llegada no sirve:
        # los paquetes UDP llegan en ráfagas y la daba ~2,5 veces más alta (p. ej. 298 en vez de 120).
        span = frames[-1][0] - frames[0][0]
        fps = (n - 1 + dropped) / span if span > 0 else 0.0
        q.update(fps_measured=round(fps, 2), dropped_frames=dropped, dropped_pct=round(pct, 2),
                 discontinuities=disc, frame_wraps=wraps, channels=len(frames[-1][2]),
                 n_calc_frames=len(self.buf["calc"]))
        if self.pose and fps < CAM_MIN_FPS:
            q["warnings"].append(f"La cámara entregó solo {fps:.0f} cuadros/s (mínimo sugerido {CAM_MIN_FPS:.0f}). "
                                 "Cierra otros programas, usa más luz o baja la resolución de la cámara.")
        if pct > MAX_DROP_PCT:
            q["warnings"].append(f"Se perdió el {pct:.1f} % de los frames (máximo sugerido {MAX_DROP_PCT} %).")
        if disc:
            q["warnings"].append(f"El índice de frame se reinició {disc} vez/veces (¿se reinició Axis Neuron?).")
        if q["duration_s"] < MIN_DURATION_S:
            q["warnings"].append("La toma dura menos de 2 s.")
        if len({len(f[2]) for f in frames}) > 1:
            q["warnings"].append("El número de canales cambió durante la toma.")
        if self.args.calc_endpoint and not self.buf["calc"]:
            q["warnings"].append("No llegaron datos de Calculation Data.")
        q.update(count_squats(frames))
        if q["squats_detected"] is None:
            q["warnings"].append("No se pudo estimar la sentadilla: falta la posición de la cadera "
                                 "(activa Displacement en Axis Neuron).")
        elif q["squats_detected"] == 0:
            q["warnings"].append(f"No se detectó ninguna sentadilla (la cadera bajó solo {q['hip_depth_cm']} cm).")
        elif q["squats_detected"] > 1:
            q["warnings"].append(f"Se detectaron {q['squats_detected']} sentadillas. Cada toma debe tener "
                                 "solo una: descarta y repite.")
        seg = segment_squat(frames)
        if seg:
            i0, i1, w = seg
            t0 = frames[0][0]
            q.update(squat_start_s=round(frames[i0][0] - t0, 3), squat_end_s=round(frames[i1][0] - t0, 3),
                     squat_duration_s=round(frames[i1][0] - frames[i0][0], 3))
            q["warnings"] += w
        else:
            q.update(squat_start_s=None, squat_end_s=None, squat_duration_s=None)
        if self.skel[2]:
            q["warnings"].append(self.skel[2])
        # Ángulos anatómicos y chequeo de calibración (rodillas que "se abren", rumbo de la canilla)
        self.kin = self.kin_raw = None
        self.buf_corr = None
        if self.camcal:
            try:
                self.buf_corr = [(t, fr, self.correct(ch)) for t, fr, ch in frames]
                q["camera_corrected"] = True
            except Exception as e:  # noqa: BLE001
                self.buf_corr = None
                q["warnings"].append(f"No se pudo aplicar la corrección de la cámara: {e}")
        try:
            n_ch = len(frames[-1][2])
            cols, _ = column_names(self.skel[0], n_ch)
            src = self.buf_corr or frames
            part = [f for f in src if len(f[2]) == n_ch]
            if len(part) == len(frames):
                if self.buf_corr:
                    self.kin_raw = kinematics.compute(cols, [f[2] for f in frames], seg[:2] if seg else None)
                self.kin = kinematics.compute(cols, [f[2] for f in part], seg[:2] if seg else None)
                if self.kin["columns"]:
                    if self.pose:          # versión solo cámara: sin avisos de IMUs ni de medidas de Axis Neuron
                        self.kin["warnings"], notes = camera_kin_warnings(self.kin["warnings"])
                        if notes:            # se guardan en el .json (quality.camera_notes), sin marcar la toma
                            q["camera_notes"] = ["Giro alrededor del hueso poco confiable con cámara (no afecta la "
                                                 "flexión): " + n for n in notes]
                    else:
                        self.kin["warnings"] += kinematics.check_lengths(
                            self.kin["summary"].get("segment_lengths_cm"), (self.info or {}).get("participant"))
                    q["kinematics"] = self.kin["summary"]
                    q["warnings"] += self.kin["warnings"]
        except Exception as e:  # noqa: BLE001 - nunca debe impedir guardar la toma
            q["warnings"].append(f"No se pudieron calcular los ángulos anatómicos: {e}")
        q["ok"] = not q["warnings"]
        return q

    # ---- calibración con cámara (MediaPipe) ------------------------------ #
    def camcal_fit(self, form):
        if self.pose:
            raise ValueError("La calibración con cámara corrige los sensores del traje; en la versión solo cámara no aplica.")
        """Ajusta la corrección de rumbo con los cuadros de la cámara y el BVH de esos mismos segundos."""
        cam = [c for c in (form.get("frames") or []) if isinstance(c, dict) and c.get("w")]
        if len(cam) < 30:
            raise ValueError("La cámara no detectó a la persona en suficientes cuadros. Revisa el encuadre "
                             "(cuerpo completo, de la cabeza a los pies) y la luz.")
        t0, t1 = min(c["t"] for c in cam), max(c["t"] for c in cam)
        imu = [f for f in list(self.ring) if t0 - 1.5 <= f[0] <= t1 + 1.5]
        if len(imu) < 100:
            raise ValueError("No llegaron datos del traje durante la calibración. Revisa Axis Neuron y el middleware.")
        n_ch = len(imu[-1][1])
        imu = [f for f in imu if len(f[1]) == n_ch]
        sk, _hier, err = self.fetch_skeleton()
        if err:
            raise ValueError(err)
        cols, _ = column_names(sk, n_ch)
        skel = camcalib.Skeleton(sk["joints"], cols)
        only = camcalib.parse_parts(form.get("parts"))           # None = rutina completa (todas las partes)
        rep = camcalib.fit(skel, imu, cam, only=only)
        rep["created_at"] = datetime.now().isoformat(timespec="seconds")
        rep["parts"] = [p for p in camcalib.PARTS if only is None or set(camcalib.PARTS[p][1]) <= only]
        prev = self.camcal if self.camcal and self.camcal["n_ch"] == n_ch else None
        rep["prev_active"] = bool(prev)
        if rep.get("ok") and only is not None and prev:
            # Parcial con una corrección ya activa: las partes no elegidas conservan la anterior.
            psi, feet = self._merge(prev, rep, only)
            rep["merged_preview"] = {"psi": psi, "feet": sorted(feet)}
            try:
                tt = rep.get("trunk_twist")
                if tt:
                    tt["after_deg"] = camcalib.trunk_vs_pelvis(skel, imu, cam, rep.get("lag_s") or 0.0,
                                                               camcalib.Corrector(skel, psi, feet))
            except Exception:  # noqa: BLE001 - informativo
                pass
        tt = rep.get("trunk_twist") or {}
        if rep.get("ok") and only is not None and not {"tronco", "pelvis"} <= only and tt.get("after_deg") is not None \
                and abs(tt["after_deg"]) >= 20:
            rep["warnings"].append(
                f"El tronco queda girado {abs(tt['after_deg']):.0f}° respecto a la cadera estando de pie. Para "
                "corregirlo, marca «Tronco y cabeza» y «Cadera (pelvis)» y haz esa rutina (unos 80 s).")
        self.camcal_pending = {"report": rep, "skel": skel, "n_ch": n_ch, "only": only} if rep.get("ok") else None
        return rep

    @staticmethod
    def _merge(prev, rep, only):
        """Corrección combinada: grupos elegidos = resultado nuevo; los demás = la corrección activa."""
        psi = {g: v for g, v in prev["psi"].items() if g not in only}
        psi.update(rep.get("psi_apply") or {})
        feet = {b: q for b, q in prev["feet"].items() if camcalib.group_of(b) not in only}
        feet.update(rep.get("bone_apply") or {})
        return psi, feet

    def camcal_apply(self):
        p = self.camcal_pending
        if not p:
            raise ValueError("No hay una calibración con cámara para aplicar. Haz la rutina primero.")
        applied = datetime.now()
        rep, only = p["report"], p.get("only")
        prev = self.camcal if self.camcal and self.camcal["n_ch"] == p["n_ch"] else None
        if only is not None and prev:
            psi, feet = self._merge(prev, rep, only)
            rep = {**rep, "psi_apply": psi, "bone_apply": feet, "merged_with": prev["applied_at"]}
        else:
            psi, feet = dict(rep.get("psi_apply") or {}), dict(rep.get("bone_apply") or {})
        self.camcal = {**p, "report": rep, "psi": psi, "feet": feet,
                       "corrector": camcalib.Corrector(p["skel"], psi, feet),
                       "applied_at": applied.isoformat(timespec="seconds")}
        try:   # registro de cada calibración aplicada (para saber con qué corrección se grabó cada toma)
            d = self.out / "_calibracion_camara"
            d.mkdir(parents=True, exist_ok=True)
            (d / f"camcal_{applied.strftime('%Y%m%d-%H%M%S')}.json").write_text(
                json.dumps({**rep, "applied_at": self.camcal["applied_at"]}, indent=2, ensure_ascii=False),
                encoding="utf-8")
        except OSError:
            pass
        return self.camcal_status()

    def camcal_clear(self):
        self.camcal = None
        return self.camcal_status()

    def correct(self, ch):
        """Canales BVH con la corrección de la cámara (o tal cual si no hay corrección activa)."""
        c = self.camcal
        if not c or len(ch) != c["n_ch"]:
            return ch
        return c["corrector"].apply(ch)

    def camcal_status(self):
        c = self.camcal
        if not c:
            return {"active": False, "pending": bool(self.camcal_pending)}
        rep = c["report"]
        corrected = dict(c["psi"])
        for b in c["feet"]:
            corrected.setdefault(camcalib.group_of(b), 0.0)
        return {"active": True, "pending": False, "applied_at": c["applied_at"], "corrected": corrected,
                "parts": rep.get("parts"), "merged_with": rep.get("merged_with"),
                "error_before_deg": rep.get("error_before_deg"), "error_after_deg": rep.get("error_after_deg")}

    # ---- jerarquía y BVH ------------------------------------------------- #
    def fetch_skeleton(self):
        if self.pose:
            sk, hier, _ = self.pose.skeleton()
            return sk, hier, ""
        base = self.args.middleware_http.rstrip("/")
        try:
            with urllib.request.urlopen(base + "/skeleton", timeout=2) as r:
                sk = json.load(r)
            with urllib.request.urlopen(base + "/bvh", timeout=2) as r:
                hierarchy = r.read().decode("utf-8", "ignore").split("MOTION")[0].strip()
            if not sk.get("joints") or not hierarchy.startswith("HIERARCHY"):
                return None, None, "El middleware aún no tiene la jerarquía del esqueleto."
            return sk, hierarchy, ""
        except Exception as e:  # noqa: BLE001 - se reporta como aviso
            return None, None, f"No se pudo leer la jerarquía del middleware: {e}"

    def bvh_text(self, frames, max_fps=None, decimals=4):
        """Texto BVH (jerarquía + frames sin bloque de referencia) para reproducir o guardar.
        max_fps reduce la frecuencia (p. ej. 30 Hz para los celulares de la votación remota)."""
        sk, hierarchy, _ = self.skel
        if not frames or not hierarchy:
            return None
        n_ch = len(frames[-1][2])
        _, n_ref = column_names(sk, n_ch)
        fps = (self.review or {}).get("fps_measured") or 60.0
        step = max(1, round(fps / max_fps)) if max_fps else 1
        frames = frames[::step]
        lines = [hierarchy, "MOTION", f"Frames: {len(frames)}", f"Frame Time: {step / fps:.6f}"]
        lines += [" ".join(f"{v:.{decimals}f}" for v in ch[n_ref:]) for _t, _fr, ch in frames]
        return "\n".join(lines) + "\n"

    def live_hierarchy(self):
        """Jerarquía para la vista en vivo (cacheada; se vuelve a pedir si cambian los canales)."""
        sk, hier, err, t, n = self.live_skel
        n_now = len((self.latest or {}).get("channels", []))
        if self.pose:
            n_now = (n_now, self.pose.pose.version)        # cambia la estatura -> cambia la jerarquía
        if hier and n == n_now:
            return hier
        if time.time() - t < 2.0 and not hier:
            return None
        sk, hier, err = self.fetch_skeleton()
        self.live_skel = (sk, hier, err, time.time(), n_now)
        return hier

    def current_bvh(self):
        with self.lock:
            if self.state != "review":
                return None
            return self.bvh_text(self.buf_corr or self.buf["bvh"])

    # ---- escritura ------------------------------------------------------- #
    def progress(self, subj):
        """Resumen de un participante: tomas guardadas por condición y cuántas faltan por calificar."""
        out = {"subject": subj, "total": 0, "unrated": 0,
               "by_condition": {c: {"n": 0, "unrated": 0, "next": f"{subj}_{c}_{self.next_trial(subj, c):02d}"}
                                for c in CONDITIONS}}
        if not subj or not ID_RE.match(subj):
            return out
        for t in self.saved_trials():
            if t["subject"] != subj or t["condition"] not in out["by_condition"]:
                continue
            d = out["by_condition"][t["condition"]]
            d["n"] += 1
            d["unrated"] += not t["rated"]
            out["total"] += 1
            out["unrated"] += not t["rated"]
        return out

    def next_trial(self, subj, cond):
        nums = [int(m.group(1)) for p in (self.out / subj).glob(f"{subj}_{cond}_*.json")
                if (m := re.match(rf"{re.escape(subj)}_{cond}_(\d+)\.json$", p.name))]
        return max(nums, default=0) + 1

    def write(self, keep, label_info, notes):
        info, q = self.info, self.review
        label, label_mean, raters = label_info
        if keep:
            folder = self.out / info["subject"]
            base = f"{info['subject']}_{info['condition']}_{info['trial']:02d}"
        else:
            folder = self.out / "_descartadas"
            base = f"{info['subject']}_{info['condition']}_" + \
                   datetime.fromtimestamp(self.t_start).strftime("%Y%m%d-%H%M%S")
        folder.mkdir(parents=True, exist_ok=True)

        frames, calc = self.buf["bvh"], self.buf["calc"]
        n_ch = len(frames[-1][2]) if frames else 0
        sk = self.skel[0]
        cols, n_ref = column_names(sk, n_ch)
        files, warnings = {}, list(q["warnings"])
        t_first = frames[0][0] if frames else self.t_start
        bones = [j["name"] for j in (sk or {}).get("joints") or [] if j.get("channels")]

        # --- En fotogramas: lo que llegó del traje ------------------------
        if frames:
            write_csv(folder / f"{base}_bvh.csv", ["t", "t_rel", "frame"] + cols,
                      ([f"{t:.6f}", f"{t - t_first:.6f}", fr] + [f"{v:.5f}" for v in ch]
                       for t, fr, ch in frames))
            files["bvh_csv"] = f"{base}_bvh.csv"
            text = self.bvh_text(self.buf_corr or frames)
            if text:
                (folder / f"{base}.bvh").write_text(text, encoding="utf-8")
                files["bvh"] = f"{base}.bvh"
            if self.buf_corr:
                # La reproducción (.bvh) y los ángulos usan la versión corregida con la cámara;
                # lo que llegó del traje queda intacto en _bvh.csv y _raw.bvh.
                write_csv(folder / f"{base}_bvh_corr.csv", ["t", "t_rel", "frame"] + cols,
                          ([f"{t:.6f}", f"{t - t_first:.6f}", fr] + [f"{v:.5f}" for v in ch]
                           for t, fr, ch in self.buf_corr))
                files["bvh_corr_csv"] = f"{base}_bvh_corr.csv"
                raw_text = self.bvh_text(frames)
                if raw_text:
                    (folder / f"{base}_raw.bvh").write_text(raw_text, encoding="utf-8")
                    files["bvh_raw"] = f"{base}_raw.bvh"
        if calc:
            n = len(calc[-1][2])
            calc_cols = kinematics.calc_column_names(bones, n)
            write_csv(folder / f"{base}_calc.csv", ["t", "t_rel", "frame"] + calc_cols,
                      ([f"{t:.6f}", f"{t - t_first:.6f}", fr] + [f"{v:.6g}" for v in ch] for t, fr, ch in calc))
            files["calc_csv"] = f"{base}_calc.csv"
        write_csv(folder / f"{base}_events.csv", ["t", "t_rel", "type", "n"],
                  ([f"{e['t']:.6f}", f"{e['t'] - t_first:.6f}", e["type"], e["n"]] for e in self.events))
        files["events_csv"] = f"{base}_events.csv"

        # --- Para la IA: sentadilla normalizada a 101 puntos ---------------
        norm = {"points": N_POINTS, "rotation_unwrapped": True,
                "method": "inicio/fin por altura de la cadera; interpolación lineal en el tiempo real"}
        seg = segment_squat(frames) if frames else None
        if seg:
            i0, i1, _ = seg
            part = [f for f in frames[i0:i1 + 1] if len(f[2]) == n_ch]
            ts = [f[0] for f in part]
            series = []
            for k in range(n_ch):
                v = [f[2][k] for f in part]
                series.append(unwrap_deg(v) if "rotation" in cols[k] else v)
            # Posiciones / ángulos
            tq, rows = resample(ts, series, ts[0], ts[-1])
            pct = [k * 100 // (N_POINTS - 1) for k in range(N_POINTS)]
            t_s = [t - ts[0] for t in tq]
            write_csv(folder / f"{base}_norm101.csv", ["pct", "t_s"] + cols,
                      ([p, f"{t:.4f}"] + [f"{v:.5f}" for v in r] for p, t, r in zip(pct, t_s, rows)))
            files["norm101_csv"] = f"{base}_norm101.csv"
            # Velocidades (derivada en el tiempo real, luego normalizada igual)
            vel = [derivative(ts, smooth(s)) for s in series]
            _, vrows = resample(ts, vel, ts[0], ts[-1])
            write_csv(folder / f"{base}_vel101.csv", ["pct", "t_s"] + [f"d_{c}" for c in cols],
                      ([p, f"{t:.4f}"] + [f"{v:.4f}" for v in r] for p, t, r in zip(pct, t_s, vrows)))
            files["vel101_csv"] = f"{base}_vel101.csv"
            norm.update(start_t_rel=round(ts[0] - t_first, 3), end_t_rel=round(ts[-1] - t_first, 3),
                        squat_duration_s=round(ts[-1] - ts[0], 3), source_frames=len(part),
                        mean_speed_pct_per_s=round(100.0 / (ts[-1] - ts[0]), 2) if ts[-1] > ts[0] else None)
            # Calculation Data en la misma ventana
            if calc:
                n = len(calc[-1][2])
                cpart = [c for c in calc if ts[0] - 0.1 <= c[0] <= ts[-1] + 0.1 and len(c[2]) == n]
                if len(cpart) >= 2:
                    _, crows = resample([c[0] for c in cpart], [[c[2][k] for c in cpart] for k in range(n)],
                                        max(ts[0], cpart[0][0]), min(ts[-1], cpart[-1][0]))
                    write_csv(folder / f"{base}_calc_norm101.csv", ["pct"] + kinematics.calc_column_names(bones, n),
                              ([p] + [f"{v:.6g}" for v in r] for p, r in zip(pct, crows)))
                    files["calc_norm101_csv"] = f"{base}_calc_norm101.csv"
        else:
            norm["error"] = "No se detectó inicio y fin de la sentadilla; no se generaron los archivos de 101 puntos."
            warnings.append(norm["error"])

        # --- Ángulos anatómicos (kinematics.py): por frame y normalizados a 101 puntos ----------
        kin = getattr(self, "kin", None)
        if kin and kin.get("columns") and frames:
            try:
                ts_rel = [f[0] - t_first for f in frames]
                files.update(kinematics.write_outputs(folder, base, ts_rel, kin, seg[:2] if seg else None))
            except Exception as e:  # noqa: BLE001
                warnings.append(f"No se pudieron escribir los ángulos anatómicos: {e}")

        if keep and label is None:
            warnings.append(UNRATED_WARNING)
        stamp = datetime.now().isoformat(timespec="seconds")
        raters = [{**d, "when": "en_vivo", "rated_at": stamp} for d in raters]

        meta = {
            "schema": SCHEMA,
            "middleware_version": VERSION,
            "status": "guardada" if keep else "descartada",
            "subject": info["subject"], "condition": info["condition"],
            "condition_label": CONDITION_LABELS.get(info["condition"]),
            "trial": info["trial"] if keep else None,
            "subject_rep": (sum(1 for x in (self.out / info["subject"]).glob(f"{info['subject']}_*.json")
                                if x != folder / f"{base}.json") + 1) if keep else None,
            "started_at": datetime.fromtimestamp(self.t_start).isoformat(timespec="seconds"),
            "t_start": self.t_start, "t_stop": self.t_stop,
            "operator": info["operator"], "arms_position": info["arms"],
            "participant": info["participant"],
            "session": info["session"],
            "label": label,
            "label_name": LABELS.get(label),
            "label_rule": "promedio de los puntajes 0-3, redondeado al entero más cercano (empates suben)",
            "label_mean": label_mean,
            "label_detail": raters,
            "notes": notes,
            "quality": {k: v for k, v in q.items() if k not in ("warnings", "kinematics")},
            "warnings": warnings,
            "normalization": norm,
            "bvh": {"channels": n_ch, "reference_channels": n_ref,
                    "column_source": "middleware /skeleton" if sk else "genérico (ch_000...)",
                    "rotation_order": "YXZ (verificar en Axis Neuron)",
                    "units": "posición cm, rotación grados (Euler, relativo al hueso padre); "
                             "velocidades en cm/s y grados/s"},
            "kinematics": ({**kin["summary"], "warnings": kin["warnings"]} if kin and kin.get("columns") else None),
            "kinematics_raw": ({**self.kin_raw["summary"], "warnings": self.kin_raw["warnings"]}
                               if getattr(self, "kin_raw", None) and self.kin_raw.get("columns") else None),
            "camera_calibration": (camcalib.summary_for_meta(self.camcal["report"], self.camcal["applied_at"])
                                   if self.buf_corr and self.camcal else None),
            "files": files,
            "source": "mediapipe" if self.pose else "axis_neuron",
            "camera_source": ({**self.pose.info(), "model": "MediaPipe Pose Landmarker (full)",
                               "converter": "pose_bvh.py (puntos 3D -> esqueleto BVH de Axis Neuron)"}
                              if self.pose else None),
            "sources": ({"bvh": "cámara (MediaPipe)", "calc": None, "middleware_http": None} if self.pose else
                        {"bvh": self.args.bvh_endpoint, "calc": self.args.calc_endpoint or None,
                         "middleware_http": self.args.middleware_http}),
        }
        p = folder / f"{base}.json"
        p.write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")

        return p

    # ---- tomas guardadas ------------------------------------------------- #
    def saved_trials(self, include_discarded=False):
        out = []
        if not self.out.exists():
            return out
        for p in sorted(self.out.glob("*/*.json")):
            if p.name == "sujeto.json":
                continue
            discarded = p.parent.name == "_descartadas"
            if discarded and not include_discarded:
                continue
            try:
                m = json.loads(p.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if m.get("schema", "").split("/")[:2] != ["biometric", "trial"]:
                continue
            f = m.get("files", {})
            rel = lambda name: f"{p.parent.name}/{name}" if name else None  # noqa: E731
            out.append({
                "id": f"{p.parent.name}/{p.stem}", "name": p.stem, "discarded": discarded,
                "subject": m.get("subject"), "condition": m.get("condition"), "trial": m.get("trial"),
                "subject_rep": m.get("subject_rep"),
                "label": m.get("label"), "label_name": m.get("label_name"), "label_mean": m.get("label_mean"),
                "n_raters": len(m.get("label_detail") or []),
                "rated": m.get("label") is not None,
                "label_timing": label_timing(m.get("label_detail")),
                "rater_scores": ";".join(str(d.get("score")) for d in (m.get("label_detail") or [])),
                "squat_duration_s": (m.get("normalization") or {}).get("squat_duration_s"),
                "fps_measured": (m.get("quality") or {}).get("fps_measured"),
                "dropped_pct": (m.get("quality") or {}).get("dropped_pct"),
                "hip_depth_cm": (m.get("quality") or {}).get("hip_depth_cm"),
                "squat_start_s": (m.get("quality") or {}).get("squat_start_s"),
                "squat_end_s": (m.get("quality") or {}).get("squat_end_s"),
                "arms_position": m.get("arms_position"), "started_at": m.get("started_at"),
                **{f"p_{k}": (m.get("participant") or {}).get(k) for k in P_INDEX + ["bmi"]},
                **{k: (m.get("session") or {}).get(k) for k in
                   ("footwear", "external_load_kg", "stance", "pain_now")},
                "notes": m.get("notes"), "label_detail": m.get("label_detail"),
                "bvh": rel(f.get("bvh")), "norm101_csv": rel(f.get("norm101_csv")),
                "vel101_csv": rel(f.get("vel101_csv")), "calc_norm101_csv": rel(f.get("calc_norm101_csv")),
                "angles101_csv": rel(f.get("angles101_csv")),
                "knee_heading_corr_R": ((m.get("kinematics") or {}).get("Right") or {}).get("shank_heading_corr_deg"),
                "knee_heading_corr_L": ((m.get("kinematics") or {}).get("Left") or {}).get("shank_heading_corr_deg"),
                "kin_warnings": len((m.get("kinematics") or {}).get("warnings") or []),
                "camera_corrected": "sí" if m.get("camera_calibration") else "no",
                "source": m.get("source") or "axis_neuron",
            })
        return out

    # ---- calificación posterior (tomas ya guardadas) ---------------------- #
    def _trial_json(self, tid):
        tid = str(tid or "").strip()
        p = self.resolve_file(tid + ".json") if tid else None
        if not p or p.name == "sujeto.json" or p.parent.parent != self.out:
            raise ValueError("No se encontró esa toma.")
        if p.parent.name == "_descartadas":
            raise ValueError("Las tomas descartadas no se califican.")
        return p

    def rate(self, form):
        """Agrega o cambia puntajes de una toma ya guardada y recalcula la etiqueta.

        - Un fisio que ya había calificado (mismo nombre) queda con su puntaje nuevo.
        - remove: nombres cuyos puntajes se quitan.
        - Todo cambio queda en label_history (quién, cuándo, etiqueta antes y después)."""
        p = self._trial_json(form.get("id"))
        new = parse_raters(form.get("raters") or [])[2]
        remove = {str(n).strip().lower() for n in (form.get("remove") or []) if str(n).strip()}
        note = str(form.get("notes") or "").strip()[:2000]
        if not new and not remove and not note:
            raise ValueError("No hay puntajes nuevos para guardar.")
        now = datetime.now().isoformat(timespec="seconds")
        with self.lock:
            m = json.loads(p.read_text(encoding="utf-8"))
            old = [{**d, "when": d.get("when", "en_vivo")} for d in (m.get("label_detail") or [])]
            renamed = {d["name"].lower() for d in new}
            kept = [d for d in old if d["name"].lower() not in renamed | remove]
            detail = kept + [{**d, "when": "diferida", "rated_at": now} for d in new]
            label, mean = label_of(detail)
            before = m.get("label")
            m.update(label=label, label_name=LABELS.get(label), label_mean=mean, label_detail=detail)
            m.setdefault("label_history", []).append({
                "at": now, "set": [{"name": d["name"], "score": d["score"], "source": d["source"]} for d in new],
                "removed": sorted(d["name"] for d in old if d["name"].lower() in remove and d["name"].lower() not in renamed),
                "label_before": before, "label_after": label})
            if note:
                m.setdefault("rating_notes", []).append({"at": now, "text": note})
            ws = [w for w in (m.get("warnings") or []) if w not in (UNRATED_WARNING, "Se guardó sin etiqueta.")]
            if label is None:
                ws.append(UNRATED_WARNING)
            m["warnings"] = ws
            tmp = p.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(m, indent=2, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, p)
        self.rebuild_index()
        return {"id": form.get("id"), "label": label, "label_name": LABELS.get(label, "sin calificar"),
                "label_mean": mean, "n_raters": len(detail), "label_before": before}

    def rate_open(self, form):
        """Publica una toma guardada en la votación remota (vote.py), con un título neutro si se pide."""
        p = self._trial_json(form.get("id"))
        if self.state != "idle":
            raise ValueError("Hay una toma en curso: termínala antes de abrir la votación de una toma guardada.")
        m = json.loads(p.read_text(encoding="utf-8"))
        bvh = (m.get("files") or {}).get("bvh")
        text = (p.parent / bvh).read_text(encoding="utf-8") if bvh and (p.parent / bvh).is_file() else ""
        small = bvh_downsample(text) if text else ""
        if not small:
            raise ValueError("Esta toma no tiene reproducción (.bvh) para mostrar a los fisios.")
        q = m.get("quality") or {}
        title = str(form.get("title") or p.stem)[:120]
        # id opaco: en el modo ciego el celular no debe poder ver el nombre (que incluye la condición)
        poll_id = "g-" + hashlib.sha1(f"{form.get('id')}|{time.time()}".encode()).hexdigest()[:10]
        self.lib_poll = str(form.get("id"))
        self.votes.open(poll_id, title, small, [q.get("squat_start_s"), q.get("squat_end_s")])
        return {"id": self.lib_poll, "poll": poll_id}

    def rate_close(self):
        if self.lib_poll:
            self.lib_poll = None
            self.votes.close()
        return {"ok": True}

    def rebuild_index(self):
        """dataset_index.csv: una fila por sentadilla guardada. Es lo que se le da a la IA."""
        rows = [[t.get(c) if t.get(c) is not None else "" for c in INDEX_COLS] for t in self.saved_trials()]
        write_csv(self.out / "dataset_index.csv", INDEX_COLS, rows)

    def resolve_file(self, rel):
        """Ruta segura dentro de la carpeta de salida (evita ../)."""
        p = (self.out / unquote(rel)).resolve()
        if self.out not in p.parents or not p.is_file():
            return None
        return p

    def status(self, streams):
        with self.lock:
            st = {"state": self.state, "conditions": CONDITIONS, "out": str(self.out),
                  "labels": LABELS, "streams": {s.name: s.live() for s in streams},
                  "last_saved": self.last_saved, "camcal": self.camcal_status(), "lib_poll": self.lib_poll}
            if self.state == "recording":
                st["recording"] = {**self.info, "elapsed_s": round(time.monotonic() - self.mono_start, 1),
                                   "n_frames": len(self.buf["bvh"]),
                                   "n_sync": sum(1 for e in self.events if e["type"] == "sync")}
            if self.state == "review" and self.review:
                st["review"] = {**self.info, **self.review}
            return st


# --------------------------------------------------------------------------- #
# Servidor HTTP
# --------------------------------------------------------------------------- #
HTML = Path(__file__).with_name("app.html")


def make_handler(rec, streams, viewer_url):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, body, ctype, code=200):
            b = body.encode() if isinstance(body, str) else body
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(b)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(b)

        def _json(self, obj, code=200):
            self._send(json.dumps(obj, ensure_ascii=False), "application/json; charset=utf-8", code)

        def do_GET(self):
            path = self.path.split("?")[0]
            if path == "/":
                page = HTML.read_text(encoding="utf-8") if HTML.exists() else "<p>Falta app.html</p>"
                page = page.replace("{{SOURCE}}", "camara" if rec.pose else "axis")
                self._send(page.replace("{{VIEWER_URL}}", viewer_url), "text/html; charset=utf-8")
            elif path == "/api/status":
                self._json(rec.status(streams))
            elif path == "/api/current.bvh":
                text = rec.current_bvh()
                if text:
                    self._send(text, "text/plain; charset=utf-8")
                else:
                    self._json({"error": "no hay una toma en revisión con jerarquía"}, 404)
            elif path.startswith("/vendor/"):
                self.send_vendor(path)
            elif path in ("/logo.js", "/player.js", "/camara.js", "/pose_cam.js"):
                f = Path(__file__).with_name(path[1:])
                self._send(f.read_bytes(), "text/javascript; charset=utf-8")
            elif path == "/api/remote":
                self._json(rec.votes.status())
            elif path == "/api/schema":
                self._json({"version": VERSION, "source": "camara" if rec.pose else "axis",
                            "participant": PARTICIPANT_FIELDS, "footwear": FOOTWEAR, "stance": STANCE,
                            "conditions": CONDITIONS, "condition_labels": CONDITION_LABELS, "labels": LABELS})
            elif path == "/api/participants":
                self._json({"participants": rec.participants()})
            elif path == "/api/hierarchy":
                h = rec.live_hierarchy()
                if h:
                    self._send(h, "text/plain; charset=utf-8")
                else:
                    self._json({"error": "sin jerarquía todavía"}, 404)
            elif path == "/api/stream":
                self.stream_live()
            elif path == "/api/progress":
                q = dict(x.split("=", 1) for x in self.path.partition("?")[2].split("&") if "=" in x)
                self._json(rec.progress(unquote(q.get("subject", ""))))
            elif path == "/api/trials":
                self._json({"trials": rec.saved_trials(include_discarded="all=1" in self.path)})
            elif path.startswith("/files/"):
                p = rec.resolve_file(path[len("/files/"):])
                if p:
                    self._send(p.read_bytes(), "text/plain; charset=utf-8")
                else:
                    self._json({"error": "archivo no encontrado"}, 404)
            else:
                self._json({"error": "no encontrado"}, 404)

        def send_vendor(self, path):
            """Archivos de MediaPipe descargados para trabajar sin internet (biometric/vendor/...)."""
            base = (Path(__file__).parent / "vendor").resolve()
            f = (base / unquote(path[len("/vendor/"):])).resolve()
            if base not in f.parents or not f.is_file():
                self._json({"error": "no encontrado"}, 404)
                return
            ctype = {".mjs": "text/javascript", ".js": "text/javascript", ".wasm": "application/wasm",
                     ".task": "application/octet-stream", ".json": "application/json"}.get(f.suffix, "application/octet-stream")
            self._send(f.read_bytes(), ctype)

        def stream_live(self):
            """Server-Sent Events: el último frame del traje a ~30 Hz, para el visor en vivo.
            Con la calibración de cámara activa se envía corregido (?raw=1 = tal como llega)."""
            raw = "raw=1" in self.path
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            last = None
            try:
                while True:
                    m = rec.latest
                    if m is not None and m is not last:
                        last = m
                        ch = m.get("channels", [])
                        if not raw and rec.camcal:
                            try:
                                ch = rec.correct(ch)
                            except Exception:  # noqa: BLE001
                                pass
                        self.wfile.write(b"data: " + json.dumps({"frame": m.get("frame"), "channels": ch,
                                         "corrected": bool(rec.camcal) and not raw}).encode() + b"\n\n")
                        self.wfile.flush()
                    time.sleep(1 / 30)
            except (BrokenPipeError, ConnectionResetError, OSError):
                return

        def do_POST(self):
            n = int(self.headers.get("Content-Length") or 0)
            try:
                form = json.loads(self.rfile.read(n) or b"{}")
            except ValueError:
                form = {}
            try:
                if self.path == "/api/pose":
                    if not rec.pose:
                        raise ValueError("Esta app no está en modo cámara (--fuente camara).")
                    self._json({"ok": True, "n": rec.pose.ingest(form)})
                elif self.path == "/api/start":
                    if not streams[0].live()["receiving"]:
                        raise ValueError("No están llegando datos de la cámara. Enciéndela y ponte de cuerpo completo."
                                         if rec.pose else
                                         "No están llegando datos del traje. Revisa Axis Neuron y el middleware.")
                    self._json({"ok": True, "info": rec.start(form)})
                elif self.path == "/api/participant":
                    self._json({"ok": True, "participant": rec.save_participant(form)})
                elif self.path == "/api/mark":
                    self._json({"ok": True, "n": rec.mark(form.get("type", "sync"))})
                elif self.path == "/api/stop":
                    self._json({"ok": True, "review": rec.stop()})
                elif self.path == "/api/save":
                    self._json({"ok": True, "saved": rec.finish(True, form)})
                elif self.path == "/api/discard":
                    self._json({"ok": True, "saved": rec.finish(False, form)})
                elif self.path == "/api/cancel":
                    rec.cancel()
                    self._json({"ok": True})
                elif self.path == "/api/rate":
                    self._json({"ok": True, "rated": rec.rate(form)})
                elif self.path == "/api/rate/open":
                    self._json({"ok": True, **rec.rate_open(form)})
                elif self.path == "/api/rate/close":
                    self._json(rec.rate_close())
                elif self.path == "/api/camcal/fit":
                    if rec.state == "recording":
                        raise ValueError("Termina la toma antes de calibrar con la cámara.")
                    self._json({"ok": True, "report": rec.camcal_fit(form)})
                elif self.path == "/api/camcal/apply":
                    self._json({"ok": True, "camcal": rec.camcal_apply()})
                elif self.path == "/api/camcal/clear":
                    self._json({"ok": True, "camcal": rec.camcal_clear()})
                else:
                    self._json({"error": "no encontrado"}, 404)
            except ValueError as e:
                self._json({"ok": False, "error": str(e)}, 400)
            except OSError as e:
                self._json({"ok": False, "error": f"Error escribiendo archivos: {e}"}, 500)

    return H


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--bvh-endpoint", default="tcp://127.0.0.1:5556", help="PUB del middleware (topic bvh)")
    ap.add_argument("--calc-endpoint", default="", help="PUB con Calculation Data (topic bvh), opcional")
    ap.add_argument("--middleware-http", default="http://127.0.0.1:8080", help="HTTP del middleware")
    ap.add_argument("--viewer-url", default="", help="visor en vivo (por defecto el del middleware)")
    ap.add_argument("--out", default="BioMetric-Squat", help="carpeta de salida")
    ap.add_argument("--vote-admin", default="http://127.0.0.1:8096",
                    help="administración local de vote.py (votación remota); vacío = desactivada")
    ap.add_argument("--min-correct", type=int, default=10, help=argparse.SUPPRESS)   # ya no se usa
    ap.add_argument("--fuente", choices=("axis", "camara"), default="axis",
                    help="axis = traje Perception Neuron (middleware); camara = solo cámara (MediaPipe)")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8090)
    args = ap.parse_args()

    rec = Recorder(args)
    stop = threading.Event()
    if args.fuente == "camara":
        rec.pose = PoseStream("bvh", rec.on_frame)
        streams = [rec.pose]
    else:
        streams = [Stream("bvh", args.bvh_endpoint, b"bvh", rec.on_frame)]
    if args.calc_endpoint and args.fuente == "axis":
        streams.append(Stream("calc", args.calc_endpoint, b"bvh", rec.on_frame))
    for s in streams:
        threading.Thread(target=s.run, args=(stop,), daemon=True).start()

    srv = ThreadingHTTPServer((args.host, args.port),
                              make_handler(rec, streams, args.viewer_url or args.middleware_http))
    srv.daemon_threads = True
    modo = "SOLO CÁMARA (MediaPipe)" if rec.pose else "traje (Axis Neuron)"
    print(f"[biometric] {VERSION} · fuente: {modo}")
    print(f"[biometric] abre http://{args.host}:{args.port}   (salida: {rec.out})")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        srv.shutdown()


if __name__ == "__main__":
    main()
