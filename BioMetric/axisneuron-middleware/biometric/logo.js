/* =====================================================================
 *  Logo BioMetric ("Mocap"), fiel al archivo oficial
 *  Identidad de Marca/01_Logo/SVG/BioMetric_01_logo_principal.svg:
 *  mismas coordenadas, radios, número de puntos, colores (#7DC242 / #2A2E33)
 *  y las letras "Bio" (Poppins Light) + "Metric" (Poppins Bold) como trazos
 *  vectoriales, así se ve igual aunque el PC del laboratorio no tenga internet
 *  ni la fuente instalada.
 *
 *  BMLogo.mount(elemento, {size, animate, word, tagline, pose})
 *    size     alto del logo fijo en px (el animado queda más alto para que
 *             quepa el atleta de pie)
 *    animate  true = parte en la sentadilla del logo, se queda ahí la mayor
 *             parte del tiempo y cada 6 s se pone de pie y vuelve a bajar
 *    word     false = solo el atleta (isotipo)
 *    tagline  texto pequeño debajo del nombre
 *    pose     postura del logo fijo (0 de pie … 1 sentadilla del logo; por defecto 1)
 * ===================================================================== */
(function () {
  const GREEN = "#7DC242", INK = "#2A2E33";
  const CSS = `
  .bm-logo{display:inline-flex;flex-direction:column;align-items:flex-start;--bm-green:${GREEN};--bm-ink:${INK};line-height:1}
  @media (prefers-color-scheme: dark){.bm-logo{--bm-ink:#FFFFFF}}
  .bm-logo svg{display:block;overflow:visible;flex:none}
  .bm-tag{font-family:Poppins,Inter,"Segoe UI",system-ui,sans-serif;white-space:nowrap;letter-spacing:.32em;text-transform:uppercase;color:var(--bm-ink);opacity:.65}
  .bm-logo .bm-bio,.bm-logo .bm-met,.bm-logo .bm-bar,.bm-logo .bm-wd{transform-box:fill-box}
  .bm-anim .bm-fig circle{opacity:0;animation:bm-fade .45s ease forwards}
  .bm-anim .bm-bio,.bm-anim .bm-met{opacity:0;transform:translateY(18%);animation:bm-in .6s cubic-bezier(.2,.8,.2,1.15) forwards}
  .bm-anim .bm-bio{animation-delay:.35s}.bm-anim .bm-met{animation-delay:.55s}
  .bm-anim .bm-bar{transform-origin:left center;transform:scaleX(0);animation:bm-bar .9s .9s cubic-bezier(.6,0,.2,1) forwards}
  .bm-anim .bm-tag{opacity:0;animation:bm-tag .8s 1.4s forwards}
  .bm-anim.dip .bm-wd{transform-origin:center bottom;animation:bm-dip .8s ease-in-out}
  @keyframes bm-fade{to{opacity:1}}
  @keyframes bm-in{to{opacity:1;transform:none}}
  @keyframes bm-bar{to{transform:scaleX(1)}}
  @keyframes bm-tag{to{opacity:.65}}
  @keyframes bm-dip{0%,100%{transform:none}45%{transform:translateY(4%) scaleY(.96)}}
  @media (prefers-reduced-motion: reduce){.bm-anim *{animation:none!important;opacity:1!important;transform:none!important}}`;
  if (!document.getElementById("bm-logo-css")) {
    const st = document.createElement("style"); st.id = "bm-logo-css"; st.textContent = CSS; document.head.appendChild(st);
  }

  const NS = "http://www.w3.org/2000/svg";
  const lerp = (a, b, s) => a + (b - a) * s;
  const rad = d => d * Math.PI / 180;

  // ---- Geometría exacta del logo oficial (viewBox 0 0 2000 1000) ----
  const LOGO = {               // sentadilla del logo: centro y radio de cada marcador verde
    Hd: [517.4, 343.6, 26.53], S: [495.5, 414.9, 17.69], W: [643.6, 431.3, 14.15],
    H: [396.8, 524.5, 19.46], K: [544.9, 541.0, 19.46], A: [501.0, 667.1, 15.92], T: [577.8, 667.1, 10.61],
  };
  const DOT_R = 7.08;
  // [desde, hasta, nº de puntos carbón intermedios] — igual que el SVG oficial
  const SEGS = [["S", "W", 4], ["S", "H", 4], ["H", "K", 4], ["K", "A", 4], ["A", "T", 1]];
  const BIO = "M815.4 534.6Q815.4 545.2 810.1 553.7Q804.8 562.2 794.6 567.1Q784.4 572 770.2 572H721.8V432.2H768.8Q790 432.2 801.1 442Q812.2 451.8 812.2 467.4Q812.2 480.4 805.2 488.5Q798.2 496.6 787.2 499.8Q799 502 807.2 511.8Q815.4 521.6 815.4 534.6ZM735.8 494H768.4Q782.6 494 790.3 487.3Q798 480.6 798 468.8Q798 457.2 790.3 450.6Q782.6 444 767.8 444H735.8ZM801.4 533.2Q801.4 520.6 792.5 513.1Q783.6 505.6 768.6 505.6H735.8V560.2H769.2Q784.4 560.2 792.9 553Q801.4 545.8 801.4 533.2ZM834 431.8Q834 427.4 837 424.5Q840 421.6 844.2 421.6Q848.4 421.6 851.4 424.5Q854.4 427.4 854.4 431.8Q854.4 436.2 851.4 439.2Q848.4 442.2 844.2 442.2Q840 442.2 837 439.2Q834 436.2 834 431.8ZM851.2 462.8V572H837.2V462.8ZM872.6 517.4Q872.6 500.4 879.8 487.7Q887 475 899.4 468.1Q911.8 461.2 927.2 461.2Q942.6 461.2 955.1 468.1Q967.6 475 974.7 487.7Q981.8 500.4 981.8 517.4Q981.8 534.2 974.6 547Q967.4 559.8 954.8 566.7Q942.2 573.6 926.8 573.6Q911.4 573.6 899.1 566.7Q886.8 559.8 879.7 547.1Q872.6 534.4 872.6 517.4ZM967.4 517.4Q967.4 503 961.8 493.1Q956.2 483.2 947 478.3Q937.8 473.4 927 473.4Q916.2 473.4 907 478.3Q897.8 483.2 892.3 493.1Q886.8 503 886.8 517.4Q886.8 531.8 892.3 541.7Q897.8 551.6 906.9 556.5Q916 561.4 926.8 561.4Q937.6 561.4 946.8 556.5Q956 551.6 961.7 541.7Q967.4 531.8 967.4 517.4Z";
  const METRIC = "M1158.8 431.6V572H1124.6V487.8L1093.2 572H1065.6L1034 487.6V572H999.8V431.6H1040.2L1079.6 528.8L1118.6 431.6ZM1284 524.4H1206.6Q1207.4 534.8 1213.3 540.3Q1219.2 545.8 1227.8 545.8Q1240.6 545.8 1245.6 535H1282Q1279.2 546 1271.9 554.8Q1264.6 563.6 1253.6 568.6Q1242.6 573.6 1229 573.6Q1212.6 573.6 1199.8 566.6Q1187 559.6 1179.8 546.6Q1172.6 533.6 1172.6 516.2Q1172.6 498.8 1179.7 485.8Q1186.8 472.8 1199.6 465.8Q1212.4 458.8 1229 458.8Q1245.2 458.8 1257.8 465.6Q1270.4 472.4 1277.5 485Q1284.6 497.6 1284.6 514.4Q1284.6 519.2 1284 524.4ZM1249.6 505.4Q1249.6 496.6 1243.6 491.4Q1237.6 486.2 1228.6 486.2Q1220 486.2 1214.1 491.2Q1208.2 496.2 1206.8 505.4ZM1360.8 543V572H1343.4Q1324.8 572 1314.4 562.9Q1304 553.8 1304 533.2V488.8H1290.4V460.4H1304V433.2H1338.2V460.4H1360.6V488.8H1338.2V533.6Q1338.2 538.6 1340.6 540.8Q1343 543 1348.6 543ZM1445 459.2V495.4H1435.6Q1422.8 495.4 1416.4 500.9Q1410 506.4 1410 520.2V572H1375.8V460.4H1410V479Q1416 469.8 1425 464.5Q1434 459.2 1445 459.2ZM1454.2 430.4Q1454.2 422.4 1459.9 417.1Q1465.6 411.8 1474.6 411.8Q1483.4 411.8 1489.1 417.1Q1494.8 422.4 1494.8 430.4Q1494.8 438.2 1489.1 443.5Q1483.4 448.8 1474.6 448.8Q1465.6 448.8 1459.9 443.5Q1454.2 438.2 1454.2 430.4ZM1491.6 460.4V572H1457.4V460.4ZM1561.6 458.8Q1582.6 458.8 1596.7 469.8Q1610.8 480.8 1615.2 500.8H1578.8Q1574.2 488 1561 488Q1551.6 488 1546 495.3Q1540.4 502.6 1540.4 516.2Q1540.4 529.8 1546 537.1Q1551.6 544.4 1561 544.4Q1574.2 544.4 1578.8 531.6H1615.2Q1610.8 551.2 1596.6 562.4Q1582.4 573.6 1561.6 573.6Q1545.2 573.6 1532.5 566.6Q1519.8 559.6 1512.7 546.6Q1505.6 533.6 1505.6 516.2Q1505.6 498.8 1512.7 485.8Q1519.8 472.8 1532.5 465.8Q1545.2 458.8 1561.6 458.8Z";
  const BAR = { x: 713.8, y: 624.0, w: 899.2, h: 12.0 };

  // Cadena cinemática ajustada al logo: largo de cada segmento y su ángulo en la
  // sentadilla (grados desde la vertical, + hacia adelante). Con s = 1 reproduce el logo.
  const P = k => LOGO[k];
  const seg = (a, b) => { const dx = P(b)[0] - P(a)[0], dy = P(b)[1] - P(a)[1];
    return { len: Math.hypot(dx, dy), ang: Math.atan2(dx, -dy) * 180 / Math.PI }; };
  const CH = { shin: seg("A", "K"), thigh: seg("K", "H"), trunk: seg("H", "S"), head: seg("S", "Hd"), arm: seg("S", "W") };
  const STAND = { shin: 0, thigh: 0, trunk: 3, head: 3, arm: 90 };
  const step = (p, c, deg) => [p[0] + c.len * Math.sin(rad(deg)), p[1] - c.len * Math.cos(rad(deg))];
  function pose(s) {
    if (s >= 1) { const o = {}; for (const k in LOGO) o[k] = LOGO[k].slice(0, 2); return o; }
    const a = k => lerp(STAND[k], CH[k].ang, s);
    const A = P("A").slice(0, 2), T = P("T").slice(0, 2);
    const K = step(A, CH.shin, a("shin")), H = step(K, CH.thigh, a("thigh"));
    const S = step(H, CH.trunk, a("trunk")), Hd = step(S, CH.head, a("head")), W = step(S, CH.arm, a("arm"));
    return { Hd, S, W, H, K, A, T };
  }

  // Encuadres [x, y, ancho, alto]: logo fijo (como el archivo oficial) y animado (cabe de pie)
  const BOX = [370, 310, 1255, 385];
  const BOX_ANIM = [370, 125, 1255, 570];
  const FIG_W = 300;   // ancho del isotipo solo (word:false)

  // Ciclo de 6 s: sentadilla del logo (3,6 s) → sube (0,9 s) → de pie (0,4 s) → baja (0,9 s) → sentadilla
  const CYCLE = 6;
  function phase(t) {
    const c = t % CYCLE, ease = x => 0.5 - 0.5 * Math.cos(Math.PI * x);
    if (c < 3.6) return 1;
    if (c < 4.5) return 1 - ease((c - 3.6) / 0.9);
    if (c < 4.9) return 0;
    if (c < 5.8) return ease((c - 4.9) / 0.9);
    return 1;
  }

  function el(tag, attrs, parent) {
    const e = document.createElementNS(NS, tag);
    for (const k in attrs) e.setAttribute(k, attrs[k]);
    if (parent) parent.appendChild(e);
    return e;
  }

  function build(size, animate, word) {
    const box = (animate ? BOX_ANIM : BOX).slice();
    if (!word) box[2] = FIG_W;
    const u = size / BOX[3];                           // px por unidad del logo
    const svg = el("svg", { viewBox: box.join(" "), width: (box[2] * u).toFixed(1), height: (box[3] * u).toFixed(1),
                            role: "img", "aria-label": "BioMetric" });
    const fig = el("g", { class: "bm-fig" }, svg);
    const gd = el("g", { fill: "var(--bm-ink)" }, fig), gj = el("g", { fill: "var(--bm-green)" }, fig);
    let n = 0;
    const dots = SEGS.map(([, , k]) => Array.from({ length: k }, () => {
      const c = el("circle", { r: DOT_R }, gd); c.style.animationDelay = (0.02 * n++) + "s"; return c; }));
    const joints = Object.keys(LOGO).map(k => {
      const c = el("circle", { r: LOGO[k][2] }, gj); c.style.animationDelay = (0.02 * n++) + "s"; return [k, c]; });
    svg.setPose = s => {
      const p = pose(s);
      SEGS.forEach(([a, b, k], i) => dots[i].forEach((c, j) => {
        const f = (j + 1) / (k + 1);
        c.setAttribute("cx", lerp(p[a][0], p[b][0], f).toFixed(1)); c.setAttribute("cy", lerp(p[a][1], p[b][1], f).toFixed(1));
      }));
      joints.forEach(([k, c]) => { c.setAttribute("cx", p[k][0].toFixed(1)); c.setAttribute("cy", p[k][1].toFixed(1)); });
    };
    if (word) {
      const wd = el("g", { class: "bm-wd" }, svg);
      el("path", { class: "bm-bio", d: BIO, fill: "var(--bm-ink)" }, wd);
      el("path", { class: "bm-met", d: METRIC, fill: "var(--bm-ink)" }, wd);
      el("rect", { class: "bm-bar", x: BAR.x, y: BAR.y, width: BAR.w, height: BAR.h, rx: BAR.h / 2, fill: "var(--bm-green)" }, svg);
    }
    return { svg, u, box };
  }

  window.BMLogo = {
    mount(host, opt = {}) {
      const size = opt.size || 40, word = opt.word !== false;
      const root = document.createElement("div"); root.className = "bm-logo" + (opt.animate ? " bm-anim" : "");
      const { svg, u, box } = build(size, !!opt.animate, word);
      root.appendChild(svg);
      svg.setPose(opt.animate ? 1 : (opt.pose ?? 1));
      if (word && opt.tagline) {
        const t = document.createElement("div"); t.className = "bm-tag"; t.textContent = opt.tagline;
        t.style.fontSize = Math.max(10, 30 * u) + "px";
        t.style.marginLeft = ((BAR.x - box[0]) * u) + "px"; t.style.marginTop = (10 * u) + "px";
        root.appendChild(t);
      }
      host.innerHTML = ""; host.appendChild(root);
      if (opt.animate) {
        const t0 = performance.now(); let alive = true, lastDip = -1;
        const loop = now => {
          if (!alive || !root.isConnected) return;
          const t = (now - t0) / 1000 - 1.6;        // espera a que entre el logo completo
          svg.setPose(t > 0 ? phase(t) : 1);
          const cyc = t > 0 ? Math.floor(t / CYCLE) : -1;
          if (word && t > 0 && (t % CYCLE) > 5.5 && cyc !== lastDip) {   // el nombre "baja" con la sentadilla
            lastDip = cyc; root.classList.remove("dip"); void root.offsetWidth; root.classList.add("dip");
          }
          requestAnimationFrame(loop);
        };
        requestAnimationFrame(loop);
        root.stop = () => { alive = false; };
      }
      return root;
    },
  };
})();
