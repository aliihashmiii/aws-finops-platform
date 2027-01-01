/* Isometric illustration kit for the lesson videos.
   Every picture is drawn here from the same few primitives (boxes, cylinders,
   light from the top left), so all 28 lessons share one illustration style.
   A scene describes its picture as a list like
     "platform@0,0 w=9 d=6; server@1,1; server@2.3,1 h=2.6; gpu@5,2; coins@6,4 n=6"
*/
(function () {
  const C30 = Math.cos(Math.PI / 6), S30 = 0.5;
  const PAL = {
    slate: "#223056", steel: "#2e3d69", ink: "#182242", gold: "#f2b33d", amber: "#f6b94a", violet: "#6150e0", sky: "#3b8fe8",
    teal: "#17b3a2", coral: "#e8604f", glass: "#2b4d92", paper: "#e7ebf5", green: "#2fb36a", mint: "#3fd18a", grey: "#4a5470",
    rose: "#e35a9c", white: "#f3f5fb", navy: "#1b2a55",
  };
  const col = (c, d) => PAL[c] || (c && c[0] === "#" ? c : PAL[d] || d);
  function rgb(h) { h = h.replace("#", ""); return [0, 2, 4].map(i => parseInt(h.slice(i, i + 2), 16)); }
  function mix(h, t, a) { const x = rgb(h), y = rgb(t); return "#" + x.map((v, i) => Math.round(v + (y[i] - v) * a).toString(16).padStart(2, "0")).join(""); }
  const lite = (h, a) => mix(h, "#ffffff", a), dark = (h, a) => mix(h, "#000000", a);

  let uid = 0;
  function Iso(unit) {
    const s = unit || 46;
    const P = (x, y, z) => [(x - y) * C30 * s, (x + y) * S30 * s - (z || 0) * s];
    const pts = a => a.map(p => P(...p).map(v => v.toFixed(1)).join(",")).join(" ");
    const defs = [];
    function grad(a, b, dir) {
      const id = "g" + (++uid);
      const [x2, y2] = dir === "h" ? ["1", "0"] : ["0", "1"];
      defs.push(`<linearGradient id="${id}" x1="0" y1="0" x2="${x2}" y2="${y2}"><stop offset="0" stop-color="${a}"/><stop offset="1" stop-color="${b}"/></linearGradient>`);
      return `url(#${id})`;
    }
    function box(x, y, z, w, d, h, c, o = {}) {
      const top = pts([[x, y, z + h], [x + w, y, z + h], [x + w, y + d, z + h], [x, y + d, z + h]]);
      const left = pts([[x, y + d, z], [x + w, y + d, z], [x + w, y + d, z + h], [x, y + d, z + h]]);
      const right = pts([[x + w, y, z], [x + w, y + d, z], [x + w, y + d, z + h], [x + w, y, z + h]]);
      const ft = o.topFill || (o.flatTop ? lite(c, .22) : grad(lite(c, .32), lite(c, .12), "v"));
      return `<polygon points="${left}" fill="${grad(c, dark(c, .18), "v")}"/>` +
        `<polygon points="${right}" fill="${grad(dark(c, .26), dark(c, .42), "v")}"/>` +
        `<polygon points="${top}" fill="${ft}" stroke="${lite(c, .5)}" stroke-opacity=".35" stroke-width="1"/>`;
    }
    function ellipse(x, y, z, r) { const [cx, cy] = P(x, y, z); return [cx, cy, r * s * C30 * Math.SQRT2, r * s * S30 * Math.SQRT2]; }
    function cyl(x, y, z, r, h, c) {
      const [cx, cyB, rx, ry] = ellipse(x, y, z, r); const cyT = cyB - h * s;
      const side = `M${(cx - rx).toFixed(1)},${cyT.toFixed(1)} L${(cx - rx).toFixed(1)},${cyB.toFixed(1)} A${rx.toFixed(1)},${ry.toFixed(1)} 0 0 0 ${(cx + rx).toFixed(1)},${cyB.toFixed(1)} L${(cx + rx).toFixed(1)},${cyT.toFixed(1)} Z`;
      return `<path d="${side}" fill="${grad(lite(c, .08), dark(c, .38), "h")}"/>` +
        `<ellipse cx="${cx.toFixed(1)}" cy="${cyT.toFixed(1)}" rx="${rx.toFixed(1)}" ry="${ry.toFixed(1)}" fill="${grad(lite(c, .38), lite(c, .14), "v")}" stroke="${lite(c, .55)}" stroke-opacity=".4"/>`;
    }
    function shadow(x, y, w, d) {
      return `<polygon points="${pts([[x - .1, y - .1, 0], [x + w + .35, y - .1, 0], [x + w + .35, y + d + .35, 0], [x - .1, y + d + .35, 0]])}" fill="#000" opacity=".28" filter="url(#isoBlur)"/>`;
    }
    const strip = (x0, x1, y, z0, z1, fill, op) => `<polygon points="${pts([[x0, y, z0], [x1, y, z0], [x1, y, z1], [x0, y, z1]])}" fill="${fill}" opacity="${op || 1}"/>`;
    const stripX = (x, y0, y1, z0, z1, fill, op) => `<polygon points="${pts([[x, y0, z0], [x, y1, z0], [x, y1, z1], [x, y0, z1]])}" fill="${fill}" opacity="${op || 1}"/>`;
    const dot = (x, y, z, r, fill, cls, ph) => { const [a, b] = P(x, y, z); return `<circle class="${cls || ""}" data-ph="${ph || 0}" cx="${a.toFixed(1)}" cy="${b.toFixed(1)}" r="${r}" fill="${fill}"/>`; };

    const OBJ = {
      platform(o) {
        const w = +o.w || 8, d = +o.d || 6, c = col(o.c, "ink");
        let g = box(o.x, o.y, -0.22, w, d, 0.22, c, { topFill: grad(lite(c, .13), dark(c, .1), "v") });
        let lines = "";
        for (let i = 1; i < w; i++) lines += `<polyline points="${pts([[o.x + i, o.y, 0], [o.x + i, o.y + d, 0]])}"/>`;
        for (let j = 1; j < d; j++) lines += `<polyline points="${pts([[o.x, o.y + j, 0], [o.x + w, o.y + j, 0]])}"/>`;
        g += `<g stroke="#8fb0ff" stroke-opacity=".10" stroke-width="1" fill="none">${lines}</g>`;
        g += `<polyline points="${pts([[o.x, o.y + d, 0], [o.x + w, o.y + d, 0], [o.x + w, o.y, 0]])}" fill="none" stroke="#9cb8ff" stroke-opacity=".35" stroke-width="1.2"/>`;
        return { svg: g, top: [o.x + w / 2, o.y + d / 2, 0], ground: true };
      },
      box(o) { const w = +o.w || 1, d = +o.d || 1, h = +o.h || 1, c = col(o.c, "steel"); return { svg: shadow(o.x, o.y, w, d) + box(o.x, o.y, +o.z || 0, w, d, h, c), top: [o.x + w / 2, o.y + d / 2, (+o.z || 0) + h] }; },
      server(o) {
        const h = +o.h || 2.2, c = o.idle ? PAL.grey : col(o.c, "slate");
        let g = shadow(o.x, o.y, 1, 1) + box(o.x, o.y, 0, 1, 1, h, c);
        const n = Math.max(3, Math.round(h / 0.42));
        for (let k = 0; k < n; k++) {
          const z = 0.14 + k * (h - 0.2) / n, z2 = z + 0.2;
          g += strip(o.x + 0.1, o.x + 0.9, o.y + 1, z, z2, dark(c, .45), .7);
          g += stripX(o.x + 1, o.y + 0.1, o.y + 0.9, z, z2, dark(c, .55), .6);
          if (!o.idle) {
            g += dot(o.x + 0.2, o.y + 1, z + 0.1, 2.6, k % 3 === 1 ? PAL.amber : "#35e0c8", "led", (k * 0.37 + o.x * 0.21) % 1);
            g += dot(o.x + 0.32, o.y + 1, z + 0.1, 2.2, "#7aa7ff", "led", (k * 0.61 + 0.5) % 1);
          }
        }
        return { svg: g, top: [o.x + 0.5, o.y + 0.5, h] };
      },
      db(o) {
        const c = col(o.c, "sky"); let g = shadow(o.x - .5, o.y - .5, 1, 1);
        for (let k = 0; k < 3; k++) g += cyl(o.x, o.y, k * 0.46, 0.55, 0.36, c);
        return { svg: g, top: [o.x, o.y, 1.3] };
      },
      gpu(o) {
        const c = col(o.c, "violet"); const w = 1.7, d = 1.15;
        let g = `<ellipse cx="${P(o.x + w / 2, o.y + d / 2, 0)[0]}" cy="${P(o.x + w / 2, o.y + d / 2, 0)[1]}" rx="${s * 1.8}" ry="${s * .9}" fill="${c}" opacity=".35" filter="url(#isoGlow)"/>`;
        g += shadow(o.x, o.y, w, d) + box(o.x, o.y, 0, w, d, 0.34, dark(c, .35));
        for (let k = 0; k < 7; k++) g += strip(o.x + 0.12 + k * 0.22, o.x + 0.22 + k * 0.22, o.y + d, 0.06, 0.28, lite(c, .2), .55);
        g += box(o.x + 0.5, o.y + 0.28, 0.34, 0.7, 0.6, 0.1, c);
        g += `<polygon points="${pts([[o.x + 0.62, o.y + 0.38, 0.45], [o.x + 1.08, o.y + 0.38, 0.45], [o.x + 1.08, o.y + 0.78, 0.45], [o.x + 0.62, o.y + 0.78, 0.45]])}" fill="${lite(c, .55)}" class="glow" opacity=".9"/>`;
        return { svg: g, top: [o.x + w / 2, o.y + d / 2, 0.5] };
      },
      coins(o) {
        const n = +o.n || 5, c = col(o.c, "gold"); let g = shadow(o.x - .4, o.y - .4, .8, .8);
        for (let k = 0; k < n; k++) g += `<g class="coin" data-k="${k}">${cyl(o.x + ((k * 7) % 3 - 1) * 0.02, o.y, k * 0.13, 0.4, 0.11, c)}</g>`;
        return { svg: g, top: [o.x, o.y, n * 0.13 + 0.1] };
      },
      building(o) {
        const h = +o.h || 3.2, c = col(o.c, "glass"), w = 1.4;
        let g = shadow(o.x, o.y, w, w) + box(o.x, o.y, 0, w, w, h, c);
        const rows = Math.floor((h - 0.3) / 0.42);
        for (let r = 0; r < rows; r++) for (let k = 0; k < 3; k++) {
          const z = 0.25 + r * 0.42, lit = ((r * 3 + k) * 7 + Math.round(o.x * 3)) % 5 === 0;
          g += strip(o.x + 0.15 + k * 0.42, o.x + 0.42 + k * 0.42, o.y + w, z, z + 0.24, lit ? PAL.amber : lite(c, .35), lit ? .85 : .35);
          g += stripX(o.x + w, o.y + 0.15 + k * 0.42, o.y + 0.42 + k * 0.42, z, z + 0.24, lit ? PAL.amber : lite(c, .25), lit ? .6 : .22);
        }
        return { svg: g, top: [o.x + w / 2, o.y + w / 2, h] };
      },
      cloud(o) {
        const z = +o.z || 3.4, [cx, cy] = P(o.x, o.y, z), k = (+o.r || 1) * s;
        const c = col(o.c, "white");
        const circles = [[-1.0, 0.15, .62], [-0.35, -0.25, .8], [0.45, -0.1, .72], [1.05, 0.2, .5], [0, 0.28, .62]];
        const id = "cg" + (++uid);
        defs.push(`<linearGradient id="${id}" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#ffffff"/><stop offset="1" stop-color="${mix(c, "#9db8ff", .45)}"/></linearGradient>`);
        let g = `<ellipse cx="${cx}" cy="${cy + k * 2.2}" rx="${k * 1.4}" ry="${k * .35}" fill="#000" opacity=".22" filter="url(#isoBlur)"/>`;
        g += `<g class="float">` + circles.map(([dx, dy, r]) => `<circle cx="${(cx + dx * k).toFixed(1)}" cy="${(cy + dy * k).toFixed(1)}" r="${(r * k).toFixed(1)}" fill="url(#${id})"/>`).join("") + `</g>`;
        return { svg: g, top: [o.x, o.y, z + 0.9] };
      },
      person(o) {
        const c = col(o.c, "amber"); const [hx, hy] = P(o.x, o.y, 0.62 + 0.3);
        let g = `<ellipse cx="${P(o.x, o.y, 0)[0]}" cy="${P(o.x, o.y, 0)[1]}" rx="${s * .45}" ry="${s * .22}" fill="#000" opacity=".3" filter="url(#isoBlur)"/>`;
        g += cyl(o.x, o.y, 0, 0.27, 0.62, c);
        g += `<circle cx="${hx.toFixed(1)}" cy="${hy.toFixed(1)}" r="${(s * 0.21).toFixed(1)}" fill="${grad("#ffe9cf", "#d9b390", "v")}"/>`;
        return { svg: g, top: [o.x, o.y, 1.25] };
      },
      monitor(o) {
        const c = col(o.c, "navy"); const w = 1.6;
        let g = shadow(o.x + .5, o.y, .6, .4) + box(o.x + 0.7, o.y + 0.1, 0, 0.2, 0.2, 0.4, dark(c, .2));
        g += box(o.x, o.y, 0.4, w, 0.1, 1.0, dark(c, .3));
        g += `<polygon points="${pts([[o.x + 0.06, o.y + 0.1, 0.46], [o.x + w - 0.06, o.y + 0.1, 0.46], [o.x + w - 0.06, o.y + 0.1, 1.34], [o.x + 0.06, o.y + 0.1, 1.34]])}" fill="${lite(c, .1)}"/>`;
        const hs = [0.25, 0.42, 0.33, 0.6, 0.5, 0.72];
        hs.forEach((h, i) => { g += strip(o.x + 0.18 + i * 0.22, o.x + 0.32 + i * 0.22, o.y + 0.1, 0.55, 0.55 + h, i === 5 ? PAL.amber : PAL.teal, .9); });
        return { svg: g, top: [o.x + w / 2, o.y, 1.45] };
      },
      tokens(o) {
        const n = +o.n || 5; let g = "";
        for (let k = 0; k < n; k++) { const c = k % 2 ? PAL.sky : PAL.violet; g += `<g class="tok" data-k="${k}">` + shadow(o.x + k * 0.5, o.y, .34, .34) + box(o.x + k * 0.5, o.y, +o.z || 0, 0.36, 0.36, 0.36, c) + `</g>`; }
        return { svg: g, top: [o.x + n * 0.25, o.y + 0.2, 0.6] };
      },
      invoice(o) {
        const c = col(o.c, "paper"); const w = +o.w || 1.5, d = +o.d || 1.9;
        let g = shadow(o.x, o.y, w, d) + box(o.x, o.y, 0, w, d, 0.05, c, { flatTop: true });
        for (let k = 0; k < 5; k++) g += `<polygon points="${pts([[o.x + 0.2, o.y + 0.35 + k * 0.26, 0.06], [o.x + w - 0.5 + (k % 2) * 0.2, o.y + 0.35 + k * 0.26, 0.06], [o.x + w - 0.5 + (k % 2) * 0.2, o.y + 0.43 + k * 0.26, 0.06], [o.x + 0.2, o.y + 0.43 + k * 0.26, 0.06]])}" fill="#9aa6c2" opacity=".55"/>`;
        g += `<polygon points="${pts([[o.x + 0.2, o.y + d - 0.45, 0.06], [o.x + w - 0.2, o.y + d - 0.45, 0.06], [o.x + w - 0.2, o.y + d - 0.2, 0.06], [o.x + 0.2, o.y + d - 0.2, 0.06]])}" fill="${PAL.amber}"/>`;
        return { svg: g, top: [o.x + w / 2, o.y + d / 2, 0.1] };
      },
      turbine(o) {
        const h = +o.h || 2.8; let g = shadow(o.x, o.y, .2, .2) + box(o.x, o.y, 0, 0.14, 0.14, h, "#cfd7ea");
        const [hx, hy] = P(o.x + 0.07, o.y + 0.07, h + 0.1);
        g += `<g class="rotor" data-cx="${hx.toFixed(1)}" data-cy="${hy.toFixed(1)}">` + [0, 120, 240].map(a => `<path transform="rotate(${a} ${hx.toFixed(1)} ${hy.toFixed(1)})" d="M${hx},${hy} q${s * .12},${-s * .5} 0,${-s * 1.25} q${-s * .08},${s * .6} 0,${s * 1.25}z" fill="#eef2fb"/>`).join("") + `<circle cx="${hx}" cy="${hy}" r="${s * .08}" fill="#fff"/></g>`;
        return { svg: g, top: [o.x, o.y, h + 1.3] };
      },
      tree(o) {
        const c = col(o.c, "green"); const k = +o.k || 1;
        let g = shadow(o.x - .3, o.y - .3, .6, .6) + box(o.x - .07, o.y - .07, 0, 0.14, 0.14, 0.4, "#7a5534");
        const [ax, ay] = P(o.x, o.y, 1.9 * k), [bx, by] = P(o.x, o.y, 0.35);
        g += `<polygon points="${ax},${ay} ${bx - s * .62 * k},${by} ${bx},${by + s * .18} " fill="${lite(c, .15)}"/><polygon points="${ax},${ay} ${bx},${by + s * .18} ${bx + s * .62 * k},${by}" fill="${dark(c, .2)}"/>`;
        return { svg: g, top: [o.x, o.y, 2.0 * k] };
      },
      bucket(o) {
        const c = col(o.c, "teal"); const [cx, cy, rx, ry] = ellipse(o.x, o.y, 0.8, 0.62);
        let g = shadow(o.x - .6, o.y - .6, 1.2, 1.2) + cyl(o.x, o.y, 0, 0.62, 0.8, c);
        g += `<ellipse cx="${cx}" cy="${cy}" rx="${rx * .82}" ry="${ry * .82}" fill="${dark(c, .5)}"/>`;
        return { svg: g, top: [o.x, o.y, 0.95] };
      },
      lock(o) {
        const c = col(o.c, "gold"); let g = shadow(o.x, o.y, .9, .5) + box(o.x, o.y, 0, 0.9, 0.5, 0.7, c);
        const [a1, b1] = P(o.x + 0.2, o.y + 0.25, 0.7), [a2, b2] = P(o.x + 0.7, o.y + 0.25, 0.7);
        g += `<path d="M${a1},${b1} v${-s * .35} a${(a2 - a1) / 2},${(a2 - a1) / 2} 0 0 1 ${a2 - a1},${b2 - b1} v${s * .35}" fill="none" stroke="#cfd7ea" stroke-width="${s * .09}" stroke-linecap="round"/>`;
        const [kx, ky] = P(o.x + 0.45, o.y + 0.5, 0.38); g += `<circle cx="${kx}" cy="${ky}" r="${s * .07}" fill="${dark(c, .55)}"/>`;
        return { svg: g, top: [o.x + .45, o.y + .25, 1.2] };
      },
      chip(o) { return OBJ.gpu(o); },
    };

    function parse(spec) {
      return spec.split(";").map(t => t.trim()).filter(Boolean).map(t => {
        const [head, ...rest] = t.split(/\s+/);
        const [name, at] = head.split("@");
        const [x, y, z] = (at || "0,0").split(",").map(Number);
        const o = { name, x: x || 0, y: y || 0 };
        if (!isNaN(z)) o.z = z;
        rest.forEach(kv => { const [k, v] = kv.split("="); o[k] = v === undefined ? true : v; });
        return o;
      });
    }

    function build(spec, links) {
      defs.length = 0;
      const items = parse(spec);
      const order = items.map((o, i) => ({ o, i })).sort((a, b) => {
        const ga = a.o.name === "platform" ? -1 : 0, gb = b.o.name === "platform" ? -1 : 0;
        if (ga !== gb) return ga - gb;
        return (a.o.x + a.o.y) - (b.o.x + b.o.y) || (a.o.z || 0) - (b.o.z || 0);
      });
      const out = [], anchors = [];
      order.forEach(({ o, i }) => {
        const f = OBJ[o.name] || OBJ.box;
        const r = f(o);
        anchors[i] = P(...r.top);
        out.push(`<g class="iso-o" data-i="${i}" data-name="${o.name}">${r.svg}</g>`);
      });
      let linkSvg = "";
      (links || []).forEach((l, k) => {
        const a = anchors[l[0]], b = anchors[l[1]];
        if (!a || !b) return;
        const mx = (a[0] + b[0]) / 2, my = Math.min(a[1], b[1]) - 60;
        linkSvg += `<path class="iso-link" data-k="${k}" d="M${a[0]},${a[1]} Q${mx},${my} ${b[0]},${b[1]}" fill="none" stroke="${PAL.amber}" stroke-width="3" stroke-linecap="round" stroke-dasharray="2 12"/>`;
      });
      const svg = `<defs><filter id="isoBlur" x="-50%" y="-50%" width="200%" height="200%"><feGaussianBlur stdDeviation="6"/></filter>` +
        `<filter id="isoGlow" x="-80%" y="-80%" width="260%" height="260%"><feGaussianBlur stdDeviation="18"/></filter>${defs.join("")}</defs>` +
        `<g class="iso-root">${out.join("")}${linkSvg}</g>`;
      return { svg, anchors, items };
    }
    return { build, P, parse };
  }

  window.IsoKit = { Iso, PAL };
})();
