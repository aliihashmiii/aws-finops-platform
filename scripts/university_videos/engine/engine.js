/* Lesson video engine. The renderer loads a timeline, then calls
   window.__render(t) once per frame and takes a screenshot, so every frame is
   a pure function of time: no CSS animations, no timers, fully repeatable. */
(function () {
  const clamp = (v, a = 0, b = 1) => Math.max(a, Math.min(b, v));
  const E = {
    outExpo: p => (p >= 1 ? 1 : 1 - Math.pow(2, -10 * p)),
    outCubic: p => 1 - Math.pow(1 - p, 3),
    outQuint: p => 1 - Math.pow(1 - p, 5),
    inOut: p => (p < .5 ? 4 * p * p * p : 1 - Math.pow(-2 * p + 2, 3) / 2),
    outBack: p => { const c1 = 1.5, c3 = c1 + 1; return 1 + c3 * Math.pow(p - 1, 3) + c1 * Math.pow(p - 1, 2); },
  };
  const prog = (lt, at, dur) => clamp((lt - at) / dur);
  const OUT = 0.5, IN = 0.6;

  function h(tag, cls, html, parent) {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    if (html != null) e.innerHTML = html;
    if (parent) parent.appendChild(e);
    return e;
  }
  const esc = s => String(s == null ? "" : s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
  const rich = s => esc(s).replace(/\*\*(.+?)\*\*/g, "<b>$1</b>").replace(/\*(.+?)\*/g, "<em>$1</em>");
  const icon = (name, sw) => `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="${sw || 1.9}" stroke-linecap="round" stroke-linejoin="round">${(window.ICONS || {})[name] || (window.ICONS || {})["sparkles"] || ""}</svg>`;

  function show(el, p, o = {}) {
    if (!el) return;
    const y = (o.y == null ? 22 : o.y) * (1 - p), x = (o.x || 0) * (1 - p);
    const sc = o.s != null ? o.s + (1 - o.s) * p : 1, b = (o.blur == null ? 6 : o.blur) * (1 - clamp(p));
    el.style.opacity = clamp(o.op != null ? o.op * p : p);
    el.style.transform = `${el.dataset.base || ""} translate(${x.toFixed(2)}px,${y.toFixed(2)}px) scale(${sc.toFixed(4)})`;
    el.style.filter = b > 0.08 ? `blur(${b.toFixed(2)}px)` : "none";
  }
  const pop = (el, lt, at, o) => show(el, E.outExpo(prog(lt, at, (o && o.d) || 0.75)), o);

  /* words that slide up inside a mask, one after another */
  function maskWords(el, text) {
    const html = rich(text);
    const tmp = document.createElement("div"); tmp.innerHTML = html;
    const spans = [];
    function walk(node, wrapTag) {
      const frag = document.createDocumentFragment();
      node.childNodes.forEach(n => {
        if (n.nodeType === 3) {
          n.textContent.split(/(\s+)/).forEach(part => {
            if (!part) return;
            if (/^\s+$/.test(part)) { frag.appendChild(document.createTextNode(" ")); return; }
            const m = document.createElement("span"); m.className = "mask";
            const inner = document.createElement(wrapTag || "span"); inner.textContent = part;
            const s = document.createElement("span"); s.appendChild(inner); m.appendChild(s); spans.push(s); frag.appendChild(m);
          });
        } else if (n.nodeType === 1) {
          frag.appendChild(walk(n, n.tagName.toLowerCase()));
        }
      });
      return frag;
    }
    el.innerHTML = ""; el.appendChild(walk(tmp));
    return spans;
  }
  function revealWords(spans, lt, at, stagger, dur) {
    spans.forEach((s, i) => {
      const p = E.outExpo(prog(lt, at + i * (stagger || 0.045), dur || 0.8));
      s.style.transform = `translateY(${((1 - p) * 105).toFixed(2)}%)`;
      s.style.opacity = clamp(p * 1.6);
    });
  }

  /* count-up numbers: "$2,000,000,000", "98%", "$0.84", "1,200 bps", "33x" */
  function parseNum(str) {
    const m = String(str).match(/^([^\d\-]*)(-?[\d,]*\.?\d+)(.*)$/);
    if (!m) return null;
    const raw = m[2], dec = raw.includes(".") ? raw.split(".")[1].length : 0;
    return { pre: m[1], val: parseFloat(raw.replace(/,/g, "")), dec, comma: raw.includes(",") || Math.abs(parseFloat(raw.replace(/,/g, ""))) >= 10000, suf: m[3] };
  }
  function fmtNum(n, v) {
    let s = v.toFixed(n.dec);
    if (n.comma) { const [a, b] = s.split("."); s = a.replace(/\B(?=(\d{3})+(?!\d))/g, ",") + (b ? "." + b : ""); }
    return n.pre + s + n.suf;
  }
  function countUp(el, str, lt, at, dur) {
    const n = parseNum(str);
    if (!n) { el.innerHTML = rich(str); return; }
    const p = E.outExpo(prog(lt, at, dur || 1.6));
    el.textContent = p >= 1 ? str : fmtNum(n, n.val * p);
  }

  /* shrink a big number until its final text fits */
  function fitText(el, text, maxW) {
    el.textContent = text; let fs = parseFloat(getComputedStyle(el).fontSize);
    el.style.display = "inline-block"; el.style.whiteSpace = "nowrap";
    let guard = 0; while (el.scrollWidth > maxW && fs > 24 && guard++ < 60) { fs -= 3; el.style.fontSize = fs + "px"; }
    el.style.display = ""; el.textContent = "";
  }

  /* isometric art */
  function makeArt(parent, spec, rect, links) {
    const box = h("div", "art", null, parent);
    Object.assign(box.style, { left: rect[0] + "px", top: rect[1] + "px", width: rect[2] + "px", height: rect[3] + "px" });
    const kit = window.IsoKit.Iso(rect[4] || 46);
    const r = kit.build(spec, links);
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("width", rect[2]); svg.setAttribute("height", rect[3]);
    svg.setAttribute("preserveAspectRatio", "xMidYMid meet");
    svg.innerHTML = r.svg; box.appendChild(svg);
    const bb = svg.querySelector(".iso-root").getBBox(), pad = 24;
    const vb = [bb.x - pad, bb.y - pad, bb.width + pad * 2, bb.height + pad * 2];
    svg.setAttribute("viewBox", vb.join(" "));
    const k = Math.min(rect[2] / vb[2], rect[3] / vb[3]);
    const ox = (rect[2] - vb[2] * k) / 2 - vb[0] * k, oy = (rect[3] - vb[3] * k) / 2 - vb[1] * k;
    const groups = [...svg.querySelectorAll(".iso-o")];
    return {
      box, svg, groups, k,
      anchors: r.anchors.map(a => a && [a[0] * k + ox, a[1] * k + oy]),
      leds: [...svg.querySelectorAll(".led")], glows: [...svg.querySelectorAll(".glow")], rotors: [...svg.querySelectorAll(".rotor")],
      coins: [...svg.querySelectorAll(".coin")], toks: [...svg.querySelectorAll(".tok")], floats: [...svg.querySelectorAll(".float")], links: [...svg.querySelectorAll(".iso-link")],
    };
  }
  function animArt(a, lt, start, stagger, dur) {
    if (!a) return;
    a.groups.forEach((g, i) => {
      const isGround = g.dataset.name === "platform";
      const t0 = (start || 0.1) + (isGround ? 0 : 0.18 + i * (stagger || 0.08));
      const p = prog(lt, t0, isGround ? 0.9 : 0.75), e = isGround ? E.outExpo(p) : E.outBack(p);
      g.setAttribute("transform", `translate(0 ${((1 - e) * (isGround ? 24 : 46)).toFixed(2)})`);
      g.style.opacity = clamp(p * 1.8);
    });
    a.leds.forEach(l => { const ph = +l.dataset.ph; l.style.opacity = (0.35 + 0.65 * (0.5 + 0.5 * Math.sin(2 * Math.PI * (lt * 0.7 + ph)))).toFixed(3); });
    a.glows.forEach(g => { g.style.opacity = (0.65 + 0.35 * Math.sin(lt * 2.4)).toFixed(3); });
    a.rotors.forEach(r => r.setAttribute("transform", `rotate(${(lt * 70) % 360} ${r.dataset.cx} ${r.dataset.cy})`));
    a.floats.forEach((f, i) => f.setAttribute("transform", `translate(0 ${(Math.sin(lt * 0.9 + i) * 4).toFixed(2)})`));
    a.toks.forEach(t => { const k = +t.dataset.k; t.setAttribute("transform", `translate(0 ${(Math.sin(lt * 2.2 + k * 0.8) * 3).toFixed(2)})`); });
    a.coins.forEach(c => { const k = +c.dataset.k; const p = E.outCubic(prog(lt, (start || 0.1) + 0.45 + k * 0.07, 0.45)); c.setAttribute("transform", `translate(0 ${((1 - p) * -60).toFixed(2)})`); c.style.opacity = clamp(p * 2); });
    a.links.forEach((l, i) => { l.style.strokeDashoffset = (-lt * 38).toFixed(1); l.style.opacity = clamp(prog(lt, (start || 0.1) + 0.9 + i * 0.2, 0.6)); });
    const cam = clamp(lt / 14);
    a.box.style.transform = `scale(${(1 + 0.035 * E.inOut(cam)).toFixed(4)})`;
  }
  function artRect(d, def) { return d.artrect ? d.artrect.split(",").map(Number) : def; }

  const beats = (s) => (s.items || []).map(it => it.t - s.start);
  const itemAt = (s, i) => (s.items[i] ? s.items[i].t - s.start : 1e9);

  /* ---------- scenes ---------- */
  const S = {};

  S.hook = {
    build(s, root) {
      const d = s.data, pad = h("div", "pad hook", null, root); s.r = { pad };
      const left = h("div", null, null, pad); left.style.position = "absolute"; left.style.left = "0"; left.style.top = "70px"; left.style.width = d.art ? "640px" : "100%";
      s.r.eb = h("div", "eyebrow", icon(d.icon || "sparkles") + esc(d.kicker || ""), left);
      s.r.stat = h("div", "stat num gradtext", "", left);
      if (!d.stat) s.r.stat.style.display = "none"; else fitText(s.r.stat, d.stat, d.art ? 600 : 1100);
      s.r.label = h("div", "label", "", left); s.r.lw = maskWords(s.r.label, d.label || "");
      if (!d.stat) { s.r.label.style.fontSize = "58px"; s.r.label.style.fontWeight = "800"; s.r.label.style.letterSpacing = "-.035em"; s.r.label.style.color = "var(--ink)"; s.r.label.style.lineHeight = "1.05"; s.r.label.style.maxWidth = "640px"; }
      s.r.rule = h("div", "rule", null, left);
      s.r.subs = h("div", "subs", null, left);
      s.r.items = (s.items || []).map(it => h("div", null, icon(it.icon || "arrow-right", 2).replace("<svg", '<svg style="width:20px;height:20px;flex:none;color:var(--amber);transform:translateY(3px)"') + `<span>${rich(it.label)}</span>`, s.r.subs));
      if (d.art) s.r.art = makeArt(pad, d.art, artRect(d, [620, 10, 520, 560, 50]), d.links ? JSON.parse(d.links) : null);
    },
    update(s, lt) {
      const r = s.r; pop(r.eb, lt, 0.05);
      show(r.stat, E.outExpo(prog(lt, 0.2, 0.9)), { y: 30, blur: 10 }); countUp(r.stat, s.data.stat || "", lt, 0.2, 1.8);
      revealWords(r.lw, lt, s.data.stat ? 0.75 : 0.2, 0.05);
      r.rule.style.width = (240 * E.outExpo(prog(lt, 1.0, 1.2))).toFixed(1) + "px";
      r.items.forEach((e, i) => pop(e, lt, itemAt(s, i)));
      animArt(r.art, lt, 0.05, 0.08);
    },
  };

  S.title = {
    build(s, root) {
      const d = s.data, m = TL.meta, pad = h("div", "pad title-card", null, root); s.r = {};
      const left = h("div", null, null, pad); Object.assign(left.style, { position: "absolute", left: "0", top: "86px", width: "660px" });
      s.r.code = h("div", "code", `<span class="chip amber">${esc(m.code)}</span><span class="chip">Lesson ${esc(m.n)} of ${esc(m.of)}</span>`, left);
      const t = h("div", "title", null, left); const L = (d.title || m.title).length;
      if (L > 44) t.style.fontSize = "56px"; if (L > 62) t.style.fontSize = "48px";
      s.r.tw = maskWords(t, d.title || m.title);
      s.r.sub = h("div", "sub", rich(d.sub || m.course), left);
      s.r.brand = h("div", "brand", "Ali Hashmi Personal University", pad);
      if (d.art) s.r.art = makeArt(pad, d.art, artRect(d, [640, 20, 500, 540, 48]), d.links ? JSON.parse(d.links) : null);
    },
    update(s, lt) {
      const r = s.r; pop(r.code, lt, 0.05); revealWords(r.tw, lt, 0.2, 0.06, 0.9); pop(r.sub, lt, 0.9); pop(r.brand, lt, 1.2, { y: 0 });
      animArt(r.art, lt, 0.1, 0.09);
    },
  };

  S.case = {
    build(s, root) {
      const d = s.data, pad = h("div", "pad casefile", null, root); s.r = {};
      s.r.eb = h("div", "eyebrow", icon("building-2") + "Inside real companies", pad);
      const g = h("div", "grid", null, pad), L = h("div", null, null, g), R = h("div", null, null, g);
      const co = h("div", "company", null, L); if ((d.company || "").length > 14) co.style.fontSize = "60px"; if ((d.company || "").length > 22) co.style.fontSize = "48px";
      s.r.cw = maskWords(co, d.company || "");
      s.r.meta = h("div", "meta", `<span class="chip amber">${esc(d.year || "")}</span><span class="chip">${icon(d.kindicon || "file-text").replace("<svg", '<svg style="width:15px;height:15px"')}${esc(d.kind || "")}</span>`, L);
      s.r.head = h("div", "headline", rich(d.headline || ""), L);
      if (d.art !== "none") s.r.art = makeArt(pad, d.art || "platform@0,0 w=5 d=3; building@0.4,0.5 h=3.2; server@2.3,0.5; server@3.5,0.5 h=1.6; coins@2.8,2.4 n=5; coins@3.9,2.3 n=3", artRect(d, [0, 330, 520, 190, 30]));
      if (d.stat) {
        s.r.sc = h("div", "card statcard", null, R);
        s.r.sv = h("div", "v num gradtext", "", s.r.sc); h("div", "l", rich(d.statlabel || ""), s.r.sc); fitText(s.r.sv, d.stat, 460);
      }
      const f = h("div", "facts", null, R);
      s.r.facts = (s.items || []).map(it => h("div", "fact", `<div class="b">${icon(it.icon || "check", 2.4)}</div><div class="x">${rich(it.label)}</div>`, f));
      s.r.src = h("div", "source", `${icon("file-search")}<span class="k">SOURCE</span><span class="s">${esc(d.source || "")}</span><span class="u">${esc(d.domain || "")}</span>`, pad);
      if ((d.source || "").length > 78) { const ss = s.r.src.querySelector(".s"); ss.style.whiteSpace = "normal"; ss.style.fontSize = "14px"; ss.style.lineHeight = "1.3"; s.r.src.style.height = "62px"; }
    },
    update(s, lt) {
      const r = s.r; pop(r.eb, lt, 0.05); revealWords(r.cw, lt, 0.15, 0.06, 0.9); pop(r.meta, lt, 0.55); pop(r.head, lt, 0.8);
      if (r.sc) { pop(r.sc, lt, 0.5, { y: 30 }); countUp(r.sv, s.data.stat, lt, 0.7, 1.8); }
      r.facts.forEach((e, i) => pop(e, lt, itemAt(s, i), { x: 24, y: 0 }));
      pop(r.src, lt, 1.2, { y: 14 });
      animArt(r.art, lt, 1.0, 0.07);
    },
  };

  S.iso = {
    build(s, root) {
      const d = s.data, pad = h("div", "pad", null, root); s.r = {};
      s.r.eb = h("div", "eyebrow", icon(d.icon || "layers") + esc(d.kicker || ""), pad);
      s.r.h = h("div", "h2", rich(d.title || ""), pad);
      s.r.art = makeArt(pad, d.art || "platform@0,0", artRect(d, [120, 120, 900, 460, 44]), d.links ? JSON.parse(d.links) : null);
      const ov = document.createElementNS("http://www.w3.org/2000/svg", "svg");
      ov.setAttribute("width", s.r.art.box.style.width); ov.setAttribute("height", s.r.art.box.style.height);
      Object.assign(ov.style, { position: "absolute", left: 0, top: 0, overflow: "visible", pointerEvents: "none" }); s.r.art.box.appendChild(ov);
      s.r.labels = (s.items || []).map(it => {
        const a = s.r.art.anchors[+it.at || 0] || [450, 230];
        const dx = +(it.dx || 0), dy = +(it.dy || -70);
        let lx = a[0] + dx, ly = a[1] + dy;
        const lab = h("div", "isolabel", `<div class="card"><div class="ic">${icon(it.icon || "tag", 2)}</div><div><div class="t">${rich(it.label)}</div>${it.detail ? `<div class="d">${rich(it.detail)}</div>` : ""}</div></div>`, s.r.art.box);
        const bw = lab.offsetWidth, bh = lab.offsetHeight, AW = parseFloat(s.r.art.box.style.width), AH = parseFloat(s.r.art.box.style.height);
        lx = Math.max(bw / 2 - 100, Math.min(AW + 100 - bw / 2, lx)); ly = Math.max(bh - 10, Math.min(AH + 40, ly));
        lab.style.left = lx + "px"; lab.style.top = ly + "px"; lab.dataset.base = "translate(-50%, -100%)";
        const len = Math.hypot(lx - a[0], ly - a[1]);
        ov.insertAdjacentHTML("beforeend", `<line x1="${a[0]}" y1="${a[1]}" x2="${lx}" y2="${ly - 2}" stroke="#d99a2b" stroke-width="1.6" stroke-dasharray="${len} ${len}" stroke-dashoffset="${len}" opacity=".85"/><circle cx="${a[0]}" cy="${a[1]}" r="5" fill="#d99a2b" opacity="0"/>`);
        const lines = ov.querySelectorAll("line"), dots = ov.querySelectorAll("circle");
        return { lab, ln: lines[lines.length - 1], dot: dots[dots.length - 1], len };
      });
    },
    update(s, lt) {
      const r = s.r; pop(r.eb, lt, 0.05); pop(r.h, lt, 0.15);
      animArt(r.art, lt, 0.2, 0.07);
      r.labels.forEach((L, i) => { const at = itemAt(s, i); pop(L.lab, lt, at + 0.2, { y: 14, s: .92 }); L.ln.setAttribute("stroke-dashoffset", (L.len * (1 - E.outExpo(prog(lt, at, .6)))).toFixed(1)); L.dot.setAttribute("opacity", clamp(prog(lt, at, .25)).toFixed(2)); });
    },
  };

  S.flow = {
    build(s, root) {
      const d = s.data, pad = h("div", "pad flow", null, root); s.r = {};
      s.r.eb = h("div", "eyebrow", icon(d.icon || "workflow") + esc(d.kicker || "How it works"), pad);
      s.r.h = h("div", "h2", rich(d.title || ""), pad);
      const row = h("div", "row", null, pad); const n = (s.items || []).length;
      s.r.nodes = (s.items || []).map((it, i) => {
        const c = h("div", "card node", `<div class="iconbub">${icon(it.icon || "circle-check")}</div><div class="n">STEP ${String(i + 1).padStart(2, "0")}</div><div class="t">${rich(it.label)}</div>${it.detail ? `<div class="d">${rich(it.detail)}</div>` : ""}<div class="ring"></div>`, row);
        if (n >= 5) { c.querySelector(".t").style.fontSize = "20px"; const dd = c.querySelector(".d"); if (dd) dd.style.fontSize = "15px"; c.style.padding = "20px 16px"; }
        return c;
      });
      s.r.arrows = [];
      for (let i = 0; i < n - 1; i++) {
        const a = h("div", null, icon("chevrons-right", 2.2), row);
        Object.assign(a.style, { position: "absolute", top: "40px", width: "26px", height: "26px", color: "var(--amber)" });
        s.r.arrows.push(a);
      }
      s.r.row = row;
      const hh = row.offsetHeight; row.style.top = Math.round(Math.max(180, 150 + (430 - hh) / 2)) + "px";
    },
    update(s, lt) {
      const r = s.r; pop(r.eb, lt, 0.05); pop(r.h, lt, 0.15);
      r.nodes.forEach((c, i) => {
        const at = itemAt(s, i); pop(c, lt, at, { y: 34 });
        const next = itemAt(s, i + 1); const on = lt >= at && lt < next + 0.3 ? 1 : 0;
        const ring = c.querySelector(".ring"); ring.style.opacity = (on * E.outCubic(prog(lt, at, .4)) * (1 - prog(lt, next, .5))).toFixed(3);
      });
      r.arrows.forEach((a, i) => {
        const L = r.nodes[i], R = r.nodes[i + 1];
        a.style.left = (L.offsetLeft + L.offsetWidth + (R.offsetLeft - L.offsetLeft - L.offsetWidth) / 2 - 13) + "px";
        const at = itemAt(s, i + 1) - 0.15; a.style.opacity = clamp(prog(lt, at, .4)); a.style.transform = `translateX(${((1 - E.outExpo(prog(lt, at, .6))) * -10).toFixed(2)}px)`;
      });
    },
  };

  const SERIES = ["#2f7fe0", "#0f9f8c", "#6d5ce8", "#d63f86", "#1f9d55", "#d2543f"];
  function barColor(it, i, n, d) {
    if (it.c) return window.IsoKit.PAL[it.c] || it.c;
    if (d.hl != null) return (+d.hl === i) ? "#d99a2b" : "#5b78c9";
    return i === n - 1 ? "#d99a2b" : "#5b78c9";
  }

  S.bars = {
    build(s, root) {
      const d = s.data, pad = h("div", "pad", null, root); s.r = {};
      s.r.eb = h("div", "eyebrow", icon(d.icon || "chart-column") + esc(d.kicker || "By the numbers"), pad);
      s.r.h = h("div", "h2", rich(d.title || ""), pad);
      const items = s.items || [], n = items.length, max = Math.max(...items.map(i => Math.abs(parseFloat(String(i.value).replace(/[^\d.\-]/g, "")) || 0)), 1);
      s.r.max = max;
      if (d.h) {
        const wrap = h("div", "hbar", null, pad); Object.assign(wrap.style, { position: "absolute", left: 0, right: 0, top: "170px" });
        s.r.rows = items.map((it, i) => {
          const row = h("div", "row", `<div class="lab"><span class="ic">${icon(it.icon || "circle-dollar-sign")}</span><span>${rich(it.label)}</span></div><div class="track"><div class="fill"></div><div class="val"></div></div>`, wrap);
          const f = row.querySelector(".fill"); f.style.background = `linear-gradient(90deg, ${barColor(it, i, n, d)}cc, ${barColor(it, i, n, d)})`;
          return row;
        });
      } else {
        const ch = h("div", "chart", null, pad); s.r.ch = ch;
        const W = 1136, H = 420, base = 330, bw = Math.min(150, (W - 200) / n - 50), gap = (W - n * bw) / (n + 1);
        s.r.geo = { base, bw, gap, top: 40 };
        ch.innerHTML = `<svg width="${W}" height="${H}"><line class="axis" x1="40" x2="${W - 40}" y1="${base}" y2="${base}"/>` +
          [0.25, 0.5, 0.75, 1].map(f => `<line class="grid" x1="40" x2="${W - 40}" y1="${base - (base - 40) * f}" y2="${base - (base - 40) * f}" stroke-dasharray="3 7"/>`).join("") +
          `<defs>${items.map((it, i) => `<linearGradient id="bg${s.idx}_${i}" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="${barColor(it, i, n, d)}"/><stop offset="1" stop-color="${barColor(it, i, n, d)}" stop-opacity=".55"/></linearGradient>`).join("")}</defs>` +
          items.map((it, i) => `<rect class="bar" x="${gap + i * (bw + gap)}" y="${base}" width="${bw}" height="0" rx="12" fill="url(#bg${s.idx}_${i})"/>`).join("") + `</svg>`;
        s.r.bars = [...ch.querySelectorAll(".bar")];
        s.r.vals = items.map((it, i) => { const v = h("div", "barval", "", ch); v.style.left = (gap + i * (bw + gap) + bw / 2) + "px"; return v; });
        s.r.labs = items.map((it, i) => { const l = h("div", "barlabel", `${it.icon ? `<div class="ic">${icon(it.icon)}</div>` : ""}<div class="t">${rich(it.label)}</div>`, ch); Object.assign(l.style, { left: (gap + i * (bw + gap) + bw / 2) + "px", top: (base + 16) + "px", width: (bw + gap - 12) + "px" }); l.dataset.base = "translateX(-50%)"; return l; });
      }
      if (d.note) { s.r.note = h("div", "note", rich(d.note), pad); const np = d.notepos || (d.h ? "br" : "tl"); Object.assign(s.r.note.style, { tl: { left: "40px", top: "150px" }, tr: { right: "20px", top: "150px" }, br: { right: "0", bottom: "0" }, bl: { left: "0", bottom: "0" } }[np]); }
    },
    update(s, lt) {
      const r = s.r, d = s.data; pop(r.eb, lt, 0.05); pop(r.h, lt, 0.15);
      (s.items || []).forEach((it, i) => {
        const at = itemAt(s, i), p = E.outExpo(prog(lt, at, 1.2)), v = Math.abs(parseFloat(String(it.value).replace(/[^\d.\-]/g, "")) || 0);
        const shown = fmtVal(it, d, p);
        if (d.h) {
          const row = r.rows[i]; pop(row, lt, at - 0.05, { x: -20, y: 0 });
          const f = row.querySelector(".fill"), val = row.querySelector(".val"); const w = 80 * (v / r.max) * p;
          f.style.width = w.toFixed(2) + "%"; val.style.left = `calc(${w.toFixed(2)}% + 14px)`; val.textContent = shown; val.style.opacity = clamp(p * 2);
        } else {
          const g = r.geo, hgt = (g.base - g.top) * (v / r.max) * p;
          r.bars[i].setAttribute("y", (g.base - hgt).toFixed(2)); r.bars[i].setAttribute("height", hgt.toFixed(2));
          r.vals[i].style.top = (g.base - hgt - 10) + "px"; r.vals[i].textContent = shown; r.vals[i].style.opacity = clamp(p * 2);
          pop(r.labs[i], lt, at, { y: 10 });
        }
      });
      if (r.note) pop(r.note, lt, Math.min(s.marks && s.marks.after != null ? s.marks.after - s.start : itemAt(s, (s.items || []).length - 1) + 1.2, (s.end - s.start) - 2.2), { y: 16, s: .94 });
    },
  };
  function fmtVal(it, d, p) {
    const str = it.show || ((d.pre || "") + it.value + (d.unit || ""));
    const n = parseNum(str); if (!n) return str;
    return p >= 1 ? str : fmtNum(n, n.val * p);
  }

  S.line = {
    build(s, root) {
      const d = s.data, pad = h("div", "pad", null, root); s.r = {};
      s.r.eb = h("div", "eyebrow", icon(d.icon || "chart-line") + esc(d.kicker || "The trend"), pad);
      s.r.h = h("div", "h2", rich(d.title || ""), pad);
      const pts = String(d.points).split(",").map(Number), xl = (d.xlabels || "").split(",");
      const W = 1136, H = 410, x0 = 70, x1 = W - 60, y0 = 350, y1 = 40;
      const mn = d.min != null ? +d.min : Math.min(...pts) * 0.9, mx = d.max != null ? +d.max : Math.max(...pts) * 1.08;
      const X = i => x0 + (x1 - x0) * i / (pts.length - 1), Y = v => y0 - (y0 - y1) * (v - mn) / (mx - mn);
      const path = pts.map((v, i) => `${i ? "L" : "M"}${X(i).toFixed(1)},${Y(v).toFixed(1)}`).join(" ");
      const ch = h("div", "chart", null, pad);
      ch.innerHTML = `<svg width="${W}" height="${H}"><defs><linearGradient id="la${s.idx}" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#d99a2b" stop-opacity=".35"/><stop offset="1" stop-color="#d99a2b" stop-opacity="0"/></linearGradient>` +
        `<clipPath id="lc${s.idx}"><rect x="0" y="0" width="0" height="${H}"/></clipPath></defs>` +
        [0, .25, .5, .75, 1].map(f => `<line class="grid" x1="${x0}" x2="${x1}" y1="${y0 - (y0 - y1) * f}" y2="${y0 - (y0 - y1) * f}" stroke-dasharray="3 7"/>`).join("") +
        `<line class="axis" x1="${x0}" x2="${x1}" y1="${y0}" y2="${y0}"/>` +
        xl.map((l, i) => l ? `<text x="${X(i)}" y="${y0 + 30}" text-anchor="middle" font-size="15">${esc(l)}</text>` : "").join("") +
        `<g clip-path="url(#lc${s.idx})"><path d="${path} L${X(pts.length - 1)},${y0} L${x0},${y0} Z" fill="url(#la${s.idx})"/><path d="${path}" fill="none" stroke="#d99a2b" stroke-width="4" stroke-linejoin="round" stroke-linecap="round"/></g></svg>`;
      s.r.clip = ch.querySelector(`#lc${s.idx} rect`); s.r.W = W;
      s.r.ann = (s.items || []).map(it => {
        const i = +it.at; const dot = h("div", null, null, ch);
        Object.assign(dot.style, { position: "absolute", left: (X(i) - 9) + "px", top: (Y(pts[i]) - 9) + "px", width: "18px", height: "18px", borderRadius: "50%", background: "#d99a2b", boxShadow: "0 0 0 6px rgba(246,185,74,.2), 0 0 24px rgba(246,185,74,.7)" });
        const lab = h("div", "note", rich(it.label), ch);
        const right = X(i) > W * 0.62; Object.assign(lab.style, { top: Math.max(0, Y(pts[i]) - 86 + (+it.dy || 0)) + "px", [right ? "right" : "left"]: (right ? W - X(i) + 16 : X(i) + 16) + "px" });
        return { dot, lab };
      });
    },
    update(s, lt) {
      const r = s.r; pop(r.eb, lt, 0.05); pop(r.h, lt, 0.15);
      const st = s.data.drawat != null ? +s.data.drawat : 0.5; r.clip.setAttribute("width", (r.W * E.inOut(prog(lt, st, +(s.data.drawdur || 2.6)))).toFixed(1));
      r.ann.forEach((a, i) => { const at = itemAt(s, i); pop(a.dot, lt, at, { y: 0, s: .2, blur: 0 }); pop(a.lab, lt, at + 0.1, { y: 12 }); });
    },
  };


  S.layers = {
    build(s, root) {
      const d = s.data, pad = h("div", "pad", null, root); s.r = {};
      s.r.eb = h("div", "eyebrow", icon(d.icon || "layers") + esc(d.kicker || ""), pad);
      s.r.h = h("div", "h2", rich(d.title || ""), pad);
      const u = String(d.points).split(",").map(Number), cuts = String(d.cuts || "").split(",").map(Number);
      const W = 760, H = 400, x0 = 40, x1 = W - 10, y0 = 370, y1 = 20, mx = (d.max != null ? +d.max : Math.max(...u) * 1.1);
      const X = i => x0 + (x1 - x0) * i / (u.length - 1), Y = v => y0 - (y0 - y1) * v / mx;
      const levels = [0, ...cuts, 1e9], cols = (d.colors || "#d99a2b,#0f9f8c,#ff7a6b").split(",");
      const ch = h("div", null, null, pad); Object.assign(ch.style, { position: "absolute", left: "0", top: "150px", width: W + "px", height: H + "px" });
      let svg = `<svg width="${W}" height="${H}"><defs>`;
      const nb = levels.length - 1;
      for (let k = 0; k < nb; k++) svg += `<clipPath id="lyc${s.idx}_${k}"><rect x="0" y="0" width="0" height="${H}"/></clipPath><linearGradient id="lyg${s.idx}_${k}" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="${cols[k]}" stop-opacity=".95"/><stop offset="1" stop-color="${cols[k]}" stop-opacity=".55"/></linearGradient>`;
      svg += `</defs>` + [.25, .5, .75, 1].map(f => `<line x1="${x0}" x2="${x1}" y1="${y0 - (y0 - y1) * f}" y2="${y0 - (y0 - y1) * f}" stroke="rgba(70,48,16,.08)" stroke-dasharray="3 7"/>`).join("");
      for (let k = 0; k < nb; k++) {
        const lo = levels[k], hi = levels[k + 1];
        const top = u.map((v, i) => `${X(i).toFixed(1)},${Y(Math.min(v, hi)).toFixed(1)}`), bot = u.map((v, i) => `${X(i).toFixed(1)},${Y(Math.min(v, lo)).toFixed(1)}`).reverse();
        svg += `<polygon clip-path="url(#lyc${s.idx}_${k})" points="${top.concat(bot).join(" ")}" fill="url(#lyg${s.idx}_${k})"/>`;
      }
      svg += `<polyline points="${u.map((v, i) => `${X(i).toFixed(1)},${Y(v).toFixed(1)}`).join(" ")}" fill="none" stroke="#fff" stroke-opacity=".85" stroke-width="2.5" stroke-linejoin="round" class="uline" stroke-dasharray="4000" stroke-dashoffset="4000"/>`;
      cuts.forEach((c, k) => { svg += `<line class="cut" x1="${x0}" x2="${x1}" y1="${Y(c)}" y2="${Y(c)}" stroke="${cols[k]}" stroke-width="1.5" stroke-dasharray="6 6" opacity="0"/>`; });
      svg += `<line x1="${x0}" x2="${x1}" y1="${y0}" y2="${y0}" stroke="rgba(255,255,255,.16)"/>` + (d.xlabels || "").split(",").map((l, i, a) => l ? `<text x="${x0 + (x1 - x0) * i / Math.max(1, a.length - 1)}" y="${y0 + 26}" text-anchor="middle" font-size="14" fill="#8e9abb" font-family="Inter">${esc(l)}</text>` : "").join("") + `</svg>`;
      ch.innerHTML = svg; s.r.W = W;
      s.r.clips = [...Array(nb)].map((_, k) => ch.querySelector(`#lyc${s.idx}_${k} rect`)); s.r.uline = ch.querySelector(".uline"); s.r.cuts = [...ch.querySelectorAll(".cut")];
      const lg = h("div", "legend", null, pad); lg.style.top = "170px"; lg.style.width = "360px"; lg.style.right = "0";
      s.r.li = (s.items || []).map((it, k) => h("div", "li", `<span class="sw" style="background:${cols[(+it.band || k) % cols.length]}"></span><span class="t">${rich(it.label)}${it.detail ? `<div style="font-size:15px;color:var(--muted);font-weight:500;margin-top:4px">${rich(it.detail)}</div>` : ""}</span>`, lg));
    },
    update(s, lt) {
      const r = s.r; pop(r.eb, lt, 0.05); pop(r.h, lt, 0.15);
      r.uline.setAttribute("stroke-dashoffset", (4000 * (1 - E.inOut(prog(lt, 0.3, 2.2)))).toFixed(1));
      (s.items || []).forEach((it, i) => { const k = +it.band || i, at = itemAt(s, i); if (r.clips[k]) r.clips[k].setAttribute("width", (r.W * E.inOut(prog(lt, at, 1.1))).toFixed(1)); if (r.cuts[k]) r.cuts[k].setAttribute("opacity", (0.9 * prog(lt, at, .5)).toFixed(2)); pop(r.li[i], lt, at, { x: 20, y: 0 }); });
    },
  };

  S.donut = {
    build(s, root) {
      const d = s.data, pad = h("div", "pad", null, root); s.r = {};
      s.r.eb = h("div", "eyebrow", icon(d.icon || "chart-pie") + esc(d.kicker || "Where it goes"), pad);
      s.r.h = h("div", "h2", rich(d.title || ""), pad);
      const items = s.items || [], tot = items.reduce((a, it) => a + (+it.value || 0), 0) || 1;
      const R = 150, C = 2 * Math.PI * R, cx = 250, cy = 250;
      const wrap = h("div", null, null, pad); Object.assign(wrap.style, { position: "absolute", left: "40px", top: "150px", width: "500px", height: "500px" });
      let acc = 0;
      wrap.innerHTML = `<svg width="500" height="500" viewBox="0 0 500 500"><circle cx="${cx}" cy="${cy}" r="${R}" fill="none" stroke="rgba(70,48,16,.08)" stroke-width="44"/>` +
        items.map((it, i) => { const f = (+it.value || 0) / tot, off = acc; acc += f; const c = it.c ? (window.IsoKit.PAL[it.c] || it.c) : (i === 0 ? "#d99a2b" : SERIES[(i - 1) % SERIES.length]);
          return `<circle class="seg" data-f="${f}" cx="${cx}" cy="${cy}" r="${R}" fill="none" stroke="${c}" stroke-width="44" stroke-dasharray="0 ${C}" transform="rotate(${-90 + off * 360} ${cx} ${cy})"/>`; }).join("") + `</svg>`;
      s.r.C = C; s.r.segs = [...wrap.querySelectorAll(".seg")];
      const mid = h("div", null, `<div class="num" style="font-size:44px">${esc(d.center || "")}</div><div style="font-size:16px;color:var(--muted);margin-top:4px">${esc(d.centerlabel || "")}</div>`, wrap);
      Object.assign(mid.style, { position: "absolute", left: 0, right: 0, top: "212px", textAlign: "center" }); s.r.mid = mid;
      const lg = h("div", "legend", null, pad); if (items.length > 4) { lg.style.gap = "8px"; lg.style.top = "165px"; lg.classList.add("tight"); }
      s.r.li = items.map((it, i) => { const c = it.c ? (window.IsoKit.PAL[it.c] || it.c) : (i === 0 ? "#d99a2b" : SERIES[(i - 1) % SERIES.length]); return h("div", "li", `<span class="sw" style="background:${c}"></span><span class="t">${rich(it.label)}</span><span class="v">${esc(it.show || (it.value + (d.unit || "")))}</span>`, lg); });
    },
    update(s, lt) {
      const r = s.r; pop(r.eb, lt, 0.05); pop(r.h, lt, 0.15); pop(r.mid, lt, 0.4, { y: 8 });
      r.segs.forEach((g, i) => { const at = itemAt(s, i), p = E.inOut(prog(lt, at, 0.9)); const len = r.C * (+g.dataset.f) * p; g.setAttribute("stroke-dasharray", `${Math.max(0, len - 3).toFixed(2)} ${r.C}`); pop(r.li[i], lt, at, { x: 20, y: 0 }); });
    },
  };

  S.split = {
    build(s, root) {
      const d = s.data, pad = h("div", "pad split", null, root); s.r = {};
      s.r.eb = h("div", "eyebrow", icon(d.icon || "scale") + esc(d.kicker || "Compare"), pad);
      s.r.h = h("div", "h2", rich(d.title || ""), pad);
      const cols = h("div", "cols", null, pad);
      const mk = (cls, t, ic) => { const c = h("div", "card col " + cls, `<h3><span class="ic">${icon(ic)}</span>${rich(t)}</h3><div class="items"></div>`, cols); return c; };
      s.r.L = mk(d.ltone === "good" ? "tone-good" : "tone-bad", d.left || "Before", d.licon || (d.ltone === "good" ? "circle-check" : "circle-x"));
      s.r.R = mk(d.rtone === "bad" ? "tone-bad" : "tone-good", d.right || "After", d.ricon || (d.rtone === "bad" ? "circle-x" : "circle-check"));
      s.r.its = (s.items || []).map(it => {
        const side = it.side === "L" ? s.r.L : s.r.R, bad = side.classList.contains("tone-bad");
        return h("div", "it", `<span class="m">${icon(it.icon || (bad ? "x" : "check"), 2.6)}</span><span>${rich(it.label)}</span>`, side.querySelector(".items"));
      });
    },
    update(s, lt) {
      const r = s.r; pop(r.eb, lt, 0.05); pop(r.h, lt, 0.15); pop(r.L, lt, 0.3, { y: 30 }); pop(r.R, lt, 0.45, { y: 30 });
      r.its.forEach((e, i) => pop(e, lt, itemAt(s, i), { y: 14 }));
    },
  };

  S.formula = {
    build(s, root) {
      const d = s.data, pad = h("div", "pad formula", null, root); s.r = {};
      s.r.eb = h("div", "eyebrow", icon(d.icon || "calculator") + esc(d.kicker || "The math"), pad);
      s.r.h = h("div", "h2", rich(d.title || ""), pad);
      const eq = h("div", "eq", null, pad);
      const toks = (d.expr || "").match(/\[[^\]]+\]|\S+/g) || [];
      let first = true;
      s.r.toks = toks.map(t => { const isOp = /^(=|\+|−|-|×|x|÷|\/|\(|\))$/.test(t); const e = h("div", isOp ? "op" : ("tok" + (first ? " k" : "")), esc(t.replace(/^\[|\]$/g, "")), eq); if (!isOp) first = false; return e; });
      const st = h("div", "steps", null, pad);
      const n = (s.items || []).length;
      s.r.steps = (s.items || []).map((it, i) => h("div", "step" + (i === n - 1 && d.final !== "0" ? " final" : ""), `<span class="i">${String(i + 1).padStart(2, "0")}</span><span class="x">${rich(it.label)}</span>`, st));
    },
    update(s, lt) {
      const r = s.r; pop(r.eb, lt, 0.05); pop(r.h, lt, 0.15);
      r.toks.forEach((t, i) => pop(t, lt, 0.35 + i * 0.12, { y: 18, s: .9 }));
      r.steps.forEach((e, i) => pop(e, lt, itemAt(s, i), { x: 20, y: 0 }));
    },
  };

  S.stat = {
    build(s, root) {
      const d = s.data, pad = h("div", "pad statsc", null, root); s.r = {};
      if (d.art) { s.r.art = makeArt(pad, d.art, artRect(d, [0, 0, 1136, 560, 44])); s.r.art.box.style.opacity = ".22"; }
      const c = h("div", "center", null, pad);
      s.r.eb = h("div", "eyebrow", icon(d.icon || "sparkles") + esc(d.kicker || ""), c); s.r.eb.style.justifyContent = "center";
      s.r.v = h("div", "v num gradtext", "", c); fitText(s.r.v, d.stat || "", 1080);
      s.r.l = h("div", "l", rich(d.label || ""), c);
      s.r.s = h("div", "s", rich(d.sub || ""), c);
      s.r.its = (s.items || []).map(it => h("div", "s", rich(it.label), c));
    },
    update(s, lt) {
      const r = s.r; pop(r.eb, lt, 0.05); show(r.v, E.outExpo(prog(lt, 0.15, 0.9)), { y: 30, blur: 12, s: .92 }); countUp(r.v, s.data.stat || "", lt, 0.15, 2.0);
      pop(r.l, lt, 0.7); pop(r.s, lt, 1.1); r.its.forEach((e, i) => pop(e, lt, itemAt(s, i)));
      if (r.art) animArt(r.art, lt, 0, 0.05);
    },
  };

  S.cards = {
    build(s, root) {
      const d = s.data, pad = h("div", "pad cards", null, root); s.r = {};
      s.r.eb = h("div", "eyebrow", icon(d.icon || "layers") + esc(d.kicker || ""), pad);
      s.r.h = h("div", "h2", rich(d.title || ""), pad);
      const n = (s.items || []).length, g = h("div", "grid", null, pad); g.style.gridTemplateColumns = `repeat(${n > 4 ? 3 : n}, 1fr)`;
      if (n > 4) g.style.top = "160px";
      s.r.grid = g;
      s.r.cs = (s.items || []).map(it => { const c = h("div", "card c", `<div class="iconbub">${icon(it.icon || "sparkles")}</div>${it.big ? `<div class="big num gradtext" data-big="${esc(it.big)}"></div>` : ""}<div class="t">${rich(it.label)}</div>${it.detail ? `<div class="d">${rich(it.detail)}</div>` : ""}`, g); if (n > 4) { c.style.minHeight = "170px"; c.style.padding = "20px"; } return c; });
    },
    update(s, lt) {
      const r = s.r; pop(r.eb, lt, 0.05); pop(r.h, lt, 0.15);
      if (!r.centered) { r.centered = true; const hh = r.grid.offsetHeight; if ((s.items || []).length <= 4) r.grid.style.top = Math.round(Math.max(178, 150 + (430 - hh) / 2)) + "px"; }
      r.cs.forEach((c, i) => { const at = itemAt(s, i); pop(c, lt, at, { y: 34 }); const b = c.querySelector(".big"); if (b) countUp(b, b.dataset.big, lt, at + 0.15, 1.4); const act = lt >= at && lt < itemAt(s, i + 1); c.style.borderColor = act ? "rgba(246,185,74,.6)" : "var(--line)"; });
    },
  };

  S.quote = {
    build(s, root) {
      const d = s.data, pad = h("div", "pad quote", null, root); s.r = {};
      s.r.eb = h("div", "eyebrow", icon(d.icon || "quote") + esc(d.kicker || "In their words"), pad);
      s.r.mark = h("div", "mark", "\u201C", pad);
      const q = h("div", "q", null, pad); if ((d.text || "").length > 150) q.style.fontSize = "38px";
      s.r.w = (d.text || "").split(/\s+/).map(w => h("span", "qw", esc(w) + " ", q));
      s.r.who = h("div", "who", `<div class="iconbub">${icon("building-2")}</div><div><div class="n">${esc(d.who || "")}</div><div class="s">${esc(d.source || "")}</div></div>`, pad);
    },
    update(s, lt) {
      const r = s.r, n = r.w.length, span = Math.max(1.5, (s.end - s.start) - 1.6);
      pop(r.eb, lt, 0.05); pop(r.mark, lt, 0.1, { y: 20 });
      r.w.forEach((w, i) => { const p = prog(lt, 0.3 + i * span / n, 0.35); w.style.opacity = (0.14 + 0.86 * p).toFixed(3); });
      pop(r.who, lt, 0.6);
    },
  };

  S.check = {
    build(s, root) {
      const d = s.data, pad = h("div", "pad check", null, root); s.r = {};
      s.r.eb = h("div", "eyebrow", icon("target") + "Quick check", pad);
      s.r.q = h("div", "q", rich(d.q || ""), pad); if ((d.q || "").length > 90) s.r.q.style.fontSize = "32px";
      const o = h("div", "opts", null, pad); if ((d.q || "").length > 60) o.style.top = "220px";
      s.r.opts = (d.options || []).map((t, i) => h("div", "opt", `<span class="L">${"ABCD"[i]}</span><span class="x">${rich(t)}</span>`, o));
      const tm = h("div", "timer", `<svg viewBox="0 0 84 84" width="84" height="84"><circle cx="42" cy="42" r="36" fill="none" stroke="rgba(255,255,255,.1)" stroke-width="6"/><circle class="arc" cx="42" cy="42" r="36" fill="none" stroke="#d99a2b" stroke-width="6" stroke-linecap="round" transform="rotate(-90 42 42)" stroke-dasharray="226.2 226.2"/></svg><div class="n"></div>`, pad);
      s.r.tm = tm; s.r.arc = tm.querySelector(".arc"); s.r.tn = tm.querySelector(".n");
      s.r.ex = h("div", "explain", `${icon("lightbulb")}<span class="x">${rich(d.explain || "")}</span>`, pad);
    },
    update(s, lt) {
      const r = s.r, d = s.data, mk = s.marks || {};
      const ask = (mk.ask != null ? mk.ask : s.start + 2) - s.start, rev = (mk.reveal != null ? mk.reveal : s.start + 6) - s.start, think = rev - ask;
      pop(r.eb, lt, 0.05); pop(r.q, lt, 0.15);
      r.opts.forEach((o, i) => pop(o, lt, 0.5 + i * 0.12, { y: 20 }));
      pop(r.tm, lt, ask - 0.2, { y: 0, s: .6 }); const p = prog(lt, ask, think);
      r.arc.setAttribute("stroke-dasharray", `${(226.2 * (1 - p)).toFixed(2)} 226.2`);
      r.tn.textContent = lt < ask ? Math.round(think) : (p >= 1 ? "" : String(Math.max(1, Math.ceil(think * (1 - p)))));
      if (p >= 1) { r.tn.innerHTML = icon("check", 3).replace("<svg", '<svg style="width:30px;height:30px;color:var(--teal)"'); r.arc.setAttribute("stroke", "#0f9f8c"); r.arc.setAttribute("stroke-dasharray", "226.2 226.2"); } else r.arc.setAttribute("stroke", "#d99a2b");
      const rp = E.outExpo(prog(lt, rev, .6));
      r.opts.forEach((o, i) => { const right = i === +d.answer; o.classList.toggle("right", right && lt >= rev); if (!right) o.style.opacity = (1 - 0.62 * rp) * clamp(E.outExpo(prog(lt, 0.5 + i * 0.12, .75))); });
      pop(r.ex, lt, rev + 0.3, { y: 20 });
    },
  };

  S.recap = {
    build(s, root) {
      const d = s.data, pad = h("div", "pad recap", null, root); s.r = {};
      s.r.eb = h("div", "eyebrow", icon("list-checks") + "Key takeaways", pad);
      s.r.h = h("div", "h2", rich(d.title || "What to remember"), pad);
      const l = h("div", "list", null, pad); if ((s.items || []).length > 4) l.style.gap = "10px";
      s.r.its = (s.items || []).map((it, i) => h("div", "rc", `<span class="n">${String(i + 1).padStart(2, "0")}</span><span class="x">${rich(it.label)}</span><svg class="ck" viewBox="0 0 34 34"><circle cx="17" cy="17" r="15" fill="none" stroke="#0f9f8c" stroke-width="2.4" stroke-dasharray="94.3" stroke-dashoffset="94.3" transform="rotate(-90 17 17)"/><path d="M10.5 17.5l4.2 4.2 8.8-9" fill="none" stroke="#0f9f8c" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round" stroke-dasharray="20" stroke-dashoffset="20"/></svg>`, l));
    },
    update(s, lt) {
      const r = s.r; pop(r.eb, lt, 0.05); pop(r.h, lt, 0.15);
      r.its.forEach((e, i) => { const at = itemAt(s, i); pop(e, lt, at, { x: 24, y: 0 }); const c = e.querySelector("circle"), pth = e.querySelector("path"); c.setAttribute("stroke-dashoffset", (94.3 * (1 - E.outCubic(prog(lt, at + 0.15, .6)))).toFixed(2)); pth.setAttribute("stroke-dashoffset", (20 * (1 - E.outCubic(prog(lt, at + 0.5, .35)))).toFixed(2)); });
    },
  };

  S.outro = {
    build(s, root) {
      const d = s.data, m = TL.meta, pad = h("div", "pad outro", null, root); s.r = {};
      const c = h("div", "center", null, pad);
      s.r.chip = h("div", null, `<span class="chip amber">${d.next ? "Up next" : "Course complete"}</span>`, c);
      const n = h("div", "next", null, c); s.r.nw = maskWords(n, d.next || m.course);
      s.r.foot = h("div", "foot", rich(d.foot || "Every company case in this video is cited under it, with a link to the source."), c);
      s.r.brand = h("div", "brand", "Ali Hashmi Personal University", c);
    },
    update(s, lt) { const r = s.r; pop(r.chip, lt, 0.1); revealWords(r.nw, lt, 0.3, 0.06); pop(r.foot, lt, 0.9); pop(r.brand, lt, 1.2, { y: 0 }); },
  };


  /* ---------- teaching scenes: a new word, a mind map, a roadmap ---------- */
  const BR = ["#2f6fed", "#0f9f8c", "#c98a1e", "#6d5ce8", "#d2543f", "#1f9d55"];
  const DEF_ICONS = ["message-circle", "coffee", "calculator", "lightbulb"];
  S.term = {
    build(s, root) {
      const d = s.data, pad = h("div", "pad term", null, root); s.r = {};
      s.r.eb = h("div", "eyebrow", icon(d.icon || "book-open") + esc(d.kicker || "New word"), pad);
      s.r.w = h("div", "word", rich(d.term || ""), pad);
      s.r.sub = d.sub ? h("div", "wsub", rich(d.sub), pad) : null;
      const list = h("div", "defs", null, pad);
      s.r.rows = (s.items || []).map((it, i) => h("div", "def", `<div class="k">${icon(it.icon || DEF_ICONS[i % 4])}<span>${esc(it.label)}</span></div><div class="v">${rich(it.detail || "")}</div>`, list));
      const top = s.r.sub ? 168 : 146; list.style.top = top + "px";
      for (const fs of [21, 19, 17]) { if (list.offsetHeight <= 572 - top) break; list.style.gap = "10px"; s.r.rows.forEach(r => { r.querySelector(".v").style.fontSize = fs + "px"; r.style.padding = "11px 18px 13px"; }); }
      if (d.art) s.r.art = makeArt(pad, d.art, artRect(d, [650, 40, 486, 520, 44]));
      else s.r.big = h("div", "bigicon", icon(d.icon || "book-open", 1.3), pad);
    },
    update(s, lt) {
      const r = s.r, n = r.rows.length; pop(r.eb, lt, 0.05); pop(r.w, lt, 0.15, { y: 30, s: .96 }); pop(r.sub, lt, 0.4);
      animArt(r.art, lt, 0.3, 0.07); if (r.big) pop(r.big, lt, 0.3, { s: .85 });
      r.rows.forEach((e, i) => { const at = itemAt(s, i); pop(e, lt, at, { x: -26, y: 0 }); e.classList.toggle("on", lt >= at && (i === n - 1 || lt < itemAt(s, i + 1))); });
    },
  };

  S.mindmap = {
    build(s, root) {
      const d = s.data, pad = h("div", "pad mm", null, root); s.r = {};
      s.r.eb = h("div", "eyebrow", icon(d.icon || "network") + esc(d.kicker || "The big picture"), pad);
      s.r.h = h("div", "h2", rich(d.title || ""), pad);
      const W = 1136, H = 572, cx = 568, cy = d.title ? 352 : 300, rx = 418, ry = d.title ? 168 : 200, items = s.items || [], n = items.length;
      const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
      svg.setAttribute("class", "wires"); svg.setAttribute("width", W); svg.setAttribute("height", H); pad.appendChild(svg);
      s.r.c = h("div", "mcenter", rich(d.center || TL.meta.title || ""), pad);
      s.r.c.dataset.base = "translate(-50%,-50%)"; Object.assign(s.r.c.style, { left: cx + "px", top: cy + "px" });
      s.r.br = items.map((it, i) => {
        const a = (-90 + (i + 0.5) * 360 / n) * Math.PI / 180, x = cx + rx * Math.cos(a), y = cy + ry * Math.sin(a), col = BR[i % BR.length];
        const node = h("div", "mnode", `<div class="t"><i style="background:${col}">${icon(it.icon || "circle-dot", 2.2)}</i><span>${rich(it.label)}</span></div>${it.detail ? `<div class="d">${rich(it.detail)}</div>` : ""}`, pad);
        node.dataset.base = "translate(-50%,-50%)"; Object.assign(node.style, { left: x + "px", top: y + "px" });
        const p = document.createElementNS("http://www.w3.org/2000/svg", "path");
        p.setAttribute("d", `M${cx},${cy} C${cx + (x - cx) * 0.5},${cy} ${cx + (x - cx) * 0.55},${y} ${x},${y}`);
        p.setAttribute("fill", "none"); p.setAttribute("stroke", col); p.setAttribute("stroke-width", "3.2"); p.setAttribute("stroke-linecap", "round"); p.setAttribute("opacity", ".75");
        svg.appendChild(p); const len = p.getTotalLength(); p.setAttribute("stroke-dasharray", len); p.setAttribute("stroke-dashoffset", len);
        return { node, p, len };
      });
    },
    update(s, lt) {
      const r = s.r; pop(r.eb, lt, 0.05); pop(r.h, lt, 0.15); pop(r.c, lt, 0.35, { y: 0, s: .7 });
      r.br.forEach((b, i) => { const at = itemAt(s, i); b.p.setAttribute("stroke-dashoffset", (b.len * (1 - E.outCubic(prog(lt, at - 0.1, .7)))).toFixed(1)); pop(b.node, lt, at + 0.35, { y: 0, s: .86 }); });
    },
  };

  S.roadmap = {
    build(s, root) {
      const d = s.data, pad = h("div", "pad rm", null, root); s.r = {};
      s.r.eb = h("div", "eyebrow", icon(d.icon || "map") + esc(d.kicker || "Your path"), pad);
      s.r.h = h("div", "h2", rich(d.title || ""), pad);
      const items = s.items || [], n = items.length, x0 = 110, x1 = 1026, mid = 372, amp = 62;
      const pts = items.map((_, i) => [n > 1 ? x0 + i * (x1 - x0) / (n - 1) : 568, mid + (i % 2 ? amp : -amp)]);
      const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
      svg.setAttribute("class", "road"); svg.setAttribute("width", 1136); svg.setAttribute("height", 572); pad.appendChild(svg);
      const seg = (a, b) => `M${a[0]},${a[1]} C${(a[0] + b[0]) / 2},${a[1]} ${(a[0] + b[0]) / 2},${b[1]} ${b[0]},${b[1]}`;
      const lead = `M${pts[0][0] - 90},${pts[0][1]} L${pts[0][0]},${pts[0][1]}`, tail = `M${pts[n - 1][0]},${pts[n - 1][1]} L${pts[n - 1][0] + 90},${pts[n - 1][1]}`;
      const all = [lead, ...pts.slice(1).map((p, i) => seg(pts[i], p)), tail].join(" ");
      const mk = (dd, st, w, extra) => { const p = document.createElementNS("http://www.w3.org/2000/svg", "path"); p.setAttribute("d", dd); p.setAttribute("fill", "none"); p.setAttribute("stroke", st); p.setAttribute("stroke-width", w); p.setAttribute("stroke-linecap", "round"); if (extra) Object.entries(extra).forEach(([k, v]) => p.setAttribute(k, v)); svg.appendChild(p); return p; };
      mk(all, "#e7dcc7", 30); mk(all, "#fffdf8", 2.4, { "stroke-dasharray": "10 12" });
      s.r.segs = pts.slice(1).map((p, i) => { const e = mk(seg(pts[i], p), "var(--amber)", 8); const L = e.getTotalLength(); e.setAttribute("stroke-dasharray", L); e.setAttribute("stroke-dashoffset", L); return { e, L }; });
      s.r.miles = items.map((it, i) => {
        const [x, y] = pts[i], m = h("div", "mile", icon(it.icon || "flag", 2.1), pad);
        m.dataset.base = "translate(-50%,-50%)"; Object.assign(m.style, { left: x + "px", top: y + "px" });
        const up = i % 2 === 0, lab = h("div", "mlab", `<div class="n">STEP ${String(i + 1).padStart(2, "0")}</div><div class="t">${rich(it.label)}</div>${it.detail ? `<div class="d">${rich(it.detail)}</div>` : ""}`, pad);
        lab.style.left = (x - 105) + "px";
        if (up) { lab.style.top = (y - 52) + "px"; lab.dataset.base = "translateY(-100%)"; } else lab.style.top = (y + 52) + "px";
        return { m, lab, x, y };
      });
      s.r.pin = h("div", "pin", `<span>YOU ARE HERE</span>`, pad); s.r.pts = pts;
    },
    update(s, lt) {
      const r = s.r, n = r.miles.length; pop(r.eb, lt, 0.05); pop(r.h, lt, 0.15);
      let cur = -1;
      r.miles.forEach((M, i) => { const at = itemAt(s, i); pop(M.m, lt, at, { y: 0, s: .6 }); pop(M.lab, lt, at + 0.15, { y: 10 }); if (lt >= at) cur = i; });
      r.segs.forEach((g, i) => { const at = itemAt(s, i + 1); g.e.setAttribute("stroke-dashoffset", (g.L * (1 - E.inOut(prog(lt, at - 0.9, 0.9)))).toFixed(1)); });
      const here = s.data.here != null ? +s.data.here : -1;
      r.miles.forEach((M, i) => { M.m.classList.toggle("done", i < cur); M.m.classList.toggle("now", i === cur || (cur < 0 && i === here)); });
      const k = Math.max(0, cur), P = r.pts[k];
      r.pin.style.left = P[0] + "px"; r.pin.style.top = (P[1] - 0) + "px"; r.pin.style.opacity = cur >= 0 ? clamp(prog(lt, itemAt(s, 0) + 0.3, .4)) : 0;
    },
  };

  /* ---------- timeline ---------- */
  let TL = null, built = false;
  const grain = () => `url("data:image/svg+xml;utf8,${encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" width="240" height="240"><filter id="n"><feTurbulence type="fractalNoise" baseFrequency="0.9" numOctaves="2" stitchTiles="stitch"/><feColorMatrix values="0 0 0 0 1  0 0 0 0 1  0 0 0 0 1  0 0 0 .9 0"/></filter><rect width="240" height="240" filter="url(#n)"/></svg>')}")`;

  function build() {
    const root = document.getElementById("scenes");
    document.documentElement.style.setProperty("--course", TL.meta.color || "#2f6fed");
    document.getElementById("grain").style.backgroundImage = grain();
    document.getElementById("kick").textContent = `${TL.meta.code} · Lesson ${TL.meta.n}`;
    TL.scenes.forEach((s, i) => {
      s.idx = i;
      const el = h("div", "scene", null, root); el.style.visibility = "hidden"; s.el = el;
      (S[s.type] || S.stat).build(s, el);
    });
    TL.scenes.forEach(s => { s.el.style.display = "none"; s.el.style.visibility = "visible"; });
    built = true;
  }

  const FONTS = ["400 20px Inter", "500 20px Inter", "600 20px Inter", "700 20px Inter", "800 20px Inter", "400 20px Fraunces", "italic 400 20px Fraunces", "italic 600 20px Fraunces", "500 20px Mono", "600 20px Mono"];
  window.__load = function (tl) {
    TL = tl;
    return Promise.all(FONTS.map(f => document.fonts.load(f).catch(() => null))).then(() => { build(); return document.fonts.ready; }).then(() => true);
  };

  window.__render = function (t) {
    if (!built) return;
    const orbs = document.querySelectorAll(".orb");
    orbs[0].style.transform = `translate(${(760 + 90 * Math.sin(t * 0.11)).toFixed(1)}px, ${(-220 + 60 * Math.cos(t * 0.13)).toFixed(1)}px)`;
    orbs[1].style.transform = `translate(${(-260 + 70 * Math.sin(t * 0.09 + 1)).toFixed(1)}px, ${(330 + 50 * Math.sin(t * 0.12)).toFixed(1)}px)`;
    orbs[2].style.transform = `translate(${(420 + 120 * Math.sin(t * 0.07 + 2)).toFixed(1)}px, ${(470 + 60 * Math.cos(t * 0.1)).toFixed(1)}px)`;
    TL.scenes.forEach(s => {
      const vis = t >= s.start - 0.001 && t < s.end + OUT;
      if (!vis) { if (s.el.style.display !== "none") s.el.style.display = "none"; return; }
      s.el.style.display = "block";
      const lt = t - s.start, pin = E.outCubic(prog(lt, 0, IN)), pout = E.inOut(prog(t, s.end, OUT));
      s.el.style.opacity = (pin * (1 - pout)).toFixed(3);
      s.el.style.transform = `translateY(${((1 - pin) * 14 - pout * 12).toFixed(2)}px) scale(${(1 - pout * 0.02).toFixed(4)})`;
      s.el.style.filter = pout > 0.02 ? `blur(${(pout * 6).toFixed(2)}px)` : "none";
      (S[s.type] || S.stat).update(s, lt);
    });
    const ch = (TL.chapters || []).filter(c => c.t <= t + 0.001).pop();
    const chap = document.getElementById("chap");
    if (ch) { if (chap.textContent !== ch.title) chap.textContent = ch.title; chap.style.opacity = clamp(prog(t, ch.t, 0.5)).toFixed(3); } else chap.style.opacity = 0;
    const kp = document.querySelector(".chrome-top"); kp.style.opacity = clamp(prog(t, 0.2, 0.6)).toFixed(3);
    document.getElementById("prog").style.width = (100 * t / TL.duration).toFixed(3) + "%";
  };
})();
