#!/usr/bin/env python3
"""
Diagnóstico: ¿está llegando algo de Axis Neuron?

Escucha en los ClientPort de Axis Neuron (7002 BVH, 7004 Advanced BVH,
7008 Action, 7010 y 7012 por si Calculation usa alguno de esos) durante 20 s
y muestra qué llega, a qué puerto, desde dónde y de qué tamaño.
Cada 2 s también "toca la puerta" de los ServerPort (7001, 7003, 7005, 7007),
por si Axis Neuron solo envía cuando un cliente le escribe primero.

Uso (con el middleware CERRADO, porque usa el mismo puerto 7002):
    py biometric\\diagnostico_udp.py
"""
import select
import socket
import struct
import time

LISTEN = [7002, 7004, 7006, 7008, 7010, 7012]
SERVERS = [7001, 7003, 7005, 7007]
SECONDS = 20


def main():
    socks = {}
    for port in LISTEN:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.bind(("0.0.0.0", port))
            s.setblocking(False)
            socks[s] = port
            print(f"[ok]   escuchando en el puerto {port}")
        except OSError as e:
            print(f"[--]   no se pudo abrir el puerto {port}: {e}  (¿lo usa otro programa?)")
    if not socks:
        print("No se pudo abrir ningún puerto. ¿Está abierto el middleware? Ciérralo con Ctrl+C.")
        return

    print(f"\nEsperando datos durante {SECONDS} s... (mueve el traje)\n")
    stats = {}
    t_end = time.time() + SECONDS
    last_knock = 0.0
    while time.time() < t_end:
        if time.time() - last_knock > 2:
            for s in socks:
                for sp in SERVERS:
                    try:
                        s.sendto(b"hola", ("127.0.0.1", sp))
                    except OSError:
                        pass
            last_knock = time.time()
        ready, _, _ = select.select(list(socks), [], [], 0.2)
        for s in ready:
            try:
                data, addr = s.recvfrom(65535)
            except OSError:
                continue
            port = socks[s]
            st = stats.setdefault(port, {"n": 0, "sizes": set(), "from": set(), "first": data})
            st["n"] += 1
            st["sizes"].add(len(data))
            st["from"].add(f"{addr[0]}:{addr[1]}")
            if st["n"] == 1:
                head = data[:2]
                kind = "binario Axis Neuron (0xDDFF)" if len(data) >= 2 and struct.unpack("<H", head)[0] == 0xDDFF \
                    else "texto" if data[:20].decode("ascii", "ignore").strip()[:1].lstrip("-").isdigit() \
                    else "desconocido"
                print(f"[DATO] puerto {port}: primer paquete de {len(data)} bytes desde {addr[0]}:{addr[1]} -> {kind}")
                print(f"       primeros bytes: {data[:24].hex(' ')}")

    print("\n================ RESUMEN ================")
    if not stats:
        print("No llegó NINGÚN paquete a ningún puerto.")
        print("-> Axis Neuron no está enviando. Revisa que el traje esté capturando (avatar moviéndose),")
        print("   dale OK en Settings, y prueba cerrar y abrir Axis Neuron para que aplique Broadcasting.")
    for port, st in sorted(stats.items()):
        print(f"Puerto {port}: {st['n']} paquetes (~{st['n'] / SECONDS:.0f} por segundo), "
              f"tamaños {sorted(st['sizes'])[:5]}, desde {', '.join(sorted(st['from']))}")
    for s in socks:
        s.close()


if __name__ == "__main__":
    main()
