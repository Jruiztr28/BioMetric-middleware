/* =====================================================================
 *  BioMetric — calibración con cámara (MediaPipe Pose como patrón)
 *
 *  Después de calibrar en Axis Neuron, la persona hace una rutina de hasta 11 ejercicios frente a una
 *  cámara (cada uno: instrucción → cuenta regresiva de 5 s → 10 s grabando). El operador elige qué
 *  partes calibrar (cadera, tronco y cabeza, hombros, brazos, piernas, pies) y la rutina solo trae sus
 *  ejercicios. Hombros y brazos se ven desde varios ángulos y se corrige su dirección completa. MediaPipe
 *  detecta los puntos del cuerpo en el navegador; el grabador (app.py + camcalib.py) los
 *  compara con el traje y calcula cuánto está girado el rumbo de cada sensor. Al aplicarla,
 *  la vista en vivo, la reproducción y los ángulos de cada toma salen corregidos.
 *
 *  MediaPipe se carga de internet (jsDelivr + Google) o, si se corrió descargar_mediapipe.bat,
 *  desde biometric/vendor/mediapipe (sin internet).
 *
 *  Para pruebas sin cámara: window.BM_FAKE_POSE = (t) => ({landmarks:[...], worldLandmarks:[...]})
 * ===================================================================== */
(function () {
  const MP_VER = "0.10.14";
  const CDN = `https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@${MP_VER}`;
  const MODEL_URL = "https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_full/float16/1/pose_landmarker_full.task";
  const LOCAL = "/vendor/mediapipe";

  // Rutina (debe coincidir con prueba_camara.py): cada fase mueve segmentos distintos para que la
  // cámara pueda ver el rumbo de todos los sensores, y los momentos quietos con los pies apoyados
  // sirven de referencia para corregir los pies "quebrados".
  // Cada ejercicio: 1) se lee la instrucción (texto + voz), 2) cuenta regresiva de PREP_S s para
  // ponerse en posición y 3) se graba durante REC_S s. Solo se guardan los cuadros del paso 3.
  const PREP_S = 5, REC_S = 10, READ_S = 4;            // READ_S: tiempo aprox. de lectura (sin voz, fijo)
  const ROUTINE = [
    { id: "quieto", need: "base", t: "Quieto", txt: "De frente a la cámara, quédate quieto, de pie, con los pies paralelos apuntando al frente y los brazos relajados" },
    // Brazos y hombros desde varios ángulos: la persona gira (la cámara no se mueve). Lo que de frente
    // queda en la profundidad (lo que peor mide MediaPipe), girado o de lado queda en el plano de la imagen.
    { id: "t_frente", need: ["brazos", "hombros"], t: "T de frente", txt: "De frente a la cámara, abre los brazos en cruz, como una T, bien estirados a la altura de los hombros, y quédate quieto" },
    { id: "hombros_frente", need: ["hombros"], t: "Hombros arriba", txt: "En T, sube los hombros hacia las orejas y bájalos, despacio. Dos veces" },
    { id: "abd_frente", need: ["brazos"], t: "Brazos de lado", txt: "Baja los brazos pegados al cuerpo y súbelos por los lados hasta la T, despacio. Dos veces" },
    { id: "t_45_der", need: ["brazos", "hombros"], t: "T girado a la derecha", txt: "Gira todo el cuerpo, con los pies, hacia tu derecha hasta la marca de 45 grados, y haz la T" },
    { id: "lado_der", need: ["brazos", "hombros"], t: "De lado, derecha", txt: "Sigue girando hasta quedar de lado a la cámara. Brazos al frente; súbelos por encima de la cabeza, bájalos al frente y luego hasta los costados, despacio" },
    { id: "t_45_izq", need: ["brazos", "hombros"], t: "T girado a la izquierda", txt: "Ahora gira hacia tu izquierda hasta la marca de 45 grados a la izquierda, y haz la T" },
    { id: "lado_izq", need: ["brazos", "hombros"], t: "De lado, izquierda", txt: "Sigue girando hasta quedar de lado a la cámara por la izquierda. Brazos al frente; súbelos por encima de la cabeza, bájalos al frente y luego hasta los costados, despacio" },
    { id: "giro_tronco", need: ["tronco", "cadera"], t: "Giro del tronco", txt: "De frente a la cámara, cruza los brazos sobre el pecho. Con los pies paralelos y la cadera quieta, gira el tronco despacio hacia la derecha y luego hacia la izquierda. Dos veces" },
    { id: "rodilla_der", need: ["piernas"], t: "Rodilla derecha", txt: "De frente a la cámara, sube la rodilla derecha hasta la altura de la cadera y bájala. Hazlo dos veces, despacio" },
    { id: "rodilla_izq", need: ["piernas"], t: "Rodilla izquierda", txt: "Ahora sube la rodilla izquierda hasta la altura de la cadera y bájala. Dos veces, despacio" },
    { id: "pierna_der_lado", need: ["piernas"], t: "Pierna derecha al lado", txt: "Abre la pierna derecha hacia el lado, estirada, y vuelve. Dos veces" },
    { id: "pierna_izq_lado", need: ["piernas"], t: "Pierna izquierda al lado", txt: "Ahora abre la pierna izquierda hacia el lado, estirada, y vuelve. Dos veces" },
    { id: "pies_v", need: ["pies"], t: "Puntas afuera", txt: "De frente a la cámara, apoyado en los talones, gira las puntas de los pies hacia afuera y vuelve al frente. Dos veces" },
    { id: "sentadillas", need: "base", t: "Sentadillas", txt: "De frente a la cámara, brazos al frente y haz tres sentadillas lentas" },
    { id: "quieto_fin", need: "base", t: "Quieto final", txt: "Quédate quieto, de pie, con los pies paralelos al frente" },
  ];
  // Partes que el operador puede elegir (igual que PARTS de camcalib.py). Cada ejercicio sirve a unas
  // partes ("need"); los "base" se hacen siempre: quieto (referencia de los pies), sentadillas
  // (sincronizan la cámara con el traje y dan la escala de profundidad) y quieto final.
  const PARTS = [["cadera", "Cadera (pelvis)"], ["tronco", "Tronco y cabeza"], ["hombros", "Hombros (escápulas)"],
                 ["brazos", "Brazos y manos"], ["piernas", "Piernas (muslos y canillas)"], ["pies", "Pies"]];
  const STEP_S = READ_S + PREP_S + REC_S;               // ~19 s por ejercicio (depende de lo que tarde la voz)
  let parts = new Set(PARTS.map(p => p[0]));
  try { const v = JSON.parse(localStorage.getItem("bm_cam_parts") || "null"); if (Array.isArray(v) && v.length) parts = new Set(v); } catch (e) {}
  const steps = () => ROUTINE.filter(r => r.need === "base" || r.need.some(p => parts.has(p)));
  const allParts = () => PARTS.every(p => parts.has(p[0]));
  const durTxt = n => { const t = n * STEP_S; return t < 100 ? `unos ${Math.round(t / 10) * 10} s` : `unos ${(Math.round(t / 30) / 2).toString().replace(".", ",")} min`; };
  const BONES = [[11, 12], [11, 13], [13, 15], [12, 14], [14, 16], [11, 23], [12, 24], [23, 24], [23, 25], [25, 27],
                 [27, 29], [29, 31], [27, 31], [24, 26], [26, 28], [28, 30], [30, 32], [28, 32], [7, 8]];
  const KEY = [11, 12, 23, 24, 25, 26, 27, 28];       // hombros, caderas, rodillas, tobillos
  const FEET = [29, 30, 31, 32];                       // talones y puntas (para corregir los pies)
  const STATUS = { bien: ["Bien", "ok"], corregido: ["Corregido", "fix"], revisar: ["Revisar", "bad"], sin_datos: ["Sin datos", "na"],
                  no_sel: ["No elegido", "na"] };

  const CSS = `
  #cammodal{position:fixed;inset:0;z-index:70;background:#000c;display:flex;align-items:center;justify-content:center;padding:16px}
  #cammodal.hidden{display:none}
  #cammodal .cbox{background:var(--panel);color:var(--ink);border-radius:14px;width:min(1180px,100%);max-height:96vh;overflow:auto;display:grid;grid-template-columns:minmax(0,1.5fr) minmax(300px,1fr);gap:0}
  @media (max-width:900px){#cammodal .cbox{grid-template-columns:1fr}}
  #cammodal .cview{position:relative;background:#000;min-height:300px;display:flex;align-items:center;justify-content:center;border-radius:14px 0 0 14px;overflow:hidden}
  #cammodal canvas{width:100%;height:auto;display:block}
  #cammodal .say{position:absolute;left:0;right:0;bottom:0;padding:14px 18px;background:linear-gradient(transparent,#000d);color:#fff;font-size:22px;font-weight:700;text-align:center;text-wrap:balance}
  #cammodal .count{position:absolute;top:12px;right:16px;color:#fff;font-size:42px;font-weight:800;text-shadow:0 2px 8px #000}
  #cammodal .big{position:absolute;inset:0;display:flex;align-items:center;justify-content:center;color:#fff;font-size:min(24vh,190px);font-weight:800;text-shadow:0 4px 24px #000;pointer-events:none}
  #cammodal .tag{position:absolute;top:12px;left:16px;color:#fff;font-size:15px;font-weight:700;background:#000a;border-radius:999px;padding:5px 12px;display:none}
  #cammodal .tag.rec{background:#c62828}
  #cammodal .tag.rec::before{content:"● "}
  #cammodal .bar{position:absolute;left:0;top:0;height:5px;background:#7DC245;width:0}
  #cammodal .cside{padding:18px 20px;display:flex;flex-direction:column;gap:10px}
  #cammodal .cside h3{margin:0;font-size:17px}
  #cammodal .x{position:absolute;top:10px;right:14px;border:0;background:none;font-size:24px;cursor:pointer;color:var(--muted)}
  #cammodal ol{margin:0;padding-left:20px;font-size:13.5px}
  #cammodal .parts{border:1px solid var(--line);border-radius:10px;padding:8px 10px;margin-top:8px}
  #cammodal .parts .pl{display:grid;grid-template-columns:1fr 1fr;gap:2px 10px;margin:6px 0}
  #cammodal .parts label{flex-direction:row;align-items:center;gap:6px;font-size:13.5px;margin:0}
  #cammodal .parts input{width:auto}
  #cammodal .parts .hint{font-size:12.5px;color:var(--muted)}
  #cammodal tr.ns td{color:var(--muted)}
  #cammodal .chk{font-size:13.5px;display:flex;flex-direction:column;gap:4px}
  #cammodal .chk span::before{content:"○ ";color:var(--muted)} #cammodal .chk span.y::before{content:"● ";color:var(--accent)}
  #cammodal table{width:100%;border-collapse:collapse;font-size:13px}
  #cammodal th,#cammodal td{text-align:left;padding:5px 6px;border-bottom:1px solid var(--line)}
  #cammodal .st{font-size:11px;font-weight:700;padding:2px 7px;border-radius:999px;white-space:nowrap}
  #cammodal .st.ok{background:var(--ok-bg);color:var(--accent)} #cammodal .st.fix{background:#e3eefc;color:#1f5aa6}
  #cammodal .st.bad{background:var(--bad-bg);color:var(--rec)} #cammodal .st.na{background:var(--bg);color:var(--muted)}
  #cammodal .msg{font-size:13px;border-radius:8px;padding:8px 10px;background:var(--warn-bg);color:var(--warn)}
  #cammodal .ok{background:var(--ok-bg);color:var(--accent)}
  .camcard{border:1px dashed var(--line);border-radius:10px;padding:10px 12px;margin-bottom:14px}
  .camcard .row{display:flex;gap:8px;align-items:center;flex-wrap:wrap}
  .camcard .cst{font-size:12px;font-weight:700;border-radius:999px;padding:2px 9px;background:var(--bad-bg);color:var(--rec)}
  .camcard .cst.on{background:var(--ok-bg);color:var(--accent)}
  .camcard .hint{margin:6px 0 8px}
  .camcard label.inline{flex-direction:row;align-items:center;gap:6px}
  .camcard label.inline input{width:auto}`;

  const $ = id => document.getElementById(id);
  const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  let landmarker = null, stream = null, video = null, cv = null, ctx = null, loop = false, lastTs = -1;
  let collecting = null, phase = null, recent = [], lastLm = null, running = false, speak = true, onStatusChange = () => {};

  function ui() {
    if ($("cammodal")) return;
    const st = document.createElement("style"); st.textContent = CSS; document.head.appendChild(st);
    const m = document.createElement("div"); m.id = "cammodal"; m.className = "hidden";
    m.innerHTML = `
      <div class="cbox" style="position:relative">
        <div class="cview"><canvas id="cam-cv" width="1280" height="720"></canvas><div class="bar" id="cam-bar"></div>
          <div class="count" id="cam-count"></div><div class="big" id="cam-big"></div><div class="tag" id="cam-tag"></div><div class="say" id="cam-say">Enciende la cámara</div></div>
        <div class="cside">
          <button class="x" id="cam-x" title="Cerrar">×</button>
          <h3>Calibración con cámara</h3>
          <div id="cam-setup">
            <ol>
              <li>Calibra primero en Axis Neuron, en el mismo sitio donde se va a grabar.</li>
              <li>Cámara de frente a la persona, a la altura de la cadera, a unos 3 m: deben verse de la cabeza a los pies.</li>
              <li>Buena luz, fondo despejado y nadie más en el cuadro. Los pies deben verse completos (talón y punta).</li>
              <li>Hombros y brazos: la persona gira (de frente, 45° a cada lado y de lado). Marca en el piso con cinta 0°, 45° y 90° a cada lado.</li>
              <li>En cada ejercicio la app primero explica qué hacer, luego cuenta ${PREP_S} s para ponerse en posición y después graba ${REC_S} s.</li>
            </ol>
            <div class="parts">
              <div class="ph"><b>¿Qué calibrar?</b> <a href="#" id="cam-all">todo</a></div>
              <div class="pl">${PARTS.map(([k, t]) => `<label><input type="checkbox" data-part="${k}"> ${t}</label>`).join("")}</div>
              <div class="hint" id="cam-plan"></div>
            </div>
            <label style="margin-top:8px">Cámara<select id="cam-dev"><option value="">(predeterminada)</option></select></label>
            <div class="row" style="display:flex;gap:8px;margin-top:8px;flex-wrap:wrap">
              <button class="btn" id="cam-on">Encender cámara</button>
              <button class="btn primary" id="cam-go" disabled>Iniciar rutina</button>
            </div>
            <label style="flex-direction:row;align-items:center;gap:6px;margin-top:6px"><input type="checkbox" id="cam-voice" checked style="width:auto"> Decir las instrucciones en voz alta</label>
            <div class="chk" id="cam-chk"></div>
          </div>
          <div id="cam-res"></div>
          <div id="cam-err" class="msg" style="display:none"></div>
        </div>
      </div>`;
    document.body.appendChild(m);
    video = document.createElement("video"); video.playsInline = true; video.muted = true;
    cv = $("cam-cv"); ctx = cv.getContext("2d");
    $("cam-x").onclick = close;
    $("cam-on").onclick = () => start().catch(err);
    $("cam-go").onclick = () => routine().catch(err);
    $("cam-voice").onchange = e => { speak = e.target.checked; };
    $("cam-dev").onchange = () => { if (stream) start().catch(err); };
    m.querySelectorAll("[data-part]").forEach(cb => cb.onchange = () => {
      cb.checked ? parts.add(cb.dataset.part) : parts.delete(cb.dataset.part); plan(); });
    $("cam-all").onclick = e => { e.preventDefault(); parts = new Set(PARTS.map(p => p[0])); plan(); };
    plan();
  }

  // Rutina según las partes elegidas (texto, duración y botón)
  function plan() {
    if (!$("cam-plan")) return;
    try { localStorage.setItem("bm_cam_parts", JSON.stringify([...parts])); } catch (e) {}
    document.querySelectorAll("#cammodal [data-part]").forEach(cb => { cb.checked = parts.has(cb.dataset.part); });
    const S = steps();
    $("cam-plan").innerHTML = !parts.size ? "Elige al menos una parte."
      : `${allParts() ? "Rutina completa" : "Rutina parcial"}: ${S.length} ejercicios (${durTxt(S.length)}): ${S.map(r => r.t.toLowerCase()).join(" · ")}.` +
        (allParts() ? "" : " Las partes no marcadas no se corrigen: si ya había una corrección activa, la conservan.");
    $("cam-go").textContent = parts.size ? `Iniciar rutina (${durTxt(S.length)})` : "Iniciar rutina";
    checks();
  }

  function err(e) { const el = $("cam-err"); el.textContent = e ? (e.message || String(e)) : ""; el.style.display = e ? "block" : "none"; }
  // Muestra el texto y, si la voz está activa, lo lee. Devuelve una promesa que termina cuando la
  // voz acabó de leerlo (o de inmediato si no hay voz).
  function say(txt, voice) {
    $("cam-say").textContent = txt;
    return voice ? talk(txt) : Promise.resolve(false);
  }
  // Solo voz, sin cambiar el texto en pantalla. Termina cuando la voz acaba de hablar.
  // Chrome a veces NO avisa el final (onend) si el objeto de la frase se pierde de memoria, y antes eso
  // hacía esperar hasta 12 s después de la instrucción. Ahora: se guarda una referencia a la frase, se
  // vigila speechSynthesis.speaking cada 100 ms y hay un tope según el largo del texto.
  const utter = [];
  function talk(txt) {
    if (!(speak && window.speechSynthesis)) return Promise.resolve(false);
    return new Promise(res => {
      let done = false, started = false, iv = null;
      const t0 = Date.now(), maxMs = 2000 + 90 * txt.length;      // ~11 caracteres/s + margen
      const end = ok => { if (done) return; done = true; clearInterval(iv); res(ok); };
      try {
        speechSynthesis.cancel();
        const u = new SpeechSynthesisUtterance(txt); u.lang = "es-ES";
        u.onstart = () => { started = true; };
        u.onend = () => end(true); u.onerror = () => end(false);
        utter.length = 0; utter.push(u);                           // evita que Chrome la borre antes de tiempo
        speechSynthesis.speak(u);
        iv = setInterval(() => {
          const busy = speechSynthesis.speaking || speechSynthesis.pending;
          if (busy) started = true;
          if (started && !busy) end(true);                          // terminó aunque no llegó onend
          else if (!started && Date.now() - t0 > 1500) end(false);  // no hay voz disponible
          else if (Date.now() - t0 > maxMs) end(started);
        }, 100);
      } catch (e) { end(false); }
    });
  }
  function tag(txt, rec) { const el = $("cam-tag"); el.textContent = txt || ""; el.style.display = txt ? "block" : "none"; el.className = "tag" + (rec ? " rec" : ""); }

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
    for (const delegate of ["GPU", "CPU"]) {
      try {
        landmarker = await mod.PoseLandmarker.createFromOptions(files, {
          baseOptions: { modelAssetPath: model, delegate }, runningMode: "VIDEO", numPoses: 1,
          minPoseDetectionConfidence: 0.5, minPosePresenceConfidence: 0.5, minTrackingConfidence: 0.5 });
        return;
      } catch (e) { last = e; }
    }
    throw new Error("MediaPipe no pudo iniciar: " + (last && last.message));
  }

  async function listCams() {
    try {
      const devs = (await navigator.mediaDevices.enumerateDevices()).filter(d => d.kind === "videoinput");
      const sel = $("cam-dev"), cur = sel.value;
      sel.innerHTML = `<option value="">(predeterminada)</option>` + devs.map((d, i) => `<option value="${esc(d.deviceId)}">${esc(d.label || "Cámara " + (i + 1))}</option>`).join("");
      sel.value = cur;
    } catch (e) {}
  }

  async function start() {
    err();
    await loadModel();
    if (!window.BM_FAKE_POSE) {
      if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) throw new Error("Este navegador no permite usar la cámara (abre la app en http://127.0.0.1:8090).");
      if (stream) stream.getTracks().forEach(t => t.stop());
      const dev = $("cam-dev").value;
      stream = await navigator.mediaDevices.getUserMedia({ audio: false,
        video: { deviceId: dev ? { exact: dev } : undefined, width: { ideal: 1280 }, height: { ideal: 720 }, frameRate: { ideal: 30 } } });
      video.srcObject = stream; await video.play();
      listCams();
    }
    $("cam-on").textContent = "Reiniciar cámara";
    say("Colócate frente a la cámara, de cuerpo completo");
    if (!loop) { loop = true; requestAnimationFrame(frame); }
  }

  function stopCam() {
    loop = false; recent = [];
    if ($("cam-on")) $("cam-on").textContent = "Encender cámara";
    if (stream) { stream.getTracks().forEach(t => t.stop()); stream = null; }
  }

  function frame() {
    if (!loop) return;
    let lm = null, wl = null;
    const now = performance.now();
    if (window.BM_FAKE_POSE) {
      const r = window.BM_FAKE_POSE(Date.now() / 1000);
      lm = r && r.landmarks; wl = r && r.worldLandmarks;
      cv.width = 960; cv.height = 540; ctx.fillStyle = "#111"; ctx.fillRect(0, 0, cv.width, cv.height);
    } else if (video.readyState >= 2 && now > lastTs) {
      lastTs = now;
      if (cv.width !== video.videoWidth && video.videoWidth) { cv.width = video.videoWidth; cv.height = video.videoHeight; }
      ctx.save(); ctx.translate(cv.width, 0); ctx.scale(-1, 1); ctx.drawImage(video, 0, 0, cv.width, cv.height); ctx.restore();
      try { const r = landmarker.detectForVideo(video, now); lm = r.landmarks && r.landmarks[0]; wl = r.worldLandmarks && r.worldLandmarks[0]; } catch (e) {}
    }
    const t = Date.now() / 1000;
    if (lm && wl) {
      lastLm = lm;
      draw(lm);
      const vis = lm.map(p => (p.visibility ?? 1));
      recent.push({ t, ok: KEY.every(i => vis[i] > 0.5), feet: FEET.every(i => vis[i] > 0.5) });
      if (collecting) collecting.push({ t, w: wl.map(p => [+p.x.toFixed(4), +p.y.toFixed(4), +p.z.toFixed(4)]),
        v: vis.map(x => +x.toFixed(2)), hy: +((lm[23].y + lm[24].y) / 2).toFixed(4), ph: phase });
    } else recent.push({ t, ok: false });
    recent = recent.filter(r => t - r.t < 1.5);
    checks();
    requestAnimationFrame(frame);
  }

  function draw(lm) {
    const W = cv.width, H = cv.height, X = p => (1 - p.x) * W, Y = p => p.y * H;   // imagen en espejo
    ctx.lineWidth = Math.max(3, W / 300); ctx.strokeStyle = "#7DC245"; ctx.fillStyle = "#ffffff";
    for (const [a, b] of BONES) { if ((lm[a].visibility ?? 1) < 0.5 || (lm[b].visibility ?? 1) < 0.5) continue;
      ctx.beginPath(); ctx.moveTo(X(lm[a]), Y(lm[a])); ctx.lineTo(X(lm[b]), Y(lm[b])); ctx.stroke(); }
    for (const i of KEY.concat(FEET)) { const p = lm[i]; if ((p.visibility ?? 1) < 0.5) continue; ctx.beginPath(); ctx.arc(X(p), Y(p), Math.max(4, W / 220), 0, 7); ctx.fill(); }
  }

  let suitOk = false;
  function checks() {
    // Solo cuentan cuadros recientes de una cámara encendida: al cerrar y reabrir la ventana la cámara
    // queda apagada y los cuadros viejos no pueden habilitar la rutina.
    const now = Date.now() / 1000, rec = loop ? recent.filter(r => now - r.t < 1.5) : [];
    const seen = rec.length > 3 && rec.filter(r => r.ok).length / rec.length > 0.6;
    const feet = rec.length > 3 && rec.filter(r => r.feet).length / rec.length > 0.6;
    const items = [[suitOk, "El traje está transmitiendo"], [!!(landmarker || window.BM_FAKE_POSE) && loop, "Cámara encendida"],
                   [seen, "Cuerpo completo visible (de la cabeza a los pies)"],
                   [feet, "Talones y puntas de los pies visibles (para corregir los pies)"]];
    $("cam-chk").innerHTML = items.map(([ok, t]) => `<span class="${ok ? "y" : ""}">${t}</span>`).join("");
    $("cam-go").disabled = running || !(suitOk && seen) || !parts.size;
  }

  const sleep = ms => new Promise(r => setTimeout(r, ms));
  let abort = false;
  function alive() { if (abort) throw new Error("Rutina cancelada."); }

  // Lee la instrucción y espera a que la voz termine (mínimo 2,5 s en pantalla). Sin voz: READ_S s fijos.
  // Apenas termina, empieza la cuenta regresiva de PREP_S s.
  async function instruct(step, i, n) {
    tag(`Ejercicio ${i + 1} de ${n} · ${step.t}`);
    $("cam-big").textContent = ""; $("cam-count").textContent = "";
    const t0 = Date.now();
    const spoken = await say(step.txt, true);       // espera a que la voz termine (con tope propio)
    const min = spoken ? 2500 : READ_S * 1000;
    while (Date.now() - t0 < min) { alive(); await sleep(100); }
    alive();
  }

  async function routine() {
    if (!loop) throw new Error("Enciende la cámara antes de iniciar la rutina.");
    err(); running = true; abort = false; $("cam-res").innerHTML = ""; checks();
    const all = [];                  // cuadros grabados (solo durante los REC_S s de cada ejercicio)
    const S = steps(), N = S.length, sel = allParts() ? null : [...parts];
    const tStart = Date.now(), est = N * STEP_S * 1000;
    const prog = () => { $("cam-bar").style.width = Math.min(99, 100 * (Date.now() - tStart) / est) + "%"; };
    try {
      for (let i = 0; i < N; i++) {
        const step = S[i];
        // 1) Instrucción
        await instruct(step, i, N); prog();
        // 2) Cuenta regresiva para ponerse en posición (no se graba)
        tag(`Ejercicio ${i + 1} de ${N} · prepárate`);
        for (let c = PREP_S; c > 0; c--) {
          alive(); $("cam-big").textContent = c; if (c <= 3) talk(String(c));
          prog(); await sleep(1000);
        }
        // 3) Grabación
        $("cam-big").textContent = ""; talk("¡Ya!");
        tag(`Grabando · ${step.t}`, true);
        phase = step.id; collecting = [];
        for (let k = REC_S; k > 0; k--) { alive(); $("cam-count").textContent = k; prog(); await sleep(1000); }
        if (!collecting.length)   // la cámara dejó de ver a la persona: no seguir hasta el final para nada
          throw new Error(`La cámara no vio a la persona durante «${step.t}». Revisa que la cámara siga encendida y el encuadre, y repite la rutina.`);
        all.push(...collecting); collecting = null; phase = null;
        $("cam-count").textContent = "";
      }
      alive();
      tag(""); $("cam-bar").style.width = "100%";
      const frames = all;
      say("Listo. Calculando la corrección…", true);
      $("cam-res").innerHTML = `<div class="msg ok">Calculando con ${frames.length} cuadros de la cámara (unos segundos)…</div>`;
      const r = await fetch("/api/camcal/fit", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ frames, parts: sel }) });
      const j = await r.json();
      if (!r.ok || !j.ok) throw new Error(j.error || "No se pudo calcular la corrección.");
      result(j.report);
      say(j.report.ok ? "Calibración lista. Revisa el resultado." : "No se pudo calibrar.", true);
    } finally {
      collecting = null; phase = null; running = false; tag("");
      if ($("cam-big")) { $("cam-big").textContent = ""; $("cam-count").textContent = ""; $("cam-bar").style.width = "0"; }
      checks();
    }
  }

  function result(rep) {
    if (!rep.ok) { $("cam-res").innerHTML = `<div class="msg">${esc(rep.error || "No se pudo calibrar.")}</div>`; return; }
    const order = ["pelvis", "tronco", "cabeza", "R_hombro", "L_hombro", "R_muslo", "L_muslo", "R_canilla", "L_canilla", "R_pie", "L_pie",
                   "R_brazo", "L_brazo", "R_antebrazo", "L_antebrazo", "R_mano", "L_mano"];
    const rows = order.filter(g => rep.groups[g]).map(g => { const d = rep.groups[g], [lab, cls] = STATUS[d.status] || [d.status, "na"];
      let psi = d.status === "corregido" || d.status === "revisar" ? `${d.psi_deg > 0 ? "+" : ""}${d.psi_deg}°` : "–";
      if (d.dir_deg != null && d.status !== "no_sel" && (d.status === "corregido" || d.status === "revisar"))
        psi = [Math.abs(d.psi_deg) >= 1 ? `rumbo ${d.psi_deg > 0 ? "+" : ""}${d.psi_deg}°` : "", d.dir_deg >= 2 ? `dirección ${d.dir_deg}°` : ""].filter(Boolean).join(" · ") || "✓";
      if (d.foot_full && d.status === "corregido")
        psi = `${Math.abs(d.yaw_standing_deg) >= 1 ? `giro ${Math.abs(d.yaw_standing_deg)}°` : ""}${d.tilt_deg >= 5 ? ` · incl. ${d.tilt_deg}°` : ""}` || "✓";
      if (d.status === "no_sel")
        return `<tr class="ns"><td>${esc(d.label)}</td><td>–</td><td>${d.error_before_deg}° (sin tocar)</td><td><span class="st ${cls}">${lab}</span></td></tr>`;
      return `<tr><td>${esc(d.label)}</td><td>${psi}</td><td>${d.error_before_deg}° → ${d.error_after_deg}°</td><td><span class="st ${cls}">${lab}</span></td></tr>`; }).join("");
    const nfix = Object.values(rep.groups).filter(d => d.status === "corregido" || d.status === "revisar").length;
    const partial = rep.only && rep.only.length;
    const partNames = (rep.parts || []).map(k => (PARTS.find(p => p[0] === k) || [k, k])[1]).join(", ");
    const canApply = nfix || (partial && rep.prev_active);
    $("cam-res").innerHTML = `
      <div class="msg ok">Diferencia mediana cámara ↔ traje: <b>${rep.error_before_deg}° → ${rep.error_after_deg}°</b>.
        ${partial ? `Calibración parcial: <b>${esc(partNames)}</b>. ` : ""}${nfix ? `Se corrigen ${nfix} segmento(s).` : partial ? "Lo elegido coincide con la cámara: no hace falta corregirlo." : "Todos los sensores coinciden con la cámara: no hace falta corregir."}
        ${partial ? (rep.prev_active ? "<br>Las partes no elegidas conservan la corrección que ya estaba activa." : "<br>Las partes no elegidas quedan sin corregir.") : ""}
        ${rep.trunk_twist ? `<br>Tronco respecto a la cadera (de pie): <b>${Math.abs(rep.trunk_twist.before_deg)}° → ${Math.abs(rep.trunk_twist.after_deg)}°</b> (debe quedar cerca de 0°).` : ""}</div>
      <table><thead><tr><th>Segmento</th><th>Giro</th><th>Error antes → después</th><th></th></tr></thead><tbody>${rows}</tbody></table>
      ${(rep.warnings || []).map(w => `<div class="msg">${esc(w)}</div>`).join("")}
      <div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:6px">
        <button class="btn primary" id="cam-apply" ${canApply ? "" : "disabled"}>Aplicar corrección</button>
        <button class="btn" id="cam-again">Repetir rutina</button></div>
      <p class="hint" style="font-size:12px;color:var(--muted)">La corrección vale mientras no se recalibre Axis Neuron ni se cambie de lugar. Si recalibras, repite esta rutina.</p>`;
    $("cam-again").onclick = () => routine().catch(err);
    $("cam-apply").onclick = async () => {
      try { const r = await fetch("/api/camcal/apply", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
        const j = await r.json(); if (!r.ok || !j.ok) throw new Error(j.error); onStatusChange(j.camcal); close(); } catch (e) { err(e); }
    };
  }

  function open() { ui(); abort = false; $("cammodal").classList.remove("hidden"); err(); checks(); }
  function close() { abort = true; stopCam(); if (window.speechSynthesis) try { speechSynthesis.cancel(); } catch (e) {} $("cammodal").classList.add("hidden"); }

  window.BMCam = {
    open, close,
    setSuit(ok) { suitOk = !!ok; if ($("cammodal")) checks(); },
    onStatus(fn) { onStatusChange = fn; },
    _result: result,
  };
})();
