/* =====================================================================
 *  BioMetric — versión SOLO CÁMARA: captura con MediaPipe Pose
 *
 *  Reemplaza al traje: MediaPipe detecta 33 puntos del cuerpo en el navegador y este módulo los manda
 *  al grabador (POST /api/pose, en lotes cada ~100 ms). app.py los convierte con pose_bvh.py al mismo
 *  esqueleto BVH de Axis Neuron (354 canales), así que la vista en vivo, la detección de la sentadilla,
 *  los ángulos, la normalización a 101 puntos y la calificación funcionan igual que con el traje.
 *
 *  MediaPipe se carga de internet (jsDelivr + Google) o, si se corrió descargar_mediapipe.bat,
 *  desde vendor/mediapipe (sin internet).
 *
 *  Para pruebas sin cámara: window.BM_FAKE_POSE = (t) => ({landmarks:[...], worldLandmarks:[...]})
 * ===================================================================== */
(function () {
  const MP_VER = "0.10.14";
  const CDN = `https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@${MP_VER}`;
  const MODEL_URL = "https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_full/float16/1/pose_landmarker_full.task";
  const LOCAL = "/vendor/mediapipe";
  const SEND_MS = 100;
  const BONES = [[11, 12], [11, 13], [13, 15], [12, 14], [14, 16], [11, 23], [12, 24], [23, 24], [23, 25], [25, 27],
                 [27, 29], [29, 31], [27, 31], [24, 26], [26, 28], [28, 30], [30, 32], [28, 32], [7, 8]];
  const KEY = [11, 12, 23, 24, 25, 26, 27, 28];       // hombros, caderas, rodillas, tobillos
  const FEET = [29, 30, 31, 32];                       // talones y puntas

  const CSS = `
  .posecam{border:1px solid var(--line);border-radius:12px;padding:10px 12px;margin-bottom:14px;background:var(--panel)}
  .posecam .row{display:flex;gap:8px;align-items:center;flex-wrap:wrap}
  .posecam .pcv{position:relative;background:#000;border-radius:10px;overflow:hidden;margin:8px 0;aspect-ratio:16/9;display:flex;align-items:center;justify-content:center}
  .posecam canvas{width:100%;height:100%;object-fit:contain;display:block}
  .posecam .say{position:absolute;left:0;right:0;bottom:0;padding:8px 12px;background:linear-gradient(transparent,#000c);color:#fff;font-size:14px;font-weight:700;text-align:center}
  .posecam .cst{font-size:12px;font-weight:700;border-radius:999px;padding:2px 9px;background:var(--bad-bg);color:var(--rec)}
  .posecam .cst.on{background:var(--ok-bg);color:var(--accent)}
  .posecam .chk{display:grid;grid-template-columns:1fr 1fr;gap:2px 10px;font-size:12.5px}
  .posecam .chk span::before{content:"○ ";color:var(--muted)} .posecam .chk span.y::before{content:"● ";color:var(--accent)}
  .posecam .meta{font-size:12px;color:var(--muted);margin-top:4px}
  .posecam select{width:auto;max-width:220px}
  .posecam .err{font-size:12.5px;color:var(--rec);margin-top:4px}`;

  const $ = id => document.getElementById(id);
  const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  let landmarker = null, delegate = "", stream = null, video = null, cv = null, ctx = null, loop = false, lastTs = -1;
  let queue = [], recent = [], sending = false, srv = null, sentOk = 0, sendErr = "", nDet = 0, tDet0 = 0, detFps = 0;

  function mount(host) {
    if (!host || $("pc-cv")) return;
    const st = document.createElement("style"); st.textContent = CSS; document.head.appendChild(st);
    host.classList.add("posecam");
    host.innerHTML = `
      <div class="row"><b>📷 Cámara (MediaPipe)</b><span class="cst" id="pc-state">apagada</span><span style="flex:1"></span>
        <select id="pc-dev" title="Cámara"><option value="">(cámara predeterminada)</option></select>
        <button class="btn small" id="pc-on">Encender cámara</button></div>
      <div class="pcv"><canvas id="pc-cv" width="960" height="540"></canvas><div class="say" id="pc-say">Enciende la cámara</div></div>
      <div class="chk" id="pc-chk"></div>
      <div class="meta" id="pc-meta"></div>
      <div class="err" id="pc-err"></div>`;
    cv = $("pc-cv"); ctx = cv.getContext("2d");
    video = document.createElement("video"); video.muted = true; video.playsInline = true;
    $("pc-on").onclick = () => (loop ? stopCam() : start()).catch(err);
    $("pc-dev").onchange = () => { try { localStorage.setItem("bm_pose_dev", $("pc-dev").value); } catch (e) {} if (loop) start().catch(err); };
    document.addEventListener("visibilitychange", () => { if (document.hidden && loop) say("Ventana oculta: la cámara se detiene. Deja esta ventana visible mientras grabas."); });
    setInterval(flush, SEND_MS);
    checks();
    // Si ya se dio permiso antes, la cámara se enciende sola
    let auto = false; try { auto = localStorage.getItem("bm_pose_auto") === "1"; } catch (e) {}
    if (auto || window.BM_FAKE_POSE) start().catch(err);
  }

  function say(t) { if ($("pc-say")) $("pc-say").textContent = t || ""; }
  function err(e) { if ($("pc-err")) $("pc-err").textContent = e ? (e.message || String(e)) : ""; }

  async function loadModel() {
    if (landmarker || window.BM_FAKE_POSE) return;
    say("Cargando MediaPipe…");
    let base = CDN, model = MODEL_URL;
    try { const r = await fetch(LOCAL + "/version.txt", { cache: "no-store" }); if (r.ok) { base = LOCAL; model = LOCAL + "/pose_landmarker_full.task"; } } catch (e) {}
    let mod;
    try { mod = await import(base + "/vision_bundle.mjs"); }
    catch (e) { throw new Error("No se pudo cargar MediaPipe. Revisa la conexión a internet o corre descargar_mediapipe.bat una vez."); }
    const files = await mod.FilesetResolver.forVisionTasks(base + "/wasm");
    let last = null;
    for (const d of ["GPU", "CPU"]) {
      try {
        landmarker = await mod.PoseLandmarker.createFromOptions(files, {
          baseOptions: { modelAssetPath: model, delegate: d }, runningMode: "VIDEO", numPoses: 1,
          minPoseDetectionConfidence: 0.5, minPosePresenceConfidence: 0.5, minTrackingConfidence: 0.5 });
        delegate = d; return;
      } catch (e) { last = e; }
    }
    throw new Error("MediaPipe no pudo iniciar: " + (last && last.message));
  }

  async function listCams() {
    try {
      const devs = (await navigator.mediaDevices.enumerateDevices()).filter(d => d.kind === "videoinput");
      const sel = $("pc-dev"); let cur = sel.value; try { cur = cur || localStorage.getItem("bm_pose_dev") || ""; } catch (e) {}
      sel.innerHTML = `<option value="">(cámara predeterminada)</option>` + devs.map((d, i) => `<option value="${esc(d.deviceId)}">${esc(d.label || "Cámara " + (i + 1))}</option>`).join("");
      if ([...sel.options].some(o => o.value === cur)) sel.value = cur;
    } catch (e) {}
  }

  async function start() {
    err();
    await loadModel();
    if (!window.BM_FAKE_POSE) {
      if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) throw new Error("Este navegador no permite usar la cámara (abre la app en http://127.0.0.1:8091).");
      if (stream) stream.getTracks().forEach(t => t.stop());
      let dev = $("pc-dev").value; try { dev = dev || localStorage.getItem("bm_pose_dev") || ""; } catch (e) {}
      try {
        stream = await navigator.mediaDevices.getUserMedia({ audio: false,
          video: { deviceId: dev ? { exact: dev } : undefined, width: { ideal: 1280 }, height: { ideal: 720 }, frameRate: { ideal: 30 } } });
      } catch (e) {
        if (dev) stream = await navigator.mediaDevices.getUserMedia({ audio: false, video: { width: { ideal: 1280 }, height: { ideal: 720 }, frameRate: { ideal: 30 } } });
        else throw e;
      }
      video.srcObject = stream; await video.play();
      listCams();
    }
    try { localStorage.setItem("bm_pose_auto", "1"); } catch (e) {}
    $("pc-on").textContent = "Apagar cámara";
    say("Colócate frente a la cámara, de cuerpo completo");
    nDet = 0; tDet0 = performance.now();
    if (!loop) { loop = true; requestAnimationFrame(frame); }
  }

  async function stopCam() {
    loop = false; recent = []; queue = [];
    $("pc-on").textContent = "Encender cámara";
    if (stream) { stream.getTracks().forEach(t => t.stop()); stream = null; }
    try { localStorage.setItem("bm_pose_auto", "0"); } catch (e) {}
    ctx.fillStyle = "#000"; ctx.fillRect(0, 0, cv.width, cv.height);
    say("Cámara apagada"); checks();
  }

  function frame() {
    if (!loop) return;
    let lm = null, wl = null;
    const now = performance.now();
    if (window.BM_FAKE_POSE) {
      const r = window.BM_FAKE_POSE(Date.now() / 1000);
      lm = r && r.landmarks; wl = r && r.worldLandmarks;
      ctx.fillStyle = "#111"; ctx.fillRect(0, 0, cv.width, cv.height);
    } else if (video.readyState >= 2 && now > lastTs) {
      lastTs = now;
      if (cv.width !== video.videoWidth && video.videoWidth) { cv.width = video.videoWidth; cv.height = video.videoHeight; }
      ctx.save(); ctx.translate(cv.width, 0); ctx.scale(-1, 1); ctx.drawImage(video, 0, 0, cv.width, cv.height); ctx.restore();
      try { const r = landmarker.detectForVideo(video, now); lm = r.landmarks && r.landmarks[0]; wl = r.worldLandmarks && r.worldLandmarks[0]; } catch (e) {}
    } else { requestAnimationFrame(frame); return; }
    // Hora del cuadro en el reloj del PC (el grabador usa el mismo reloj para PLAY y STOP)
    const t = (performance.timeOrigin + now) / 1000;
    nDet++;
    if (now - tDet0 > 1000) { detFps = nDet * 1000 / (now - tDet0); nDet = 0; tDet0 = now; }
    if (lm && wl) {
      draw(lm);
      const vis = lm.map(p => (p.visibility ?? 1));
      recent.push({ t, ok: KEY.every(i => vis[i] > 0.5), feet: FEET.every(i => vis[i] > 0.5) });
      queue.push({ t: +t.toFixed(4), w: wl.map(p => [+p.x.toFixed(4), +p.y.toFixed(4), +p.z.toFixed(4)]), v: vis.map(x => +x.toFixed(2)) });
      if (queue.length > 300) queue.splice(0, queue.length - 300);
    } else recent.push({ t, ok: false });
    recent = recent.filter(r => t - r.t < 1.5);
    requestAnimationFrame(frame);
  }

  async function flush() {
    checks();
    if (sending || !queue.length) return;
    const frames = queue; queue = [];
    sending = true;
    try {
      const r = await fetch("/api/pose", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ frames, client: { w: cv.width, h: cv.height, fps: +detFps.toFixed(1), delegate: delegate || (window.BM_FAKE_POSE ? "simulada" : "") } }) });
      const j = await r.json(); if (!r.ok || j.ok === false) throw new Error(j.error || "HTTP " + r.status);
      sentOk = Date.now(); sendErr = "";
    } catch (e) { sendErr = "No se pudieron enviar los puntos al grabador: " + (e.message || e); }
    finally { sending = false; }
  }

  function draw(lm) {
    const W = cv.width, H = cv.height, X = p => (1 - p.x) * W, Y = p => p.y * H;   // imagen en espejo
    ctx.lineWidth = Math.max(3, W / 300); ctx.strokeStyle = "#7DC245"; ctx.fillStyle = "#ffffff";
    for (const [a, b] of BONES) { if ((lm[a].visibility ?? 1) < 0.5 || (lm[b].visibility ?? 1) < 0.5) continue;
      ctx.beginPath(); ctx.moveTo(X(lm[a]), Y(lm[a])); ctx.lineTo(X(lm[b]), Y(lm[b])); ctx.stroke(); }
    for (const i of KEY.concat(FEET)) { const p = lm[i]; if ((p.visibility ?? 1) < 0.5) continue; ctx.beginPath(); ctx.arc(X(p), Y(p), Math.max(4, W / 220), 0, 7); ctx.fill(); }
  }

  function checks() {
    if (!$("pc-chk")) return;
    const now = Date.now() / 1000, rec = loop ? recent.filter(r => now - r.t < 1.5) : [];
    const seen = rec.length > 3 && rec.filter(r => r.ok).length / rec.length > 0.6;
    const feet = rec.length > 3 && rec.filter(r => r.feet).length / rec.length > 0.6;
    const c = (srv || {}).camera || {};
    const calib = (c.bones_ready || 0) >= 9 && (c.level_deg !== undefined);
    const items = [[loop && (landmarker || window.BM_FAKE_POSE), "Cámara encendida"], [seen, "Cuerpo completo visible"],
                   [feet, "Pies visibles (talón y punta)"], [srv && srv.receiving, "Grabador recibiendo"],
                   [calib, "Huesos medidos (quieto de pie unos segundos)"], [loop && detFps >= 20, `Cuadros/s ≥ 20 (ahora ${detFps.toFixed(0)})`]];
    $("pc-chk").innerHTML = items.map(([ok, t]) => `<span class="${ok ? "y" : ""}">${esc(t)}</span>`).join("");
    const ok = loop && seen && srv && srv.receiving;
    $("pc-state").textContent = !loop ? "apagada" : ok ? "transmitiendo" : "sin cuerpo completo";
    $("pc-state").className = "cst" + (ok ? " on" : "");
    if (loop && !document.hidden) say(!seen ? "Aléjate o ajusta la cámara: deben verse de la cabeza a los pies" : !feet ? "Que se vean los pies completos (talón y punta)" : "");
    $("pc-meta").textContent = srv && srv.receiving ? `Profundidad ×${c.k_depth} · nivelación de la cámara ${c.level_deg}° · esqueleto de ${c.height_cm} cm` +
      ` · retardo de la vista ${c.delay_s} s${c.frozen ? " · fijo durante la toma" : ""}${delegate ? " · MediaPipe " + delegate : ""}` : "";
    err(sendErr);
  }

  window.BMPose = {
    mount,
    status(s) { srv = s || null; },
    get running() { return loop; },
  };
})();
