#!/usr/bin/env python3
"""
Prueba de integración SIN el traje: simulador -> main.py -> app.py -> STOP -> avisos.

Levanta todo en puertos de prueba (no choca con Axis Neuron ni con el piloto), graba tres
sentadillas simuladas y revisa que el chequeo de calibración responda como debe:

  1. Sentadilla normal ...................... sin avisos de calibración
  2. --error-rumbo 45 (lo del 7 nov) ......... aviso de rumbo en la rodilla izquierda
  3. --valgo 15 (valgo real de cadera) ....... sin aviso de rumbo (no es un error del traje)
  4. Guardar sin calificar y calificar después en «Tomas guardadas» (etiqueta, reemplazo,
     quitar un puntaje, historial, índice y votación remota de una toma guardada)

No guarda nada en BioMetric-Squat: usa una carpeta temporal que borra al final.

Uso:  py biometric\\prueba_integracion.py      (o doble clic en prueba_integracion.bat)
"""
import json
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
PY = sys.executable
UDP, ZMQ, MW_HTTP, APP = 7020, 5566, 8085, 8099
BASE = f"http://127.0.0.1:{APP}"


def post(path, payload=None, timeout=30):
    req = urllib.request.Request(BASE + path, data=json.dumps(payload or {}).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        return json.load(e)


def start_sim(extra):
    p = subprocess.Popen([PY, str(HERE / "simulate_axis.py"), "--port", str(UDP)] + extra,
                         stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT,
                         text=True, cwd=str(ROOT))
    time.sleep(1.5)
    return p


def get(path):
    with urllib.request.urlopen(BASE + path, timeout=30) as r:
        return json.load(r)


def one_squat(sim, keep=False):
    for _ in range(40):                          # esperar a que el grabador reciba datos
        r = post("/api/start", {"subject": "PRUEBA", "condition": "CORRECTA",
                                "footwear": "", "stance": "", "operator": "prueba"})
        if r.get("ok"):
            break
        time.sleep(0.5)
    else:
        raise RuntimeError(f"No se pudo iniciar la grabación: {r.get('error')}")
    time.sleep(1.0)
    sim.stdin.write("\n")
    sim.stdin.flush()
    time.sleep(5.5)                              # la sentadilla simulada dura 2,5–4 s
    review = post("/api/stop")["review"]
    if keep:
        post("/api/save", {"raters": [], "notes": "prueba: sin fisios"})
    else:
        post("/api/cancel")
    return review


def deferred_rating(out):
    """4. Toma guardada sin puntajes que se califica después."""
    tr = get("/api/trials")["trials"]
    t = tr[-1]
    checks = [("queda sin calificar", t["label"] is None and not t["rated"])]
    r1 = post("/api/rate", {"id": t["id"], "raters": [{"name": "Fisio A", "score": "0"},
                                                     {"name": "Fisio B", "score": "1"}]})["rated"]
    checks.append(("A=0, B=1 -> promedio 0,5 -> etiqueta 1", r1["label"] == 1 and r1["n_raters"] == 2))
    r2 = post("/api/rate", {"id": t["id"], "raters": [{"name": "fisio b", "score": "0"}]})["rated"]
    checks.append(("B vuelve a calificar 0 (mismo nombre) -> se reemplaza -> etiqueta 0", r2["label"] == 0 and r2["n_raters"] == 2))
    r3 = post("/api/rate", {"id": t["id"], "remove": ["Fisio A"],
                            "raters": [{"name": "📱 Remota", "score": "3", "source": "remota"}]})["rated"]
    checks.append(("se quita A y llega un voto remoto 3 -> (0+3)/2 = 1,5 -> etiqueta 2", r3["label"] == 2 and r3["n_raters"] == 2))
    m = json.loads((out / (t["id"] + ".json")).read_text(encoding="utf-8"))
    checks.append(("historial con 3 cambios y aviso «sin calificar» quitado",
                   len(m.get("label_history", [])) == 3 and not any("sin calificar" in w for w in m.get("warnings", []))))
    checks.append(("cada puntaje dice cuándo se dio", all(d.get("when") == "diferida" and d.get("rated_at") for d in m["label_detail"])))
    idx = (out / "dataset_index.csv").read_text(encoding="utf-8").splitlines()
    head, row = idx[0].split(","), idx[-1].split(",")
    checks.append(("dataset_index.csv actualizado (label 2, label_timing diferida)",
                   row[head.index("label")] == "2" and row[head.index("label_timing")] == "diferida"))
    bad = post("/api/rate", {"id": "PRUEBA/../../x", "raters": [{"name": "X", "score": "0"}]})
    checks.append(("rechaza una toma inexistente", bad.get("ok") is False))
    op = post("/api/rate/open", {"id": t["id"], "title": "Sentadilla 1 de 1"})
    checks.append(("publica la toma guardada en la votación remota (id opaco)",
                   op.get("ok") is True and op.get("poll", "").startswith("g-") and "PRUEBA" not in op.get("poll", "")))
    st = get("/api/status")
    checks.append(("el estado informa la votación abierta", st.get("lib_poll") == t["id"]))
    post("/api/rate/close")
    checks.append(("y se cierra", get("/api/status").get("lib_poll") is None))
    for name, ok in checks:
        print(f"   {'OK   ' if ok else 'FALLA'} {name}")
    return all(ok for _n, ok in checks)


def main():
    out = Path(tempfile.mkdtemp(prefix="biometric_prueba_"))
    (out / "PRUEBA").mkdir()
    (out / "PRUEBA" / "sujeto.json").write_text(json.dumps(
        {"id": "PRUEBA", "consent": "Sí", "sex": "Masculino", "age_years": 25, "height_cm": 174,
         "weight_kg": 70, "upper_leg_cm": 42, "lower_leg_cm": 42, "foot_cm": 26}), encoding="utf-8")
    procs = []
    results = []
    try:
        procs.append(subprocess.Popen([PY, "main.py", "--udp-port", str(UDP), "--zmq-bind", f"tcp://*:{ZMQ}",
                                       "--http-port", str(MW_HTTP)], cwd=str(ROOT),
                                      stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT))
        time.sleep(1.5)
        procs.append(subprocess.Popen([PY, str(HERE / "app.py"), "--out", str(out),
                                       "--bvh-endpoint", f"tcp://127.0.0.1:{ZMQ}",
                                       "--middleware-http", f"http://127.0.0.1:{MW_HTTP}",
                                       "--port", str(APP), "--vote-admin", "http://127.0.0.1:9"],
                                      cwd=str(ROOT), stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT))
        time.sleep(2.0)
        for name, extra, want_heading in (("1. Sentadilla normal", [], False),
                                          ("2. Error de rumbo 45° (lo del 7 nov)", ["--error-rumbo", "45"], True),
                                          ("3. Valgo real de cadera 15°", ["--valgo", "15"], False)):
            sim = start_sim(extra)
            try:
                rv = one_squat(sim)
            finally:
                sim.kill()
            warns = rv.get("warnings") or []
            heading = [w for w in warns if "rumbo" in w]
            kin = rv.get("kinematics") or {}
            ok = (bool(heading) == want_heading) and rv.get("squats_detected") == 1 and bool(kin)
            results.append(ok)
            print(f"\n{name}: {'OK' if ok else 'FALLA'}")
            print(f"   fps {rv.get('fps_measured')} | sentadillas detectadas {rv.get('squats_detected')} | "
                  f"cadera bajó {rv.get('hip_depth_cm')} cm")
            for side in ("Right", "Left"):
                sm = kin.get(side) or {}
                b = sm.get("bottom") or {}
                print(f"   {side:5s}: rodilla {b.get('knee_flex')}°, varo {b.get('knee_var')}° -> corregido "
                      f"{b.get('knee_var_corr')}°, corrección de rumbo {sm.get('shank_heading_corr_deg')}°, "
                      f"cadera abd {b.get('hip_abd')}°")
            for w in warns:
                print("   ! " + w)
        sim = start_sim([])
        try:
            one_squat(sim, keep=True)
        finally:
            sim.kill()
        print("\n4. Guardar sin calificar y calificar después:")
        ok4 = deferred_rating(out)
        results.append(ok4)
        print(f"   -> {'OK' if ok4 else 'FALLA'}")
    finally:
        for p in procs:
            p.kill()
        time.sleep(0.5)
        shutil.rmtree(out, ignore_errors=True)
    print("\nRESULTADO:", "TODO OK" if results and all(results) else "HAY FALLAS (revisa arriba)")
    return 0 if results and all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
