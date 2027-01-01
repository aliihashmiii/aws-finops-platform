/* Ali Hashmi Personal University: a private, single learner campus.
   Vanilla JS, hash routing. Nothing loads until the server confirms the sign-in:
   lesson content, videos and progress all come from /api/university and need the session cookie. */
(function () {
  "use strict";
  const API = "/api/university";
  const $ = (s, r = document) => r.querySelector(s);
  const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const KEY = "personal-university-cache-v1";

  async function api(path, opts = {}) {
    const res = await fetch(API + path, Object.assign({ credentials: "same-origin", headers: { "Content-Type": "application/json" } }, opts));
    let data = null; try { data = await res.json(); } catch (e) { data = null; }
    if (!res.ok) { const err = new Error((data && data.detail) || "Something went wrong. Try again."); err.status = res.status; throw err; }
    return data;
  }

  // ---------- Sign in ----------
  const CREST = '<div class="crest">AH</div>';
  function authShell(inner) {
    return `<div class="auth"><div class="auth-card card">
<div class="auth-brand">${CREST}<div><b>Ali Hashmi</b><span>Personal University</span></div></div>${inner}
<p class="muted small auth-foot">Private campus. Only the owner's email can sign in.</p></div></div>`;
  }
  function renderAuth(status, mode, note) {
    const app = $("#app");
    if (!status.configured) {
      app.innerHTML = authShell(`<h1>Not set up yet</h1><p>The server is missing its owner email setting, so nobody can sign in. Add UNIVERSITY_EMAIL in the hosting settings and reload.</p>`);
      return;
    }
    mode = mode || (status.has_password ? "login" : "first");
    const intro = {
      login: `<h1>Sign in</h1><p class="muted">Welcome back. Pick up where you left off.</p>`,
      first: `<h1>Set your password</h1><p class="muted">First visit. Enter your email and I'll send a 6 digit code to ${esc(status.code_goes_to || "your inbox")}. Then choose your own password.</p>`,
      reset: `<h1>Reset your password</h1><p class="muted">Enter your email and I'll send a 6 digit code to ${esc(status.code_goes_to || "your inbox")}.</p>`,
      quick: `<h1>Sign in with a code</h1><p class="muted">No password needed. I'll email a 6 digit code to ${esc(status.code_goes_to || "your inbox")}.</p>`,
      quickcode: `<h1>Check your email</h1><p class="muted">Enter the code sent to ${esc(status.code_goes_to || "your inbox")}. It works once, for 15 minutes.</p>`,
      code: `<h1>Check your email</h1><p class="muted">A code is on its way to ${esc(status.code_goes_to || "your inbox")}. It works for 15 minutes. Check spam if you don't see it.</p>`
    }[mode];
    let form = "";
    if (mode === "login") form = `<form id="f-login"><label>Email<input name="email" type="email" autocomplete="username" required></label>
<label>Password<input name="password" type="password" autocomplete="current-password" required></label>
<button class="btn wide">Sign in</button></form><p class="auth-links"><a href="#" data-mode="quick">Email me a sign-in code instead</a> · <a href="#" data-mode="reset">Forgot your password?</a></p>`;
    if (mode === "quick") form = `<form id="f-code" data-next="quickcode"><label>Email<input name="email" type="email" autocomplete="username" required value="${esc(sessionStorage.getItem("apu-email") || "")}"></label>
<button class="btn wide">Email me a sign-in code</button></form><p class="auth-links"><a href="#" data-mode="${status.has_password ? "login" : "first"}">Back</a></p>`;
    if (mode === "quickcode") form = `<form id="f-quick"><input type="hidden" name="email" value="${esc(sessionStorage.getItem("apu-email") || "")}">
<label>6 digit code<input name="code" inputmode="numeric" autocomplete="one-time-code" pattern="[0-9]{6}" maxlength="6" required></label>
<button class="btn wide">Sign in</button></form><p class="auth-links"><a href="#" data-mode="quick">Send a new code</a> · <a href="#" data-mode="${status.has_password ? "login" : "first"}">${status.has_password ? "Use my password" : "Set a password instead"}</a></p>`;
    if (mode === "first" || mode === "reset") form = `<form id="f-code"><label>Email<input name="email" type="email" autocomplete="username" required value="${esc(sessionStorage.getItem("apu-email") || "")}"></label>
<button class="btn wide">Email me a code</button></form>${status.has_password ? `<p class="auth-links"><a href="#" data-mode="login">Back to sign in</a></p>` : `<p class="auth-links"><a href="#" data-mode="quick">Or sign in with a code for now, and set a password later</a></p>`}`;
    if (mode === "code") form = `<form id="f-set"><input type="hidden" name="email" value="${esc(sessionStorage.getItem("apu-email") || "")}">
<label>6 digit code<input name="code" inputmode="numeric" autocomplete="one-time-code" pattern="[0-9]{6}" maxlength="6" required></label>
<label>New password <small class="muted">(at least 12 characters)</small><input name="password" type="password" autocomplete="new-password" minlength="12" required></label>
<label>Type it again<input name="password2" type="password" autocomplete="new-password" minlength="12" required></label>
<button class="btn wide">Save password and enter</button></form><p class="auth-links"><a href="#" data-mode="${status.has_password ? "reset" : "first"}">Send a new code</a></p>`;
    app.innerHTML = authShell(`${intro}<p class="auth-msg" id="amsg" role="status">${note ? esc(note) : ""}</p>${form}`);
    const msg = (t, bad) => { const m = $("#amsg"); m.textContent = t; m.classList.toggle("bad", !!bad); };
    app.querySelectorAll("[data-mode]").forEach((a) => a.addEventListener("click", (e) => { e.preventDefault(); renderAuth(status, a.dataset.mode); }));
    const busy = (f, on) => { const b = f.querySelector("button"); b.disabled = on; };
    const fl = $("#f-login");
    if (fl) fl.addEventListener("submit", async (e) => {
      e.preventDefault(); busy(fl, true); msg("Signing in…");
      try { await api("/login", { method: "POST", body: JSON.stringify({ email: fl.elements.email.value, password: fl.elements.password.value }) }); boot(); }
      catch (err) { msg(err.message, true); busy(fl, false); }
    });
    const fc = $("#f-code");
    if (fc) fc.addEventListener("submit", async (e) => {
      e.preventDefault(); busy(fc, true); msg("Sending…");
      try { sessionStorage.setItem("apu-email", fc.elements.email.value.trim()); await api("/request-code", { method: "POST", body: JSON.stringify({ email: fc.elements.email.value }) }); renderAuth(status, fc.dataset.next || "code"); }
      catch (err) { msg(err.message, true); busy(fc, false); }
    });
    const fq = $("#f-quick");
    if (fq) fq.addEventListener("submit", async (e) => {
      e.preventDefault(); busy(fq, true); msg("Signing in…");
      try { await api("/login-code", { method: "POST", body: JSON.stringify({ email: fq.elements.email.value, code: fq.elements.code.value }) }); boot(); }
      catch (err) { msg(err.message, true); busy(fq, false); }
    });
    const fs = $("#f-set");
    if (fs) fs.addEventListener("submit", async (e) => {
      e.preventDefault();
      if (fs.elements.password.value !== fs.elements.password2.value) { msg("The two passwords don't match.", true); return; }
      busy(fs, true); msg("Saving…");
      try { await api("/set-password", { method: "POST", body: JSON.stringify({ email: fs.elements.email.value, code: fs.elements.code.value, password: fs.elements.password.value }) }); boot(); }
      catch (err) { msg(err.message, true); busy(fs, false); }
    });
  }

  async function boot() {
    $("#app").innerHTML = `<div class="auth"><p class="auth-loading">Opening your campus…</p></div>`;
    let status;
    try { status = await api("/status"); }
    catch (e) { $("#app").innerHTML = authShell(`<h1>Can't reach the campus</h1><p>${esc(e.message)}</p><p><button class="btn" onclick="location.reload()">Try again</button></p>`); return; }
    if (!status.signed_in) { try { localStorage.removeItem(KEY); } catch (e) { /* ignore */ } renderAuth(status); return; }
    try {
      const [content, progress] = await Promise.all([api("/content"), api("/progress")]);
      campus(content, progress);
    } catch (e) {
      if (e.status === 401) { renderAuth(status, "login", "Your session ended. Please sign in again."); return; }
      $("#app").innerHTML = authShell(`<h1>Can't load your lessons</h1><p>${esc(e.message)}</p><p><button class="btn" onclick="location.reload()">Try again</button></p>`);
    }
  }

  function campus(U, remote) {
  const $ = (s, r = document) => r.querySelector(s);
  const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const today = () => new Date().toISOString().slice(0, 10);
  const lessons = U.tracks.flatMap((t) => t.lessons.map((l, i) => ({ ...l, track: t, index: i })));
  const byId = Object.fromEntries(lessons.map((l) => [l.id, l]));
  const trackById = Object.fromEntries(U.tracks.map((t) => [t.id, t]));
  const money = (n, d = 2) => "$" + Number(n || 0).toLocaleString("en-US", { minimumFractionDigits: d, maximumFractionDigits: d });
  const pct = (n, d = 0) => (Number(n) * 100).toFixed(d) + "%";

  // ---------- State and sync ----------
  // The real copy lives on the server, in private storage that only a signed in session can read or write.
  // This browser keeps a cache so a slow connection never loses a note; it is wiped on sign out.
  const blank = () => ({ completed: {}, quiz: {}, notes: {}, cases: {}, days: [], cards: {}, videos: {}, updated: 0 });
  let state = Object.assign(blank(), safeParse(lsGet()));
  let syncStatus = "saving";
  let saveTimer = null;

  function safeParse(s) { try { return JSON.parse(s) || {}; } catch (e) { return {}; } }
  function lsGet() { try { return localStorage.getItem(KEY); } catch (e) { return null; } }
  function lsSet() { try { localStorage.setItem(KEY, JSON.stringify(state)); } catch (e) { /* storage blocked */ } }
  function setSync(s) { syncStatus = s; const el = $("#sync"); if (el) { el.textContent = { synced: "Saved to your private campus", saving: "Saving…", local: "Saved in this browser, will sync", error: "Couldn't save to the server, kept in this browser", signedout: "Signed out" }[s]; el.dataset.s = s; } }

  const remoteState = remote && remote.state ? remote.state : null;
  if (remoteState && (remoteState.updated || 0) >= (state.updated || 0)) { state = Object.assign(blank(), remoteState); lsSet(); syncStatus = "synced"; }
  else if ((state.updated || 0) > ((remoteState && remoteState.updated) || 0)) { setTimeout(pushRemote, 50); }
  else syncStatus = "synced";

  let pushing = false, again = false;
  async function pushRemote() {
    if (pushing) { again = true; return; }
    pushing = true; setSync("saving");
    try { await api("/progress", { method: "PUT", body: JSON.stringify({ state }) }); setSync("synced"); }
    catch (e) { if (e.status === 401) { setSync("signedout"); boot(); } else setSync("error"); }
    pushing = false;
    if (again) { again = false; pushRemote(); }
  }
  function save() {
    state.updated = Date.now();
    if (!state.days.includes(today())) state.days.push(today());
    lsSet();
    clearTimeout(saveTimer);
    saveTimer = setTimeout(pushRemote, 700);
  }

  // ---------- Derived numbers ----------
  const trackProgress = (t) => t.lessons.filter((l) => state.completed[l.id]).length / t.lessons.length;
  const overall = () => lessons.filter((l) => state.completed[l.id]).length / lessons.length;
  function certReadiness(c) {
    const ls = c.tracks.flatMap((id) => trackById[id].lessons);
    const done = ls.filter((l) => state.completed[l.id]).length;
    const scored = ls.filter((l) => state.quiz[l.id]);
    const avg = scored.length ? scored.reduce((a, l) => a + state.quiz[l.id].best, 0) / scored.length : 0;
    return { lessons: done / ls.length, quiz: avg, n: ls.length, done };
  }
  function streak() {
    const set = new Set(state.days); let n = 0; const d = new Date();
    if (!set.has(today())) d.setDate(d.getDate() - 1);
    while (set.has(d.toISOString().slice(0, 10))) { n++; d.setDate(d.getDate() - 1); }
    return n;
  }
  const nextLesson = () => lessons.find((l) => !state.completed[l.id]);

  // ---------- Layout ----------
  const NAV = [["home", "Campus", "home", ["home"]], ["path", "My Path", "path", ["path"]], ["tracks", "Courses", "book", ["tracks", "track", "lesson"]], ["labs", "Labs", "flask", ["labs", "lab"]], ["cases", "Case Room", "brief", ["cases"]], ["review", "Review", "cards", ["review"]], ["glossary", "Glossary", "abc", ["glossary"]]];
  const ICON = {
    home: '<path d="M3 11l9-7 9 7v9a1 1 0 0 1-1 1h-5v-6H9v6H4a1 1 0 0 1-1-1z"/>',
    path: '<circle cx="6" cy="18" r="2"/><circle cx="18" cy="6" r="2"/><path d="M8 18h5a4 4 0 0 0 0-8h-2a4 4 0 0 1 0-8h5"/>',
    book: '<path d="M4 5a2 2 0 0 1 2-2h13v16H6a2 2 0 0 0-2 2z"/><path d="M4 19V5"/>',
    flask: '<path d="M9 3h6M10 3v6l-5 9a2 2 0 0 0 2 3h10a2 2 0 0 0 2-3l-5-9V3"/>',
    brief: '<rect x="3" y="7" width="18" height="13" rx="2"/><path d="M8 7V5a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/>',
    cards: '<rect x="3" y="6" width="14" height="14" rx="2"/><path d="M7 3h12a2 2 0 0 1 2 2v12"/>',
    abc: '<path d="M4 19l4-14 4 14M5.5 14h5M15 5h3a2.5 2.5 0 0 1 0 5h-3zM15 10h3.5a2.5 2.5 0 0 1 0 5H15z"/>'
  };
  const icon = (n) => `<svg viewBox="0 0 24 24" class="ic" aria-hidden="true">${ICON[n] || ""}</svg>`;
  const lu = (n, cls) => `<svg viewBox="0 0 24 24" class="${cls || "ic"}" aria-hidden="true">${(window.ICONS || {})[n] || ""}</svg>`;
  const TRACK_ICON = { foundations: "graduation-cap", focus: "receipt-text", optimize: "gauge", aifinops: "brain-circuit", aiecon: "chart-line", aistrategy: "target", greenops: "leaf", capstone: "trophy" };
  const ticon = (t) => `<span class="ticon" style="--c:${t.color}">${lu(TRACK_ICON[t.id] || "book-open")}</span>`;
  const playBtn = `<span class="play"><i>${lu("play")}</i></span>`;

  function shell(inner) {
    const page = route().page;
    return `
<aside class="side">
  <div class="brand"><div class="crest">AH</div><div><b>Ali Hashmi</b><span>Personal University</span></div></div>
  <nav>${NAV.map(([h, label, ic, pages]) => `<a href="#${h}" class="${pages.includes(page) ? "on" : ""}">${icon(ic)}${label}</a>`).join("")}</nav>
  <div class="side-foot"><div id="sync" data-s="${syncStatus}"></div><a href="#backup">Settings and backup</a><a href="#" id="signout">Sign out</a></div>
</aside>
<main class="main">${inner}</main>`;
  }

  function ring(v, size = 92, stroke = 9, color = "var(--accent)") {
    const r = (size - stroke) / 2, c = 2 * Math.PI * r;
    return `<svg width="${size}" height="${size}" class="ring"><circle cx="${size / 2}" cy="${size / 2}" r="${r}" stroke="var(--line)" stroke-width="${stroke}" fill="none"/><circle cx="${size / 2}" cy="${size / 2}" r="${r}" stroke="${color}" stroke-width="${stroke}" fill="none" stroke-linecap="round" stroke-dasharray="${c}" stroke-dashoffset="${c * (1 - v)}" transform="rotate(-90 ${size / 2} ${size / 2})"/><text x="50%" y="54%" text-anchor="middle" class="ring-t">${Math.round(v * 100)}%</text></svg>`;
  }
  const bar = (v, color) => `<div class="bar"><i style="width:${Math.round(v * 100)}%;background:${color || "var(--accent)"}"></i></div>`;

  // ---------- Views ----------
  function viewCampus() {
    const nx = nextLesson();
    const hour = new Date().getHours();
    const hello = hour < 12 ? "Good morning" : hour < 18 ? "Good afternoon" : "Good evening";
    const reviewDue = U.glossary.filter(([t]) => !state.cards[t] || state.cards[t].due <= today()).length;
    const recent = Object.entries(state.quiz).sort((a, b) => b[1].at - a[1].at).slice(0, 4);
    return `
<header class="hero">
  <div><p class="eyebrow">${new Date().toLocaleDateString("en-GB", { weekday: "long", day: "numeric", month: "long", year: "numeric" })}</p>
  <h1>${hello}, Ali.</h1>
  <p class="lede">Welcome to Ali Hashmi Personal University, your private campus for FinOps, AI FinOps and AI economics. Built for one learner, from a foundations refresh to master level, and mapped to the certifications you are chasing.</p></div>
  <div class="hero-ring">${ring(overall(), 120, 11)}<span>of the curriculum done</span></div>
</header>
<section class="grid3">
  <div class="card stat"><span>Study streak</span><b>${streak()} day${streak() === 1 ? "" : "s"}</b><small>${state.days.length} study days in total</small></div>
  <div class="card stat"><span>Lessons completed</span><b>${lessons.filter((l) => state.completed[l.id]).length} of ${lessons.length}</b><small>${U.tracks.length} tracks, ${U.labs.length} labs, ${U.cases.length} cases</small></div>
  <div class="card stat"><span>Cards due for review</span><b>${reviewDue}</b><small><a href="#review">Start a review</a></small></div>
</section>
${nx ? `<section class="card next cont" style="--c:${nx.track.color}">${nx.video ? `<a class="thumb" href="#lesson-${nx.id}" aria-label="Play ${esc(nx.title)}"><img src="${API}/poster/${esc(nx.id)}" alt="" loading="lazy">${playBtn}</a>` : ticon(nx.track)}<div><p class="eyebrow">${state.videos[nx.id] || state.quiz[nx.id] ? "Continue" : "Up next"} · ${esc(nx.track.code)}</p><h2>${esc(nx.title)}</h2><p class="chips">${nx.video ? `<span class="chip">${lu("circle-play")}${nx.video_minutes || "?"} min video</span>` : ""}<span class="chip">${lu("book-open")}${nx.minutes} min read</span><span class="chip">${lu("list-checks")}${nx.quiz.length} questions</span>${nx.cases && nx.cases.length ? `<span class="chip accent">${lu("building-2")}${nx.cases.map((c) => esc(c.company)).join(", ")}</span>` : ""}</p><p style="margin-top:16px"><a class="btn" href="#lesson-${nx.id}">${nx.video ? lu("play") + " Watch now" : "Continue learning"}</a></p></div></section>` : `<section class="card next"><div><h2>You finished every lesson.</h2><p>Work the Case Room and the capstone next.</p></div><a class="btn" href="#cases">Open the Case Room</a></section>`}
<section class="cols">
  <div class="card"><h3>Certification readiness</h3>${U.certs.map((c) => { const r = certReadiness(c); return `<div class="cert"><div class="cert-h"><b>${esc(c.name)}</b><span class="pill">${esc(c.status)}</span></div><div class="cert-row"><span>Lessons</span>${bar(r.lessons)}<em>${r.done}/${r.n}</em></div><div class="cert-row"><span>Quiz average</span>${bar(r.quiz, "var(--good)")}<em>${pct(r.quiz)}</em></div></div>`; }).join("")}</div>
  <div class="card"><h3>Tracks</h3>${U.tracks.map((t) => `<a class="trow" href="#track-${t.id}"><span class="dot" style="background:${t.color}"></span><span class="tname"><b>${esc(t.code)}</b> ${esc(t.title)}</span>${bar(trackProgress(t), t.color)}<em>${pct(trackProgress(t))}</em></a>`).join("")}</div>
</section>
<section class="card"><h3>Recent quiz results</h3>${recent.length ? `<table class="t"><tr><th>Lesson</th><th>Best</th><th>Last</th><th>Attempts</th></tr>${recent.map(([id, q]) => `<tr><td><a href="#lesson-${id}">${esc(byId[id] ? byId[id].title : id)}</a></td><td>${pct(q.best)}</td><td>${pct(q.last)}</td><td>${q.attempts}</td></tr>`).join("")}</table>` : `<p class="muted">No quizzes yet. Every lesson ends with one.</p>`}</section>`;
  }

  function viewPath() {
    return `<header class="ph"><h1>My Path</h1><p class="lede">The order I recommend: refresh what you know, go deep on data and optimization, then AI FinOps, AI economics and AI strategy, and finish in the Master Studio.</p></header>
<div class="path">${U.tracks.map((t, i) => `
<div class="pnode"><div class="pnum" style="background:${t.color}">${i + 1}</div><div class="card pcard">
<div class="pc-h"><div><p class="eyebrow">${esc(t.code)} · ${esc(t.level)}</p><h2><a href="#track-${t.id}">${esc(t.title)}</a></h2></div>${ring(trackProgress(t), 64, 7, t.color)}</div>
<p>${esc(t.summary)}</p><p class="maps">${t.maps.map((m) => `<span class="pill">${esc(m)}</span>`).join(" ")}</p>
<ol class="plist">${t.lessons.map((l) => `<li class="${state.completed[l.id] ? "done" : ""}"><a href="#lesson-${l.id}">${esc(l.title)}</a><span>${l.minutes} min${state.quiz[l.id] ? " · quiz " + pct(state.quiz[l.id].best) : ""}</span></li>`).join("")}</ol>
</div></div>`).join("")}</div>`;
  }

  function viewTracks() {
    return `<header class="ph"><h1>Courses</h1><p class="lede">${U.tracks.length} tracks and ${lessons.length} lessons, all written from public sources and cited in every lesson.</p></header>
<div class="tgrid">${U.tracks.map((t) => `<a class="card tcard" href="#track-${t.id}" style="--c:${t.color}">${ticon(t)}<p class="eyebrow">${esc(t.code)} · ${esc(t.level)}</p><h2>${esc(t.title)}</h2><p>${esc(t.summary)}</p><div class="tc-f">${bar(trackProgress(t), t.color)}<span>${t.lessons.length} lessons · ${t.lessons.reduce((a, l) => a + l.minutes, 0)} min</span></div></a>`).join("")}</div>`;
  }

  function viewTrack(id) {
    const t = trackById[id]; if (!t) return notFound();
    return `<header class="ph" style="--c:${t.color}"><p class="eyebrow"><a href="#tracks">Courses</a> / ${esc(t.code)}</p><div style="display:flex;gap:16px;align-items:center">${ticon(t)}<h1 style="margin:0">${esc(t.title)}</h1></div><p class="lede">${esc(t.summary)}</p><p class="maps">${t.maps.map((m) => `<span class="pill">${esc(m)}</span>`).join(" ")}</p></header>
<div class="lgrid">${t.lessons.map((l, i) => `<a class="card lcard ${state.completed[l.id] ? "done" : ""}" href="#lesson-${l.id}" style="--c:${t.color}">${l.video ? `<span class="thumb"><img src="${API}/poster/${esc(l.id)}" alt="" loading="lazy">${playBtn}${state.completed[l.id] ? `<span class="badge-done chip good">${lu("check")}Done</span>` : ""}</span>` : ""}<span class="lc-b"><small><span>Lesson ${i + 1}</span>${l.video_minutes ? `<span>${l.video_minutes} min video</span>` : ""}<span>${l.minutes} min read</span>${state.quiz[l.id] ? `<span>quiz ${pct(state.quiz[l.id].best)}</span>` : ""}</small><b>${esc(l.title)}</b>${l.cases && l.cases.length ? `<small class="cos">${lu("building-2")}${l.cases.map((c) => esc(c.company)).join(" · ")}</small>` : ""}</span></a>`).join("")}</div>
${U.labs.filter((x) => x.track === id).map((x) => `<a class="card lablink" href="#lab-${x.id}"><b>Lab: ${esc(x.title)}</b><span>${esc(x.summary)}</span></a>`).join("")}`;
  }

  function fmtTime(s) { s = Math.max(0, Math.round(s)); return Math.floor(s / 60) + ":" + String(s % 60).padStart(2, "0"); }
  const MM_COLORS = ["#2f6fed", "#0f9f8c", "#c98a1e", "#6d5ce8", "#d2543f", "#1f9d55"];
  function mapSection(l) {
    const rm = l.roadmap || [], mm = l.mindmap;
    if (!mm && !rm.length) return "";
    const road = rm.length ? `<div class="road">${rm.map((s, i) => `<div class="stop"><span class="dot">${lu(s.icon || "flag")}</span><b>${i + 1}. ${esc(s.label)}</b><small>${esc(s.detail || "")}</small></div>`).join("")}</div>` : "";
    let map = "";
    if (mm && (mm.branches || []).length) {
      const br = mm.branches.map((b, i) => `<div class="br" style="--c:${MM_COLORS[i % MM_COLORS.length]}"><div class="t"><i>${lu(b.icon || "circle-dot")}</i>${esc(b.label)}</div>${b.detail ? `<p>${esc(b.detail)}</p>` : ""}</div>`);
      const half = Math.ceil(br.length / 2);
      map = `<div class="mmap"><div class="col l">${br.slice(0, half).join("")}</div><div class="hub">${esc(mm.center || l.title)}</div><div class="col r">${br.slice(half).join("")}</div></div>`;
    }
    return `<section id="s-map" class="card lmap"><div class="sec-title"><span class="iconbox">${lu("network")}</span><h2>Lesson <em class="serif">map</em></h2></div><p class="sub">The path through this lesson, then the whole idea on one page.</p>${road}${map}</section>`;
  }
  function wordsSection(l) {
    const terms = l.terms || [];
    if (!terms.length) return "";
    return `<section id="s-words" class="card words"><div class="sec-title"><span class="iconbox">${lu("book-a")}</span><h2>New <em class="serif">words</em></h2></div><p class="sub">Every term from the video, in plain words with an everyday example. Tap Watch to hear it explained.</p><div class="words-grid">${terms.map((w) => `<article class="word-card"><div class="wh"><div><h3>${esc(w.term)}</h3>${w.sub ? `<div class="wsub">${esc(w.sub)}</div>` : ""}</div>${l.video && w.t != null ? `<button class="jump" data-seek="${w.t}">${lu("circle-play")}Watch</button>` : ""}</div><dl>${(w.rows || []).map((r) => `<div><dt>${esc(r.label)}</dt><dd>${esc(r.text)}</dd></div>`).join("")}</dl></article>`).join("")}</div></section>`;
  }
  function viewLesson(id) {
    const l = byId[id]; if (!l) return notFound();
    const t = l.track, prev = t.lessons[l.index - 1], next = t.lessons[l.index + 1];
    const q = state.quiz[id];
    const done = !!state.completed[id];
    const terms = Object.fromEntries((U.glossary || []).map(([k, v]) => [k.toLowerCase(), v]));
    const cases = l.cases || [];
    const steps = [["watch", "circle-play", "Watch"], ...(l.mindmap || (l.roadmap || []).length ? [["map", "network", "Lesson map"]] : []), ...((l.terms || []).length ? [["words", "book-a", "New words"]] : []), ["takeaways", "lightbulb", "Key ideas"], ["cases", "building-2", "Real companies"], ["read", "book-open", "Read"], ["practice", "wrench", "Practice"], ["quiz", "list-checks", "Quiz"], ["notes", "notebook-pen", "Notes"]]
      .filter(([k]) => (k !== "watch" || l.video) && (k !== "takeaways" || (l.takeaways && l.takeaways.length)) && (k !== "cases" || cases.length));
    const host = (u) => { try { return new URL(u).hostname.replace(/^www\./, ""); } catch (e) { return ""; } };
    const allSources = [...cases.filter((c) => c.url).map((c) => [c.source || c.company, c.url]), ...l.sources].filter(([, u], i, arr) => arr.findIndex(([, v]) => v === u) === i);
    return `<article class="lesson2" style="--c:${t.color}">
<header class="l-head">
  <p class="crumbs"><a href="#tracks">Courses</a> <span>/</span> <a href="#track-${t.id}">${esc(t.code)} ${esc(t.title)}</a> <span>/</span> Lesson ${l.index + 1} of ${t.lessons.length}</p>
  <h1>${esc(l.title)}</h1>
  <div class="chips">${l.video ? `<span class="chip">${lu("circle-play")}${l.video_minutes || "?"} min video</span>` : ""}<span class="chip">${lu("book-open")}${l.minutes} min read</span><span class="chip">${lu("list-checks")}${l.quiz.length} questions</span>${cases.length ? `<span class="chip accent">${lu("building-2")}${cases.length === 1 ? "1 real company case" : cases.length + " real company cases"}</span>` : ""}${done ? `<span class="chip good">${lu("graduation-cap")}Completed</span>` : q ? `<span class="chip">Best quiz ${pct(q.best)}</span>` : ""}</div>
</header>
<nav class="l-steps" aria-label="Lesson sections">${steps.map(([k, ic, label]) => `<a href="#" data-jump="${k}">${lu(ic)}${label}</a>`).join("")}</nav>
${l.video ? `<section id="s-watch" class="l-watch">
  <div class="player"><video id="vid" controls preload="metadata" playsinline poster="${API}/poster/${esc(id)}" src="${API}/video/${esc(id)}"><track kind="captions" srclang="en" label="English" src="${API}/captions/${esc(id)}" default></video>
    <div class="player-bar"><span class="muted small">${state.videos[id] ? lu("circle-check") + " Watched" : lu("captions") + " Captions are on. Use CC in the player to hide them."}</span><span class="speeds">${[1, 1.25, 1.5].map((s) => `<button class="speed" data-s="${s}">${s}x</button>`).join("")}</span></div>
  </div>
  ${l.chapters && l.chapters.length ? `<aside class="chapters card"><h3>Chapters</h3><ol>${l.chapters.map((c, i) => `<li><button class="chap" data-t="${c.t}" data-i="${i}"><span class="ct">${fmtTime(c.t)}</span><span>${esc(c.title)}</span></button></li>`).join("")}</ol>
  ${l.transcript ? `<details class="tx"><summary>Transcript</summary>${l.transcript.map((p) => `<p>${esc(p)}</p>`).join("")}</details>` : ""}</aside>` : ""}
</section>` : ""}
${mapSection(l)}${wordsSection(l)}${l.takeaways && l.takeaways.length ? `<section id="s-takeaways" class="card takeaways"><div class="sec-title"><span class="iconbox">${lu("lightbulb")}</span><h2>Key ideas</h2></div><div class="tk-grid">${l.takeaways.map((x, i) => `<div class="tk"><b>${String(i + 1).padStart(2, "0")}</b><span>${esc(x)}</span></div>`).join("")}</div></section>` : ""}
${cases.length ? `<section id="s-cases" class="card cases"><div class="sec-title"><span class="iconbox">${lu("building-2")}</span><h2>Inside real <em class="serif">companies</em></h2></div><p class="sub">What these companies shared publicly, in their own filings, blogs and reports. Every fact links to its source.</p><div class="case-grid">${cases.map((c) => `<article class="casecard"><div class="co"><div><p class="eyebrow">${esc(c.kind || "Public source")} · ${esc(c.year || "")}</p><h3>${esc(c.company)}</h3></div>${l.video && c.t != null ? `<button class="jump" data-seek="${c.t}">${lu("circle-play")}Watch</button>` : ""}</div>${c.headline ? `<p class="hl">${esc(c.headline)}</p>` : ""}<ul>${(c.facts || []).map((f) => `<li>${lu("check")}<span>${esc(f)}</span></li>`).join("")}</ul><div class="srcline">${c.url ? `<a href="${esc(c.url)}" target="_blank" rel="noopener noreferrer">${lu("external-link")}${esc(host(c.url))}</a>` : ""}<small>${esc(c.source || "")}</small></div></article>`).join("")}</div></section>` : ""}
<section class="card goals"><div class="sec-title"><span class="iconbox">${lu("target")}</span><h3 style="margin:0">By the end you can</h3></div><ul class="ticks">${l.objectives.map((o) => `<li>${esc(o)}</li>`).join("")}</ul></section>
<section id="s-read" class="card prose"><div class="sec-h"><div class="sec-title"><span class="iconbox">${lu("book-open")}</span><h2>Read</h2></div><span class="muted small">${l.minutes} min</span></div>${l.body}</section>
<section class="card terms"><div class="sec-title"><span class="iconbox">${lu("key-round")}</span><h3 style="margin:0">Key terms</h3></div><div class="term-list">${l.terms.map((x) => { const d = terms[String(x).toLowerCase()]; return d ? `<details class="term"><summary>${esc(x)}</summary><p>${esc(d)}</p></details>` : `<span class="term plain">${esc(x)}</span>`; }).join("")}</div></section>
<section id="s-practice" class="card practice"><div class="sec-title"><span class="iconbox">${lu("wrench")}</span><h2>Practice</h2></div><p>${esc(l.practice)}</p></section>
<section id="s-quiz" class="card quiz2"><div class="sec-h"><div class="sec-title"><span class="iconbox">${lu("list-checks")}</span><h2>Quiz</h2></div><span class="muted small">${q ? `Best ${pct(q.best)} · ${q.attempts} attempt${q.attempts === 1 ? "" : "s"}` : "Full marks completes the lesson"}</span></div>
${l.quiz.map((qq, i) => `<div class="qcard" data-i="${i}"><p class="qn">Question ${i + 1} of ${l.quiz.length}</p><p class="qq">${esc(qq.q)}</p><div class="opts">${qq.options.map((o, j) => `<button class="opt" data-j="${j}"><span class="ol">${"ABCD"[j]}</span><span>${esc(o)}</span></button>`).join("")}</div><p class="why" hidden></p></div>`).join("")}
<div class="qres" id="qres" hidden></div><button class="btn ghost" id="retry" hidden>Try again</button></section>
<section id="s-notes" class="card"><div class="sec-title"><span class="iconbox">${lu("notebook-pen")}</span><h2>Your notes</h2></div><textarea id="notes" rows="5" placeholder="Write what you want to remember, in your own words. It saves by itself.">${esc(state.notes[id] || "")}</textarea></section>
<section class="card src"><div class="sec-title"><span class="iconbox">${lu("library")}</span><h3 style="margin:0">Sources</h3></div><ul>${allSources.map(([n, u]) => `<li><a href="${esc(u)}" target="_blank" rel="noopener noreferrer">${esc(n)}</a> <span class="muted small">${esc(host(u))}</span></li>`).join("")}</ul><p class="muted small">FinOps Framework content is from the FinOps Foundation under CC BY 4.0. Company cases use only what each company published itself, and provider facts come from each provider's public pages; check current pricing before quoting it. Video illustrations are drawn for this university. Icons: Lucide (ISC). Fonts: Inter, Fraunces and JetBrains Mono (SIL OFL). Narration: the open source Kokoro voice.</p></section>
<footer class="l-foot">${prev ? `<a class="navcard" href="#lesson-${prev.id}"><small>← Previous</small><b>${esc(prev.title)}</b></a>` : "<span></span>"}
<button class="btn big ${done ? "ghost" : ""}" id="done">${done ? lu("circle-check") + " Completed (undo)" : lu("check") + " Mark lesson complete"}</button>
${next ? `<a class="navcard r" href="#lesson-${next.id}"><small>Next →</small><b>${esc(next.title)}</b></a>` : `<a class="navcard r" href="#track-${t.id}"><small>Course</small><b>Back to ${esc(t.code)}</b></a>`}</footer>
</article>`;
  }
  function bindLesson(id) {
    const l = byId[id]; if (!l) return;
    document.querySelectorAll("[data-jump]").forEach((a) => a.addEventListener("click", (e) => { e.preventDefault(); const el = $("#s-" + a.dataset.jump); if (el) el.scrollIntoView({ behavior: "smooth", block: "start" }); }));
    const vid = $("#vid");
    if (vid) {
      const speed = Number(localStorage.getItem("apu-speed") || 1); vid.playbackRate = speed;
      const marks = () => document.querySelectorAll(".speed").forEach((b) => b.classList.toggle("on", Number(b.dataset.s) === vid.playbackRate));
      marks();
      document.querySelectorAll(".speed").forEach((b) => b.addEventListener("click", () => { vid.playbackRate = Number(b.dataset.s); }));
      vid.addEventListener("ratechange", () => { marks(); try { localStorage.setItem("apu-speed", String(vid.playbackRate)); } catch (e) { /* ignore */ } });
      const tracks = vid.textTracks; if (tracks && tracks[0]) tracks[0].mode = "showing";
      const chaps = [...document.querySelectorAll(".chap")];
      chaps.forEach((b) => b.addEventListener("click", () => { vid.currentTime = Number(b.dataset.t) + 0.05; vid.play().catch(() => {}); }));
      vid.addEventListener("timeupdate", () => {
        let cur = 0; chaps.forEach((b, i) => { if (vid.currentTime + 0.2 >= Number(b.dataset.t)) cur = i; });
        chaps.forEach((b, i) => b.classList.toggle("on", i === cur));
      });
      vid.addEventListener("ended", () => { if (!state.videos[id]) { state.videos[id] = Date.now(); save(); } });
      document.querySelectorAll("[data-seek]").forEach((b) => b.addEventListener("click", () => { vid.currentTime = Number(b.dataset.seek) + 0.05; vid.scrollIntoView({ behavior: "smooth", block: "center" }); vid.play().catch(() => {}); }));
    }
    const notes = $("#notes");
    notes.addEventListener("input", () => { state.notes[id] = notes.value; save(); });
    $("#done").addEventListener("click", () => { if (state.completed[id]) delete state.completed[id]; else state.completed[id] = Date.now(); save(); render(); });
    const picks = {};
    const finish = () => {
      const right = l.quiz.filter((qq, i) => picks[i] === qq.answer).length;
      const score = right / l.quiz.length;
      const prev = state.quiz[id] || { best: 0, attempts: 0 };
      state.quiz[id] = { best: Math.max(prev.best, score), last: score, attempts: prev.attempts + 1, at: Date.now() };
      const full = score === 1;
      if (full && !state.completed[id]) state.completed[id] = Date.now();
      save();
      const r = $("#qres"); r.hidden = false; r.className = "qres " + (full ? "good" : "mid");
      r.innerHTML = full ? `<span class="iconbox">${lu("party-popper")}</span><div><b>${right} of ${l.quiz.length}. Full marks!</b><br>This lesson is now complete.</div>` : `<span class="iconbox">${lu("dumbbell")}</span><div><b>${right} of ${l.quiz.length} correct.</b><br>Read the explanations, then try again for full marks.</div>`;
      $("#retry").hidden = full;
    };
    document.querySelectorAll(".qcard").forEach((card) => {
      const i = Number(card.dataset.i), qq = l.quiz[i];
      card.querySelectorAll(".opt").forEach((btn) => btn.addEventListener("click", () => {
        if (picks[i] !== undefined) return;
        const j = Number(btn.dataset.j); picks[i] = j;
        card.querySelectorAll(".opt").forEach((b) => { const k = Number(b.dataset.j); b.disabled = true; if (k === qq.answer) b.classList.add("right"); else if (k === j) b.classList.add("wrong"); });
        const why = card.querySelector(".why"); why.hidden = false;
        why.innerHTML = `<b>${j === qq.answer ? "Correct." : "Not quite. The answer is " + esc(qq.options[qq.answer]) + "."}</b> ${esc(qq.why)}`;
        card.classList.add(j === qq.answer ? "ok" : "bad");
        if (Object.keys(picks).length === l.quiz.length) finish();
      }));
    });
    $("#retry").addEventListener("click", () => { render(); setTimeout(() => { const el = $("#s-quiz"); if (el) el.scrollIntoView({ block: "start" }); }, 30); });
  }

  // ---------- Labs ----------
  function viewLabs() {
    return `<header class="ph"><h1>Labs</h1><p class="lede">Hands on calculators for the math you will use at work and in exams. Change any number and the result updates.</p></header>
<div class="tgrid">${U.labs.map((x) => `<a class="card tcard" href="#lab-${x.id}" style="--c:${trackById[x.track].color}"><p class="eyebrow">${esc(trackById[x.track].code)}</p><h2>${esc(x.title)}</h2><p>${esc(x.summary)}</p></a>`).join("")}</div>`;
  }
  const field = (id, label, value, step = "any", suffix = "") => `<label class="f"><span>${label}</span><input type="number" id="${id}" value="${value}" step="${step}">${suffix ? `<em>${suffix}</em>` : ""}</label>`;
  const LABS = {
    commit: {
      html: () => `${field("od", "On Demand cost of the committed capacity per month", 10000, 100, "$")}${field("disc", "Commitment discount", 30, 1, "%")}${field("util", "Expected utilization of the commitment", 80, 1, "%")}`,
      calc: (v) => {
        const d = v.disc / 100, u = v.util / 100, paid = v.od * (1 - d), used = v.od * u;
        const net = used - paid, be = 1 - d;
        return `<div class="kpis"><div><span>Break even utilization</span><b>${pct(be)}</b></div><div><span>You pay per month</span><b>${money(paid, 0)}</b></div><div><span>On Demand value of what you use</span><b>${money(used, 0)}</b></div><div class="${net >= 0 ? "good" : "badk"}"><span>${net >= 0 ? "Saving versus On Demand" : "Loss versus On Demand"}</span><b>${money(Math.abs(net), 0)}</b></div></div>
<p>At ${pct(u)} utilization the commitment ${net >= 0 ? "beats" : "loses to"} On Demand. Unused commitment cost this month: ${money(paid * (1 - u), 0)}, which belongs to the central rate owner.</p>`;
      }
    },
    aicost: {
      html: () => `${field("req", "Requests per month", 200000, 1000)}${field("inTok", "Input tokens per request", 2500, 100)}${field("outTok", "Output tokens per request", 400, 10)}${field("inP", "Input price per million tokens", 3, 0.01, "$")}${field("outP", "Output price per million tokens", 15, 0.01, "$")}${field("cache", "Share of input tokens read from cache", 0, 1, "%")}${field("cacheP", "Cache read price as % of input price", 10, 1, "%")}${field("batch", "Share of requests that can use batch pricing", 0, 1, "%")}${field("batchD", "Batch discount", 50, 1, "%")}${field("route", "Share of requests routed to a cheaper model", 0, 1, "%")}${field("routeR", "Cheaper model price as % of main model", 20, 1, "%")}${field("succ", "Success rate per request", 95, 1, "%")}${field("fall", "Cost of a human fallback per failure", 0.25, 0.05, "$")}${field("other", "Non token monthly cost (vector DB, logging, people share)", 1500, 100, "$")}`,
      calc: (v) => {
        const tokCost = (inShare) => v.req * (v.inTok * inShare * v.inP + v.outTok * v.outP) / 1e6;
        const base = tokCost(1);
        const cacheFactor = 1 - (v.cache / 100) * (1 - v.cacheP / 100);
        const inPart = v.req * v.inTok * v.inP / 1e6, outPart = v.req * v.outTok * v.outP / 1e6;
        let c = inPart * cacheFactor + outPart;
        c = c * (1 - (v.route / 100) * (1 - v.routeR / 100));
        c = c * (1 - (v.batch / 100) * (v.batchD / 100));
        const fails = v.req * (1 - v.succ / 100), fallback = fails * v.fall;
        const total = c + fallback + v.other, wins = v.req * (v.succ / 100);
        return `<div class="kpis"><div><span>Token cost before levers</span><b>${money(base, 0)}</b></div><div><span>Token cost after levers</span><b>${money(c, 0)}</b></div><div><span>Fallback cost</span><b>${money(fallback, 0)}</b></div><div><span>Total monthly cost</span><b>${money(total, 0)}</b></div><div class="good"><span>Cost per successful outcome</span><b>${money(wins ? total / wins : 0, 4)}</b></div><div><span>Token share of total</span><b>${pct(total ? c / total : 0)}</b></div></div>
<p>Levers are combined multiplicatively, so stacking caching, routing and batch never saves more than the token cost. Try raising the success rate by 5 points and compare it with any single price lever.</p>`;
      }
    },
    alloc: {
      html: () => `${field("shared", "Shared monthly cost to split", 9000, 100, "$")}${field("ua", "Team A usage (driver units)", 600, 1)}${field("ub", "Team B usage", 300, 1)}${field("uc", "Team C usage", 100, 1)}${field("fa", "Fixed % for Team A", 40, 1, "%")}${field("fb", "Fixed % for Team B", 40, 1, "%")}`,
      calc: (v) => {
        const tot = v.ua + v.ub + v.uc, fc = Math.max(0, 100 - v.fa - v.fb);
        const rows = [["A", v.ua, v.fa], ["B", v.ub, v.fb], ["C", v.uc, fc]];
        return `<table class="t"><tr><th>Team</th><th>Even split</th><th>Fixed %</th><th>Proportional to usage</th></tr>${rows.map(([n, u, f]) => `<tr><td>Team ${n}</td><td>${money(v.shared / 3, 0)}</td><td>${money(v.shared * f / 100, 0)}</td><td>${money(tot ? v.shared * u / tot : 0, 0)}</td></tr>`).join("")}</table>
<p>Team C's fixed share is what is left after A and B (${fc}%). Proportional split follows behavior, so it is usually the one you can defend.</p>`;
      }
    },
    roi: {
      html: () => `${field("build", "Upfront build cost", 60000, 1000, "$")}${field("run", "Monthly run cost at launch", 8000, 100, "$")}${field("growth", "Run cost growth every 6 months", 0, 1, "%")}${field("benefit", "Monthly benefit", 18000, 100, "$")}${field("months", "Horizon in months", 24, 1)}`,
      calc: (v) => {
        let cost = v.build, ben = 0, cum = -v.build, payback = null;
        for (let m = 1; m <= v.months; m++) {
          const run = v.run * Math.pow(1 + v.growth / 100, Math.floor((m - 1) / 6));
          cost += run; ben += v.benefit; cum += v.benefit - run;
          if (payback === null && cum >= 0) payback = m;
        }
        const roi = cost ? (ben - cost) / cost : 0;
        return `<div class="kpis"><div><span>Total cost</span><b>${money(cost, 0)}</b></div><div><span>Total benefit</span><b>${money(ben, 0)}</b></div><div class="${roi >= 0 ? "good" : "badk"}"><span>ROI over ${v.months} months</span><b>${pct(roi, 1)}</b></div><div><span>Payback</span><b>${payback ? payback + " months" : "not within horizon"}</b></div></div>`;
      }
    }
  };
  function viewLab(id) {
    const meta = U.labs.find((x) => x.id === id), lab = LABS[id]; if (!meta || !lab) return notFound();
    return `<header class="ph"><p class="eyebrow"><a href="#labs">Labs</a> / ${esc(trackById[meta.track].code)}</p><h1>${esc(meta.title)}</h1><p class="lede">${esc(meta.summary)}</p></header>
<div class="lab"><div class="card form" id="labform">${lab.html()}</div><div class="card" id="labout"></div></div>`;
  }
  function bindLab(id) {
    const lab = LABS[id]; if (!lab) return;
    const run = () => { const v = {}; document.querySelectorAll("#labform input").forEach((i) => { v[i.id] = Number(i.value) || 0; }); $("#labout").innerHTML = lab.calc(v); };
    $("#labform").addEventListener("input", run); run();
  }

  // ---------- Cases ----------
  function viewCases() {
    return `<header class="ph"><h1>Case Room</h1><p class="lede">Realistic problems that cut across tracks. Use the five step method from MST 701: frame, measure, diagnose, options, recommend. Write your answer before you reveal the model answer.</p></header>
${U.cases.map((c) => `<div class="card case"><div class="pc-h"><div><p class="eyebrow">${c.tracks.map((t) => esc(trackById[t].code)).join(" · ")}</p><h2>${esc(c.title)}</h2></div>${state.cases[c.id] ? '<span class="pill good">Worked</span>' : ""}</div>
<p>${esc(c.brief)}</p><p><b>${esc(c.question)}</b></p>
<textarea data-case="${c.id}" rows="5" placeholder="Your answer">${esc(state.notes["case-" + c.id] || "")}</textarea>
<button class="btn ghost" data-reveal="${c.id}">Reveal model answer</button><div class="answer" id="ans-${c.id}" hidden>${c.answer}</div></div>`).join("")}`;
  }
  function bindCases() {
    document.querySelectorAll("textarea[data-case]").forEach((ta) => ta.addEventListener("input", () => { state.notes["case-" + ta.dataset.case] = ta.value; save(); }));
    document.querySelectorAll("[data-reveal]").forEach((b) => b.addEventListener("click", () => { const id = b.dataset.reveal; $("#ans-" + id).hidden = false; b.remove(); if (!state.cases[id]) { state.cases[id] = Date.now(); save(); } }));
  }

  // ---------- Review (spaced repetition, Leitner boxes) ----------
  const BOX_DAYS = [0, 1, 3, 7, 14, 30];
  function dueCards() { return U.glossary.filter(([t]) => !state.cards[t] || state.cards[t].due <= today()); }
  function viewReview() {
    const due = dueCards();
    if (!due.length) return `<header class="ph"><h1>Review</h1></header><div class="card"><h2>Nothing due today.</h2><p>Come back tomorrow. Cards you know well come back less often.</p></div>`;
    const [term, def] = due[0];
    return `<header class="ph"><h1>Review</h1><p class="lede">${due.length} card${due.length === 1 ? "" : "s"} due. Say the definition out loud, then flip.</p></header>
<div class="card flash"><p class="eyebrow">Define</p><h2>${esc(term)}</h2><div id="back" hidden><p>${esc(def)}</p><div class="row"><button class="btn ghost" data-k="0">Missed it</button><button class="btn" data-k="1">Got it</button></div></div><button class="btn" id="flip">Show the answer</button></div>`;
  }
  function bindReview() {
    const due = dueCards(); if (!due.length) return;
    const term = due[0][0];
    $("#flip").addEventListener("click", () => { $("#back").hidden = false; $("#flip").remove(); });
    document.querySelectorAll("[data-k]").forEach((b) => b.addEventListener("click", () => {
      const c = state.cards[term] || { box: 0 };
      c.box = b.dataset.k === "1" ? Math.min(5, c.box + 1) : 0;
      const d = new Date(); d.setDate(d.getDate() + Math.max(1, BOX_DAYS[c.box])); c.due = d.toISOString().slice(0, 10);
      state.cards[term] = c; save(); render();
    }));
  }

  function viewGlossary() {
    return `<header class="ph"><h1>Glossary</h1><p class="lede">${U.glossary.length} terms used across the campus.</p></header><div class="card"><input id="gq" class="search" placeholder="Search terms"><dl class="gl">${U.glossary.map(([t, d]) => `<div data-t="${esc((t + " " + d).toLowerCase())}"><dt>${esc(t)}</dt><dd>${esc(d)}</dd></div>`).join("")}</dl></div>`;
  }
  function bindGlossary() { $("#gq").addEventListener("input", (e) => { const q = e.target.value.toLowerCase(); document.querySelectorAll(".gl > div").forEach((d) => { d.hidden = !d.dataset.t.includes(q); }); }); }

  function viewSettings() {
    return `<header class="ph"><h1>Backup</h1></header>
<div class="card"><h3>Where your progress lives</h3><p>Progress, notes, quiz scores and watched videos save to your private campus on the server a moment after you change them. Only a signed in session can read or write them, so they follow you to any device where you sign in. This browser also keeps a copy so nothing is lost on a slow connection, and that copy is wiped when you sign out.</p>
<p><button class="btn" id="export">Copy a backup</button> <label class="btn ghost">Restore a backup file<input type="file" id="import" accept="application/json,.json,.txt" hidden></label> <span id="bmsg" class="muted"></span></p>
<textarea id="bjson" rows="5" readonly hidden></textarea></div>
<div class="card"><h3>Password</h3><p>To change your password, sign out and use "Forgot your password?". A code goes to your email, and the new password signs out every other device.</p></div>
<div class="card"><h3>About this campus</h3><p>Ali Hashmi Personal University, built for Ali only. Content comes from public sources: the FinOps Foundation Framework and FOCUS (CC BY 4.0), AWS, Microsoft, OpenAI and Anthropic public documentation, and the AWS AIB-C01 exam guide. Each lesson lists its sources. It uses no employer or client material.</p></div>`;
  }
  function bindSettings() {
    const msg = $("#bmsg");
    $("#export").addEventListener("click", async () => {
      const text = JSON.stringify(state, null, 2);
      try { await navigator.clipboard.writeText(text); msg.textContent = "Copied. Paste it into a .json file to keep it."; }
      catch (e) { const ta = $("#bjson"); ta.hidden = false; ta.value = text; ta.select(); msg.textContent = "Copy the text below and save it as a .json file."; }
    });
    $("#import").addEventListener("change", async (e) => {
      const f = e.target.files[0]; if (!f) return;
      const data = safeParse(await f.text());
      if (data && data.completed) { state = Object.assign(blank(), data); save(); render(); $("#bmsg").textContent = "Backup restored."; }
      else msg.textContent = "That file is not a campus backup.";
    });
  }

  const notFound = () => `<div class="card"><h2>That page does not exist.</h2><p><a href="#home">Back to campus</a></p></div>`;

  // ---------- Router ----------
  // Plain #name hashes: #lesson-a4, #track-aifinops, #lab-commit.
  function route() {
    const h = (location.hash || "").replace(/^#/, "") || "home";
    const i = h.indexOf("-");
    return i === -1 ? { page: h, arg: "" } : { page: h.slice(0, i), arg: h.slice(i + 1) };
  }
  function render() {
    const { page, arg } = route();
    let html, bind = null;
    switch (page) {
      case "home": html = viewCampus(); break;
      case "path": html = viewPath(); break;
      case "tracks": html = viewTracks(); break;
      case "track": html = viewTrack(arg); break;
      case "lesson": html = viewLesson(arg); bind = () => bindLesson(arg); break;
      case "labs": html = viewLabs(); break;
      case "lab": html = viewLab(arg); bind = () => bindLab(arg); break;
      case "cases": html = viewCases(); bind = bindCases; break;
      case "review": html = viewReview(); bind = bindReview; break;
      case "glossary": html = viewGlossary(); bind = bindGlossary; break;
      case "backup": html = viewSettings(); bind = bindSettings; break;
      default: html = notFound();
    }
    $("#app").innerHTML = shell(html);
    setSync(syncStatus);
    $("#signout").addEventListener("click", async (e) => {
      e.preventDefault();
      clearTimeout(saveTimer);
      try { if (syncStatus !== "synced") await api("/progress", { method: "PUT", body: JSON.stringify({ state }) }); } catch (err) { /* keep going */ }
      try { await api("/logout", { method: "POST" }); } catch (err) { /* ignore */ }
      try { localStorage.removeItem(KEY); } catch (err) { /* ignore */ }
      window.onhashchange = null; location.hash = ""; boot();
    });
    if (bind) bind();
    window.scrollTo(0, 0);
  }
  window.onhashchange = render;
  render();
  if (syncStatus === "synced") setSync("synced");
  }

  boot();
})();
