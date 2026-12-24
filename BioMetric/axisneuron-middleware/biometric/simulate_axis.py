#!/usr/bin/env python3
"""
Simulador de Axis Neuron: envía por UDP el mismo stream BVH binario que Axis Neuron
(cabecera de 64 bytes, tokens 0xDDFF ... 0xEEFF, luego floats), con un esqueleto de
59 huesos haciendo sentadillas.

Sirve para probar main.py + app.py SIN el traje.

    python biometric/simulate_axis.py                 # de pie; cada Enter = UNA sentadilla
    python biometric/simulate_axis.py --auto          # sentadillas seguidas, sin parar
    python biometric/simulate_axis.py --calc-port 7003  # además, un stream "calc" de prueba
    python biometric/simulate_axis.py --drop 0.02     # simula 2 % de paquetes perdidos

No necesita librerías externas.
"""
import argparse
import math
import random
import socket
import struct
import threading
import time

SQUAT_S = 3.0   # duración de una sentadilla simulada

HEADER_FMT = "<H4BHBBI32sIIIIH"  # mismo formato que main.py (64 bytes)
N_BONES = 59


def _bone_offsets():
    """Offsets (cm) de los 59 huesos del esqueleto de main.py, en el orden de Axis Neuron."""
    import os
    import sys
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
    from main import build_default_hierarchy, parse_hierarchy
    return [j["offset"] for j in parse_hierarchy(build_default_hierarchy(True)) if not j["end"]]


OFFSETS = _bone_offsets()
import kinematics as kin  # noqa: E402  (mismo directorio)

SIM = {"valgo": 0.0, "error_rumbo": 0.0}   # se llenan con --valgo y --error-rumbo

# Índices en el orden DFS del esqueleto dummy de main.py
HIPS, R_UPLEG, R_LEG, R_FOOT, L_UPLEG, L_LEG, L_FOOT, SPINE = 0, 1, 2, 3, 4, 5, 6, 7


def header(count, with_disp, with_ref, frame_idx, token=0xDDFF):
    name = b"Simulado".ljust(32, b"\0")
    return struct.pack(HEADER_FMT, token, 1, 0, 0, 0, count, with_disp, with_ref, 0,
                       name, frame_idx, 0, 0, 0, 0xEEFF)


def squat_phase(t, period=3.0, pause=1.0):
    """0 = de pie, 1 = fondo. Coseno suave + pausa de pie entre repeticiones."""
    c = t % (period + pause)
    if c > period:
        return 0.0
    return 0.5 - 0.5 * math.cos(2 * math.pi * c / period)


def bvh_frame(s, with_disp, with_ref):
    """s = fase de la sentadilla: 0 de pie, 1 en el fondo."""
    noise = lambda a=0.3: random.uniform(-a, a)
    # Con displacement: 6 canales por hueso (354). Sin: 6 en la raíz + 3 por hueso (180).
    ch = [0.0] * (N_BONES * 6 if with_disp else 6 + (N_BONES - 1) * 3)
    if with_disp:
        # Como Axis Neuron: la posición de cada hueso es su traslación local completa
        # (= largo del segmento), no un desplazamiento sumado al OFFSET.
        for b, off in enumerate(OFFSETS):
            ch[b * 6:b * 6 + 3] = off

    def rot_idx(bone):  # índice del canal Yrotation de ese hueso (orden Y X Z)
        if with_disp:
            return bone * 6 + 3
        return 3 if bone == 0 else 6 + (bone - 1) * 3

    # Hips: altura absoluta (~100 cm de pie) y baja ~40 cm
    base = OFFSETS[0][1] if with_disp else 0.0
    ch[0], ch[1], ch[2] = noise(), base - 40.0 * s + noise(), noise()
    # Flexión de tobillo y tronco (rotación X)
    for bone, amp in ((R_FOOT, -25), (L_FOOT, -25), (SPINE, 35)):
        ch[rot_idx(bone) + 1] = amp * s + noise()
    # Piernas: se arman con ángulos anatómicos (flexión, abd/aducción, rotación) y se pasan a los
    # canales YXZ del BVH, igual que los entrega Axis Neuron.
    for upleg, leg, sign in ((R_UPLEG, R_LEG, 1), (L_UPLEG, L_LEG, -1)):
        # VALGO: aducción + rotación interna de cadera (así se ve el valgo dinámico en la sentadilla)
        T = kin.jcs_matrix(-95 * s + noise(), sign * SIM["valgo"] * s, sign * 0.6 * SIM["valgo"] * s)
        K = kin.jcs_matrix(110 * s + noise(), noise(), noise())
        if sign == -1 and SIM["error_rumbo"]:
            # Error de rumbo de la canilla izquierda que aparece al flexionar (lo que se vio el 7 nov)
            S = kin._rot_world_y(SIM["error_rumbo"] * s, kin.mul(T, K))
            K = kin.mul(kin.tr(T), S)
        for bone, R in ((upleg, T), (leg, K)):
            y, x, z = kin.decompose_yxz(R)
            ch[rot_idx(bone):rot_idx(bone) + 3] = [y, x, z]
    ref = [0.0, 0.0, 0.0, 0.0, 0.0, 0.0] if with_ref else []
    return ref + ch


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=7002, help="puerto UDP del stream BVH (ClientPort de Axis Neuron)")
    ap.add_argument("--calc-port", type=int, default=0, help="si >0, envía también un stream calc")
    ap.add_argument("--fps", type=float, default=120.0, help="el traje del laboratorio transmite a 120 Hz")
    ap.add_argument("--no-disp", action="store_true", help="sin displacement (180 canales)")
    ap.add_argument("--ref", action="store_true", help="con bloque de referencia (+6 canales)")
    ap.add_argument("--drop", type=float, default=0.0, help="fracción de paquetes a descartar")
    ap.add_argument("--auto", action="store_true", help="sentadillas continuas en lugar de una por Enter")
    ap.add_argument("--valgo", type=float, default=0.0,
                    help="grados de aducción de cadera en el fondo (simula una sentadilla con valgo)")
    ap.add_argument("--error-rumbo", type=float, default=0.0,
                    help="grados de error de rumbo de la canilla izquierda en el fondo (simula el problema "
                         "del 7 nov; el grabador debe avisar si pasa de 15)")
    args = ap.parse_args()
    SIM["valgo"], SIM["error_rumbo"] = args.valgo, args.error_rumbo

    with_disp = not args.no_disp
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    t0 = time.monotonic()
    frame = 0
    print(f"[sim] enviando a {args.host}:{args.port} a {args.fps:.0f} Hz "
          f"({'con' if with_disp else 'sin'} displacement). Ctrl+C para parar.")

    squat_start = [None]   # momento en que empezó la sentadilla manual en curso
    squat_dur = [SQUAT_S]  # cada sentadilla dura distinto (2.5-4 s), como personas distintas
    if not args.auto:
        def wait_enter():
            while True:
                try:
                    input()
                except EOFError:
                    return
                if squat_start[0] is None:
                    squat_dur[0] = random.uniform(2.5, 4.0)
                    squat_start[0] = time.monotonic()
                    print(f"[sim] sentadilla en curso ({squat_dur[0]:.1f} s)...")
        threading.Thread(target=wait_enter, daemon=True).start()
        print("[sim] El muñeco está de pie. Presiona ENTER en esta ventana para hacer UNA sentadilla.")

    try:
        while True:
            t = time.monotonic() - t0
            if args.auto:
                s = squat_phase(t, SQUAT_S, 1.0)
            elif squat_start[0] is not None:
                e = time.monotonic() - squat_start[0]
                if e >= squat_dur[0]:
                    squat_start[0], s = None, 0.0
                    print("[sim] de pie otra vez. Ya puedes dar STOP.")
                else:
                    s = 0.5 - 0.5 * math.cos(2 * math.pi * e / squat_dur[0])
            else:
                s = 0.0
            if random.random() >= args.drop:
                ch = bvh_frame(s, with_disp, args.ref)
                pkt = header(len(ch), int(with_disp), int(args.ref), frame) + struct.pack(f"<{len(ch)}f", *ch)
                sock.sendto(pkt, (args.host, args.port))
                if args.calc_port:
                    # Como el traje real: token 0x88FF y 946 floats (59 huesos x 16 + 2)
                    calc = [random.gauss(0, 1) for _ in range(946)]
                    pkt = header(len(calc), 0, 0, frame, token=0x88FF) + struct.pack(f"<{len(calc)}f", *calc)
                    sock.sendto(pkt, (args.host, args.calc_port))
            frame += 1
            nxt = t0 + frame / args.fps
            time.sleep(max(0.0, nxt - time.monotonic()))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
