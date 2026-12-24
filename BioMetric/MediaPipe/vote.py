#!/usr/bin/env python3
"""
BioMetric — votación remota de fisioterapeutas (programa APARTE del grabador).

Los fisios que participan de forma virtual abren una página en el celular, escriben
su nombre y el PIN de la sesión, ven la sentadilla en 3D y votan 0–3. El grabador
(app.py) abre y cierra cada votación y lee los votos; si este programa no está
corriendo o falla, la grabación sigue funcionando igual.

Dos puertos:
  * 8095  página pública para los celulares (la que se comparte por internet)
  * 8096  administración, SOLO desde este computador (127.0.0.1): la usa app.py

Acceso desde fuera del laboratorio: si encuentra cloudflared.exe (en esta carpeta o
en el PATH), abre un túnel gratuito de Cloudflare y muestra un enlace https público.
Sin cloudflared solo funciona con celulares conectados a la misma red Wi-Fi.

Uso:
    python biometric/vote.py              (o doble clic en votacion_remota.bat)
"""
import argparse
import csv
import json
import random
import re
import shutil
import socket
import subprocess
import threading
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
MAX_VOTERS = 60
NAME_RE = re.compile(r"^[\w .,'()\-áéíóúüñÁÉÍÓÚÜÑ]{1,40}$")
TOKEN_RE = re.compile(r"^[A-Za-z0-9]{8,40}$")


class Votes:
    def __init__(self, pin, log_path):
        self.pin = pin
        self.lock = threading.Lock()
        self.poll = None            # {"id", "title", "bvh", "seg", "open", "opened_at"}
        self.votes = {}             # token -> {"name", "score", "t"}
        self.public_url = None
        self.log_path = log_path

    def open(self, d):
        with self.lock:
            self.poll = {"id": str(d.get("id", ""))[:80], "title": str(d.get("title", ""))[:120],
                         "bvh": d.get("bvh") or "", "seg": d.get("seg"), "open": True,
                         "opened_at": time.time()}
            self.votes = {}
        print(f"[voto] abierta: {self.poll['title']}")

    def close(self, d):
        with self.lock:
            if not self.poll or (d.get("id") and d.get("id") != self.poll["id"]):
                return []
            self.poll["open"] = False
            votes = [dict(v) for v in self.votes.values()]
            poll = dict(self.poll)
        self._log(poll, votes)
        print(f"[voto] cerrada: {poll['title']} · {len(votes)} voto(s)")
        return votes

    def _log(self, poll, votes):
        """Registro de respaldo de todos los votos remotos (por si algo falla en el grabador)."""
        if not self.log_path:
            return
        try:
            new = not self.log_path.exists()
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
            with open(self.log_path, "a", newline="", encoding="utf-8") as f:
                w = csv.writer(f)
                if new:
                    w.writerow(["cerrada", "toma", "nombre", "puntaje", "hora_voto"])
                stamp = datetime.now().isoformat(timespec="seconds")
                for v in votes:
                    w.writerow([stamp, poll["id"], v["name"], v["score"],
                                datetime.fromtimestamp(v["t"]).isoformat(timespec="seconds")])
        except OSError as e:
            print(f"[voto] no se pudo escribir el registro: {e}")

    def vote(self, d):
        if str(d.get("pin", "")).strip() != self.pin:
            raise ValueError("PIN incorrecto.")
        name = " ".join(str(d.get("name", "")).split())
        if not NAME_RE.match(name):
            raise ValueError("Escribe un nombre válido (máximo 40 caracteres).")
        token = str(d.get("token", ""))
        if not TOKEN_RE.match(token):
            raise ValueError("Recarga la página e intenta de nuevo.")
        score = str(d.get("score", ""))
        if score not in ("0", "1", "2", "3"):
            raise ValueError("El puntaje debe ser 0, 1, 2 o 3.")
        with self.lock:
            if not self.poll or not self.poll["open"]:
                raise ValueError("No hay una sentadilla abierta para votar.")
            if str(d.get("poll", "")) != self.poll["id"]:
                raise ValueError("Esta sentadilla ya se cerró; recarga para ver la actual.")
            others = {v["name"].lower() for t, v in self.votes.items() if t != token}
            if name.lower() in others:
                raise ValueError("Ese nombre ya votó desde otro celular. Usa otro (p. ej. agrega tu apellido).")
            if token not in self.votes and len(self.votes) >= MAX_VOTERS:
                raise ValueError("Se alcanzó el máximo de votantes.")
            self.votes[token] = {"name": name, "score": int(score), "t": time.time()}
        return {"name": name, "score": int(score)}

    def public_poll(self, token=None):
        with self.lock:
            if not self.poll:
                return {"id": None, "open": False}
            mine = self.votes.get(token) if token else None
            return {"id": self.poll["id"], "title": self.poll["title"], "open": self.poll["open"],
                    "seg": self.poll["seg"], "has_bvh": bool(self.poll["bvh"]), "n_votes": len(self.votes),
                    "my_vote": mine["score"] if mine else None}

    def admin_info(self, lan_urls):
        with self.lock:
            poll = {k: v for k, v in (self.poll or {}).items() if k != "bvh"} or None
            votes = [{"name": v["name"], "score": v["score"]} for v in self.votes.values()]
        return {"pin": self.pin, "public_url": self.public_url, "lan_urls": lan_urls, "poll": poll,
                "votes": sorted(votes, key=lambda v: v["name"].lower())}


def lan_addresses(port):
    ips = set()
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))          # no envía nada: solo elige la interfaz de salida
        ips.add(s.getsockname()[0])
        s.close()
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ips.add(info[4][0])
    except OSError:
        pass
    return [f"http://{ip}:{port}" for ip in sorted(ips) if not ip.startswith("127.")]


def start_tunnel(votes, port):
    exe = HERE / "cloudflared.exe"
    exe = str(exe) if exe.exists() else shutil.which("cloudflared")
    if not exe:
        print("[túnel] no se encontró cloudflared: solo funcionará en la misma red Wi-Fi.")
        return None
    print("[túnel] abriendo túnel de Cloudflare…")
    proc = subprocess.Popen([exe, "tunnel", "--no-autoupdate", "--url", f"http://127.0.0.1:{port}"],
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)

    def read():
        for line in proc.stdout:
            m = re.search(r"https://[a-z0-9-]+\.trycloudflare\.com", line)
            if m and not votes.public_url:
                votes.public_url = m.group(0)
                print(f"\n[túnel] ENLACE PARA LOS FISIOS: {votes.public_url}\n")
    threading.Thread(target=read, daemon=True).start()
    return proc


def make_public(votes):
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
            path, _, query = self.path.partition("?")
            if path == "/":
                self._send((HERE / "vote.html").read_bytes(), "text/html; charset=utf-8")
            elif path in ("/logo.js", "/player.js"):
                self._send((HERE / path[1:]).read_bytes(), "text/javascript; charset=utf-8")
            elif path == "/api/poll":
                token = dict(p.split("=", 1) for p in query.split("&") if "=" in p).get("token")
                self._json(votes.public_poll(token))
            elif path == "/api/poll.bvh":
                with votes.lock:
                    bvh = votes.poll["bvh"] if votes.poll and votes.poll["open"] else ""
                if bvh:
                    self._send(bvh, "text/plain; charset=utf-8")
                else:
                    self._json({"error": "sin sentadilla abierta"}, 404)
            else:
                self._json({"error": "no encontrado"}, 404)

        def do_POST(self):
            n = min(int(self.headers.get("Content-Length") or 0), 10_000)
            try:
                d = json.loads(self.rfile.read(n) or b"{}")
            except ValueError:
                d = {}
            if self.path != "/api/vote":
                self._json({"error": "no encontrado"}, 404)
                return
            try:
                self._json({"ok": True, "vote": votes.vote(d)})
            except ValueError as e:
                self._json({"ok": False, "error": str(e)}, 400)
    return H


def make_admin(votes, lan):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _json(self, obj, code=200):
            b = json.dumps(obj, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)

        def _local_only(self):
            if self.client_address[0] != "127.0.0.1":
                self._json({"error": "solo local"}, 403)
                return False
            return True

        def do_GET(self):
            if not self._local_only():
                return
            if self.path == "/admin/info":
                self._json(votes.admin_info(lan))
            else:
                self._json({"error": "no encontrado"}, 404)

        def do_POST(self):
            if not self._local_only():
                return
            n = int(self.headers.get("Content-Length") or 0)
            try:
                d = json.loads(self.rfile.read(n) or b"{}")
            except ValueError:
                d = {}
            if self.path == "/admin/open":
                votes.open(d)
                self._json({"ok": True})
            elif self.path == "/admin/close":
                self._json({"ok": True, "votes": votes.close(d)})
            else:
                self._json({"error": "no encontrado"}, 404)
    return H


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=8095, help="página pública para los celulares")
    ap.add_argument("--admin-port", type=int, default=8096, help="administración local (app.py)")
    ap.add_argument("--pin", default="", help="PIN fijo (por defecto, uno aleatorio de 4 dígitos)")
    ap.add_argument("--no-tunnel", action="store_true", help="no abrir el túnel de Cloudflare")
    ap.add_argument("--log", default=str(HERE.parent.parent / "BioMetric-Squat" / "votos_remotos.csv"),
                    help="registro de respaldo de los votos")
    args = ap.parse_args()

    pin = args.pin or f"{random.randint(0, 9999):04d}"
    votes = Votes(pin, Path(args.log) if args.log else None)
    lan = lan_addresses(args.port)

    pub = ThreadingHTTPServer(("0.0.0.0", args.port), make_public(votes))
    adm = ThreadingHTTPServer(("127.0.0.1", args.admin_port), make_admin(votes, lan))
    for srv in (pub, adm):
        srv.daemon_threads = True
        threading.Thread(target=srv.serve_forever, daemon=True).start()

    print("=" * 60)
    print(f"  VOTACIÓN REMOTA BioMetric      PIN: {pin}")
    for u in lan:
        print(f"  Misma red Wi-Fi: {u}")
    print("=" * 60)
    tunnel = None if args.no_tunnel else start_tunnel(votes, args.port)
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        if tunnel:
            tunnel.terminate()
        pub.shutdown()
        adm.shutdown()


if __name__ == "__main__":
    main()
