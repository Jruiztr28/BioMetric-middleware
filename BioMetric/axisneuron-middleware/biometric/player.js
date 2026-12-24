// Código compartido por la app de grabación y la página de votación remota.
/* ===================================================================== *
 *  Guía de alteraciones (orientativa, no modifica puntajes)
 * ===================================================================== */
const GUIDE = [
  ["Valgo dinámico de rodilla", "La rodilla se desplaza hacia adentro respecto al pie al bajar o subir.", "Factor de riesgo prospectivo de lesión del LCA y de dolor patelofemoral [1, 2].", 3],
  ["Flexión lumbar marcada al fondo", "La pelvis rota hacia atrás y se pierde la curva lumbar en la parte baja («butt wink»).", "La flexión repetida bajo compresión daña el disco intervertebral en modelos animales [5]; el riesgo aumenta con la carga externa (considerar 3 con barra).", 2],
  ["Elevación de talones", "El talón se despega del piso.", "Indica dorsiflexión de tobillo limitada, asociada a tendinopatía rotuliana [3] y a mayor valgo de rodilla en la sentadilla [4].", 2],
  ["Inclinación excesiva del tronco", "El tronco se inclina mucho más que la tibia (no quedan paralelos).", "Aumenta la demanda sobre cadera y columna lumbar [6, 7]; suele compensar falta de movilidad de tobillo.", 2],
  ["Desplazamiento lateral / asimetría", "El peso se carga hacia una pierna o la pelvis se desvía.", "Frecuente tras lesiones previas (p. ej., reconstrucción de LCA) y genera sobrecarga unilateral [8].", 2],
  ["Colapso del arco del pie", "El arco se aplana o el pie rota hacia afuera durante el descenso.", "Se asocia al valgo dinámico; evidencia limitada como factor aislado.", 1],
  ["Profundidad insuficiente", "No logra muslos paralelos al piso.", "Indica limitación de movilidad o control; no es lesivo por sí mismo [9].", 1],
  ["Brazos caen / cuello en hiperextensión", "Los brazos bajan o la cabeza se va hacia atrás.", "Compensaciones de control del tronco; riesgo directo bajo [9].", 1],
  ["Rodillas pasan la punta de los pies", "La rodilla avanza por delante de los dedos.", "NO es un error: impedirlo aumenta el torque en la cadera y la inclinación del tronco [6].", 0],
];
function guideTable(withObs){
  return `<table class="t"><thead><tr><th>Alteración</th>${withObs?"<th>Qué observar</th>":""}<th>Relación con lesión</th><th>Peso</th></tr></thead><tbody>` +
    GUIDE.map(([a,o,r,w]) => `<tr><td><b>${a}</b></td>${withObs?`<td>${o}</td>`:""}<td>${r}</td><td><span class="w l${w}">${w}</span></td></tr>`).join("") + `</tbody></table>`;
}

// Criterio de sentadilla CORRECTA (peso corporal). Ángulos de flexión medidos desde la posición
// de pie (0° = articulación extendida). Números entre corchetes = referencias de la sección 6.
const RANGES = [
  ["Profundidad (rodilla en el fondo)", "Flexión de rodilla ≥ 90–100°: el muslo llega al menos paralelo al piso (sentadilla profunda: > 100°).", "Muslo por encima de la horizontal (≈ 70–90° o menos): profundidad insuficiente.", "7, 9"],
  ["Cadera en el fondo", "Flexión de cadera alrededor de 95° (promedio reportado 95 ± 27°), lograda sin perder la curva lumbar.", "La flexión solo se logra redondeando la espalda (ver columna lumbar).", "7"],
  ["Tronco frente a la tibia (de lado)", "Tronco paralelo a la tibia o más vertical que ella.", "Tronco más inclinado que la tibia: tronco inclinado.", "9"],
  ["Columna lumbar", "Curva lordótica neutra durante todo el movimiento.", "Se pierde la curva o la pelvis rota hacia atrás en el fondo: flexión lumbar.", "5, 7, 9"],
  ["Rodilla vista de frente", "0° de valgo o varo: la rodilla sigue la línea del 2.º–3.er dedo del pie.", "La rodilla queda por dentro del dedo gordo. En deportistas que luego rompieron el LCA, la abducción de rodilla al aterrizar fue 8° mayor.", "1, 7, 9"],
  ["Tobillo y talones", "Talones apoyados todo el movimiento. Dorsiflexión recomendada ≥ 36,5° (test de lunge con carga).", "Talón despegado. Dorsiflexión < 36,5°: riesgo de tendinopatía rotuliana de 18,5–29,4 % en un año, frente a 1,8–2,1 %.", "3, 9"],
  ["Rodilla vista de lado", "Puede pasar la punta del pie.", "No es un error: impedirlo sube la carga en cadera y la inclinación del tronco.", "6"],
  ["Pies", "Ancho de hombros, puntas ligeramente hacia afuera (posición natural, sin exagerar), simétricos.", "Pies muy girados o asimétricos.", "7"],
];
function rangesTable(){
  return `<table class="t"><thead><tr><th>Articulación</th><th>Rango admisible (correcta)</th><th>Fuera de rango</th><th>Ref.</th></tr></thead><tbody>` +
    RANGES.map(([a,ok,bad,r]) => `<tr><td><b>${a}</b></td><td>${ok}</td><td>${bad}</td><td>[${r}]</td></tr>`).join("") + `</tbody></table>`;
}

/* ===================================================================== *
 *  Reproductor BVH (en vivo y grabado)
 * ===================================================================== */
const IMUS = [["Head","Head",0.5],["Spine2","Spine3",0.5],["Hips","Hips",0],
  ["RightShoulder","RightArm",0.5],["LeftShoulder","LeftArm",0.5],["RightArm","RightForeArm",0.5],["LeftArm","LeftForeArm",0.5],
  ["RightForeArm","RightHand",0.7],["LeftForeArm","LeftHand",0.7],["RightHand","RightInHandMiddle",0.5],["LeftHand","LeftInHandMiddle",0.5],
  ["RightUpLeg","RightLeg",0.3],["LeftUpLeg","LeftLeg",0.3],["RightLeg","RightFoot",0.15],["LeftLeg","LeftFoot",0.15],
  ["RightFoot","RightFoot",0.5],["LeftFoot","LeftFoot",0.5]];

class Player {
  constructor(host, live){
    this.live = live;
    host.innerHTML = `
      <div class="ptop"><span class="name"></span><span class="spacer"></span>
        <label class="imu-opt"><input type="checkbox" data-a="imu" checked> IMUs</label><span class="info"></span></div>
      <canvas class="pl"></canvas>
      ${live ? "" : `<div class="seg"><i></i></div>`}
      <div class="pbar">
        ${live ? "" : `<button data-a="play">▶</button><input type="range" min="0" value="0" step="1"><span class="t">–</span>
        <select data-a="speed" style="width:auto;padding:4px 6px;background:#ffffff14;color:#fff;border-color:#ffffff33">
          <option value="0.25">0.25×</option><option value="0.5">0.5×</option><option value="1" selected>1×</option></select>`}
        <button data-v="front">Frente</button><button data-v="side">Lado</button><button data-v="top">Arriba</button><button data-v="iso">3/4</button>
        ${live ? `<span class="spacer"></span><span class="t">En vivo</span>` : `<button data-a="loop" class="on" title="Repetir">⟲</button>`}
      </div>`;
    this.$ = s => host.querySelector(s);
    this.cv = this.$("canvas"); this.ctx = this.cv.getContext("2d");
    this.yaw = 0.6; this.pitch = 0.2; this.zoom = 1; this.f = 0; this.playing = false; this.speed = 1; this.loop = true;
    // Versión solo cámara: no hay IMUs que mostrar
    this.cam = document.documentElement.dataset.src === "camara"; this.imu = !this.cam;
    if (this.cam){ const o = this.$(".imu-opt"); if (o) o.style.display = "none"; }
    this.data = null; this.seg = null; this.last = 0; this.liveCh = null;
    this.$('[data-a=imu]').onchange = e => { this.imu = e.target.checked; this.draw(); };
    if (!live){
      this.slider = this.$("input[type=range]");
      this.$('[data-a=play]').onclick = () => this.toggle();
      this.$('[data-a=loop]').onclick = e => { this.loop = !this.loop; e.target.classList.toggle("on", this.loop); };
      this.$('[data-a=speed]').onchange = e => this.speed = +e.target.value;
      this.slider.oninput = () => { this.f = +this.slider.value; this.draw(); };
    }
    host.querySelectorAll("[data-v]").forEach(b => b.onclick = () => this.view(b.dataset.v));
    let drag = null;   // pointer events: mouse y dedo (celular)
    this.cv.onpointerdown = e => { drag = [e.clientX, e.clientY]; this.cv.setPointerCapture(e.pointerId); };
    addEventListener("pointerup", () => drag = null);
    addEventListener("pointercancel", () => drag = null);
    addEventListener("pointermove", e => { if (!drag) return;
      this.yaw += (e.clientX - drag[0]) * 0.01;
      this.pitch = Math.max(-1.45, Math.min(1.45, this.pitch + (e.clientY - drag[1]) * 0.01));
      drag = [e.clientX, e.clientY]; this.draw(); });
    this.cv.onwheel = e => { e.preventDefault(); this.zoom *= e.deltaY < 0 ? 1.1 : 0.9; this.draw(); };
    new ResizeObserver(() => this.draw()).observe(this.cv);
    const tick = ts => {
      if (!this.live && this.playing && this.data){ const dt = (ts - this.last) / 1000;
        this.f += dt * this.speed / this.data.ft;
        if (this.f >= this.data.frames.length - 1){ if (this.loop) this.f = 0; else { this.f = this.data.frames.length - 1; this.toggle(false); } }
        this.draw(); }
      this.last = ts; requestAnimationFrame(tick); };
    requestAnimationFrame(tick);
    this.clear(live ? "Esperando datos del traje…" : "Sin sentadilla seleccionada.");
  }
  view(v){ const V = {front:[0,0.05], side:[Math.PI/2,0.05], top:[0,1.45], iso:[0.6,0.2]}[v]; [this.yaw,this.pitch] = V; this.zoom = 1; this.draw(); }
  toggle(force){ if (this.live) return; this.playing = force === undefined ? !this.playing : force; this.$('[data-a=play]').textContent = this.playing ? "❚❚" : "▶"; }
  clear(msg){ this.data = null; this.liveCh = null; this.$(".name").textContent = ""; this.$(".info").textContent = "";
    if (!this.live) this.$(".seg i").style.width = 0; this.toggle(false); this.msg = msg; this.draw(); }
  setHierarchy(text, name){            // modo en vivo
    const d = Player.parse(text + "\nMOTION\nFrames: 0\nFrame Time: 0.008333\n", true);
    if (!d) return false;
    this.data = d; this.center = null; this.$(".name").textContent = name || ""; this.msg = ""; return true;
  }
  push(ch){                            // modo en vivo: un frame nuevo
    if (!this.data) return;
    const n = this.data.total; this.liveCh = ch.length > n ? ch.slice(ch.length - n) : ch;
    this.$(".info").textContent = `${ch.length} canales`; this.draw();
  }
  load(text, name, seg){
    const d = Player.parse(text);
    if (!d){ this.clear("No se pudo leer el archivo BVH."); return; }
    this.data = d; this.f = 0; this.seg = seg; this.msg = ""; this.center = null;
    this.slider.max = d.frames.length - 1; this.slider.value = 0;
    this.$(".name").textContent = name || "";
    this.$(".info").textContent = `${d.frames.length} frames · ${(1/d.ft).toFixed(0)} Hz`;
    const bar = this.$(".seg i"), T = (d.frames.length - 1) * d.ft;
    if (seg && seg[0] != null && T > 0){ bar.style.left = (100*seg[0]/T)+"%"; bar.style.width = (100*(seg[1]-seg[0])/T)+"%"; }
    else bar.style.width = 0;
    this.draw(); this.toggle(true);
  }
  static parse(text, allowEmpty){
    const [head, motion] = text.split(/MOTION/);
    if (!motion) return null;
    const toks = head.replace(/[{}]/g, m => ` ${m} `).split(/\s+/).filter(Boolean);
    const J = [], st = []; let pend = null;
    for (let i = 0; i < toks.length; i++){
      const t = toks[i];
      if (t === "ROOT" || t === "JOINT"){ J.push({name:toks[i+1], parent: st.length ? st[st.length-1] : -1, off:[0,0,0], ch:[], end:false}); pend = J.length-1; i++; }
      else if (t === "End"){ J.push({name:J[st[st.length-1]].name+"_end", parent:st[st.length-1], off:[0,0,0], ch:[], end:true}); pend = J.length-1; i++; }
      else if (t === "{") st.push(pend);
      else if (t === "}") st.pop();
      else if (t === "OFFSET"){ J[st[st.length-1]].off = toks.slice(i+1,i+4).map(Number); i += 3; }
      else if (t === "CHANNELS"){ const n = +toks[i+1]; J[st[st.length-1]].ch = toks.slice(i+2,i+2+n); i += 1+n; }
    }
    const lines = motion.trim().split(/\r?\n/);
    const ft = +((lines.find(l => /Frame Time/.test(l)) || "Frame Time: 0.016667").split(":")[1]);
    const frames = lines.filter(l => /^[-\d.]/.test(l.trim())).map(l => l.trim().split(/\s+/).map(Number));
    const idx = {}; J.forEach((j, i) => { if (!j.end) idx[j.name] = i; });
    const total = J.reduce((s, j) => s + j.ch.length, 0);
    return (frames.length || allowEmpty) ? {J, frames, ft: ft || 1/60, idx, total} : null;
  }
  // Displacement de Axis Neuron: la posición de cada hueso puede venir como traslación local
  // completa (reemplaza el OFFSET y trae el largo real del segmento de la persona) o como
  // desplazamiento sumado al OFFSET. Se decide por hueso: la interpretación que mejor encaje.
  fk(ch){
    const J = this.data.J, R = [], P = []; let k = 0;
    const rot = (a, deg) => { const r = deg*Math.PI/180, c = Math.cos(r), s = Math.sin(r);
      return a === "X" ? [1,0,0,0,c,-s,0,s,c] : a === "Y" ? [c,0,s,0,1,0,-s,0,c] : [c,-s,0,s,c,0,0,0,1]; };
    const mul = (a,b) => { const o = []; for (let i=0;i<3;i++) for (let j=0;j<3;j++) o.push(a[i*3]*b[j]+a[i*3+1]*b[3+j]+a[i*3+2]*b[6+j]); return o; };
    const mv = (m,v) => [m[0]*v[0]+m[1]*v[1]+m[2]*v[2], m[3]*v[0]+m[4]*v[1]+m[5]*v[2], m[6]*v[0]+m[7]*v[1]+m[8]*v[2]];
    for (let i = 0; i < J.length; i++){
      const j = J[i], o = j.off, d = [0,0,0]; let r = [1,0,0,0,1,0,0,0,1], hasPos = false;
      for (const c of j.ch){ const v = ch[k++] || 0, ax = c[0].toUpperCase();
        if (c.endsWith("position")){ d["XYZ".indexOf(ax)] = v; hasPos = true; } else r = mul(r, rot(ax, v)); }
      const abs = hasPos && Math.hypot(d[0]-o[0], d[1]-o[1], d[2]-o[2]) < Math.hypot(d[0], d[1], d[2]);
      const pos = abs ? d : [o[0]+d[0], o[1]+d[1], o[2]+d[2]];
      if (j.parent < 0){ R[i] = r; P[i] = pos; }
      else { const w = mv(R[j.parent], pos), pp = P[j.parent]; R[i] = mul(R[j.parent], r); P[i] = [w[0]+pp[0], w[1]+pp[1], w[2]+pp[2]]; }
    }
    return P;
  }
  draw(){
    const cv = this.cv, ctx = this.ctx, dpr = devicePixelRatio || 1;
    const W = cv.width = cv.clientWidth * dpr, H = cv.height = cv.clientHeight * dpr;
    ctx.clearRect(0, 0, W, H);
    const d = this.data;
    const ch = this.live ? this.liveCh : d && d.frames.length ? d.frames[Math.max(0, Math.min(d.frames.length-1, Math.round(this.f)))] : null;
    if (!d || !ch){ ctx.fillStyle = "#9aa6a0"; ctx.font = `${14*dpr}px system-ui`; ctx.textAlign = "center";
      ctx.fillText(this.msg || "", W/2, H/2); if (!this.live) this.$(".t").textContent = "–"; return; }
    if (!this.live){
      const fi = Math.round(this.f); this.slider.value = fi;
      const t = fi * d.ft, T = (d.frames.length-1) * d.ft; let pct = "";
      if (this.seg && this.seg[0] != null && t >= this.seg[0] && t <= this.seg[1]) pct = ` · ${Math.round(100*(t-this.seg[0])/(this.seg[1]-this.seg[0]))} % sentadilla`;
      this.$(".t").textContent = `${t.toFixed(2)} / ${T.toFixed(2)} s${pct}`;
    }
    const P = this.fk(ch);
    if (!this.center){ const yMin = Math.min(...P.map(p => p[1])), yMax = Math.max(...P.map(p => p[1]));
      this.center = [P[0][0], (yMin + yMax) / 2, P[0][2]]; this.floor = yMin; this.scaleRef = Math.max(120, yMax - yMin); }
    const [cx, cy, cz] = this.center;
    const sc = H / (this.scaleRef * 1.35) * this.zoom, cyw = Math.cos(this.yaw), syw = Math.sin(this.yaw), cp = Math.cos(this.pitch), sp = Math.sin(this.pitch);
    const proj = p => { const x = p[0]-cx, y = p[1]-cy, z = p[2]-cz;
      const x1 = cyw*x + syw*z, z1 = -syw*x + cyw*z, y1 = cp*y - sp*z1; return [W/2 + x1*sc, H/2 - y1*sc]; };
    ctx.lineWidth = 1; ctx.strokeStyle = "#ffffff1c"; const fy = this.floor;
    for (let g = -150; g <= 150; g += 30){
      let a = proj([cx+g,fy,cz-150]), b = proj([cx+g,fy,cz+150]); ctx.beginPath(); ctx.moveTo(...a); ctx.lineTo(...b); ctx.stroke();
      a = proj([cx-150,fy,cz+g]); b = proj([cx+150,fy,cz+g]); ctx.beginPath(); ctx.moveTo(...a); ctx.lineTo(...b); ctx.stroke();
    }
    const Q = P.map(proj);
    d.J.forEach((j, i) => { if (j.parent < 0) return;
      const fin = /Hand(Thumb|Index|Middle|Ring|Pinky)|InHand/.test(j.name);
      ctx.strokeStyle = j.name.startsWith("Right") ? "#ff9f43" : j.name.startsWith("Left") ? "#48dbfb" : "#eeeeee";
      ctx.lineWidth = (fin ? 1 : 3.5) * dpr; ctx.beginPath(); ctx.moveTo(...Q[j.parent]); ctx.lineTo(...Q[i]); ctx.stroke();
      if (!j.end){ ctx.fillStyle = "#fff"; ctx.beginPath(); ctx.arc(Q[i][0], Q[i][1], (fin?1:3)*dpr, 0, 7); ctx.fill(); } });
    ctx.fillStyle = "#f55"; ctx.beginPath(); ctx.arc(Q[0][0], Q[0][1], 5*dpr, 0, 7); ctx.fill();
    if (this.imu){
      const endOf = i => { const e = d.J.findIndex(x => x.parent === i && x.end); return e < 0 ? i : e; };
      ctx.fillStyle = "#2fbf63"; ctx.strokeStyle = "#0b3"; ctx.lineWidth = 1;
      for (const [a, b, t] of IMUS){
        const ia = d.idx[a]; if (ia === undefined) continue;
        const ib = a === b ? (a === "Hips" ? ia : endOf(ia)) : d.idx[b]; if (ib === undefined) continue;
        const q = [Q[ia][0] + (Q[ib][0]-Q[ia][0])*t, Q[ia][1] + (Q[ib][1]-Q[ia][1])*t], s = 4.5*dpr;
        ctx.fillRect(q[0]-s, q[1]-s, 2*s, 2*s); ctx.strokeRect(q[0]-s, q[1]-s, 2*s, 2*s);
      }
    }
    ctx.fillStyle = "#ffffff99"; ctx.font = `${11*dpr}px system-ui`; ctx.textAlign = "left";
    ctx.fillText(this.cam ? "puntos = articulaciones · naranja = derecho · azul = izquierdo · esqueleto calculado desde la cámara"
                          : "puntos = articulaciones · cuadros verdes = IMUs · naranja = derecho · azul = izquierdo", 12*dpr, H - 10*dpr);
  }
}

