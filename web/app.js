"use strict";

/* ===================================================================== utils */

const $ = (id) => document.getElementById(id);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const rand = (a, b) => a + Math.random() * (b - a);

const prefs = {
  get(k, d) { try { const v = localStorage.getItem("sd." + k); return v === null ? d : JSON.parse(v); } catch { return d; } },
  set(k, v) { try { localStorage.setItem("sd." + k, JSON.stringify(v)); } catch {} },
};

const ICONS = {
  play: '<svg class="icon" viewBox="0 0 24 24"><path d="M7 4.5v15l12-7.5z"/></svg>',
  pause: '<svg class="icon" viewBox="0 0 24 24"><path d="M8 5v14M16 5v14"/></svg>',
  soundOn: '<svg class="icon" viewBox="0 0 24 24"><path d="M4 9h4l5-4v14l-5-4H4z"/><path d="M16.5 8.5a5 5 0 0 1 0 7M19.5 5.5a9 9 0 0 1 0 13"/></svg>',
  soundOff: '<svg class="icon" viewBox="0 0 24 24"><path d="M4 9h4l5-4v14l-5-4H4z"/><path d="M17 9l5 6M22 9l-5 6"/></svg>',
  check: '<svg viewBox="0 0 24 24"><path d="M5 12.5l4.5 4.5L19 7.5"/></svg>',
  link: '<svg class="icon" viewBox="0 0 24 24"><path d="M10 14a4.5 4.5 0 0 0 6.4 0l3.2-3.2a4.5 4.5 0 0 0-6.4-6.4L12 5.6"/><path d="M14 10a4.5 4.5 0 0 0-6.4 0l-3.2 3.2a4.5 4.5 0 0 0 6.4 6.4l1.2-1.2"/></svg>',
  x: '<svg class="icon" viewBox="0 0 24 24"><path d="M6 6l12 12M18 6L6 18"/></svg>',
};

function toast(msg, ms = 3500) {
  const el = $("toast");
  el.textContent = msg;
  el.hidden = false;
  clearTimeout(toast.t);
  toast.t = setTimeout(() => (el.hidden = true), ms);
}

/* ================================================================ time of day */

function timeOfDay(h = new Date().getHours()) {
  if (h >= 5 && h < 12) return { greeting: "Good morning", scene: "sunset" };
  if (h >= 12 && h < 17) return { greeting: "Good afternoon", scene: "day" };
  if (h >= 17 && h < 20) return { greeting: "Good evening", scene: "sunset" };
  return { greeting: "Good night", scene: "night" };
}

/* ==================================================================== audio */

const Sound = {
  unlocked: false,
  muted: prefs.get("muted", false),
  rainLevel: 0,
  music: new Audio(),
  ambient: ["rainforest.mp3", "wind.mp3"].map((f) => Object.assign(new Audio("/media/sounds/" + f), { loop: true })),
  rain: Object.assign(new Audio("/media/sounds/rain.wav"), { loop: true }),
  playlist: Array.from({ length: 7 }, (_, i) => `/media/sounds/track${i + 1}.mp3`).sort(() => Math.random() - 0.5),
  track: 0,
  ctx: null,

  init() {
    this.music.addEventListener("ended", () => this.nextTrack());
    const unlock = () => {
      if (this.unlocked) return;
      this.unlocked = true;
      this.ctx = new (window.AudioContext || window.webkitAudioContext)();
      this.apply();
      if (!this.muted) this.startAll();
      renderSoundBtn();
    };
    window.addEventListener("pointerdown", unlock, { once: false, capture: true });
    window.addEventListener("keydown", unlock, { once: false, capture: true });
  },
  startAll() {
    this.ambient.forEach((a) => a.play().catch(() => {}));
    if (this.rainLevel > 0) this.rain.play().catch(() => {});
    if (!this.music.src) this.nextTrack(); else this.music.play().catch(() => {});
  },
  stopAll() {
    [...this.ambient, this.rain, this.music].forEach((a) => a.pause());
  },
  nextTrack() {
    this.music.src = this.playlist[this.track];
    this.track = (this.track + 1) % this.playlist.length;
    if (this.unlocked && !this.muted) this.music.play().catch(() => {});
  },
  apply() {
    const m = this.muted ? 0 : 1;
    this.ambient.forEach((a) => (a.volume = 0.25 * m));
    this.music.volume = 0.12 * m;
    this.rain.volume = Math.min(1, this.rainLevel * m);
  },
  toggle() {
    this.muted = !this.muted;
    prefs.set("muted", this.muted);
    this.apply();
    if (this.unlocked) this.muted ? this.stopAll() : this.startAll();
    renderSoundBtn();
  },
  async fadeRain(to, ms) {
    const from = this.rainLevel, steps = 30;
    if (to > 0 && this.unlocked && !this.muted) this.rain.play().catch(() => {});
    for (let i = 1; i <= steps; i++) {
      this.rainLevel = from + (to - from) * (i / steps);
      this.apply();
      await sleep(ms / steps);
    }
    if (to === 0) this.rain.pause();
  },
  chime() {
    if (!this.ctx || this.muted) return;
    const t0 = this.ctx.currentTime;
    [659.25, 880, 1318.5].forEach((f, i) => {
      const o = this.ctx.createOscillator(), g = this.ctx.createGain();
      o.type = "sine"; o.frequency.value = f;
      const t = t0 + i * 0.22;
      g.gain.setValueAtTime(0, t);
      g.gain.linearRampToValueAtTime(0.09, t + 0.02);
      g.gain.exponentialRampToValueAtTime(0.0001, t + 1.6);
      o.connect(g).connect(this.ctx.destination);
      o.start(t); o.stop(t + 1.7);
    });
  },
};

function renderSoundBtn() {
  const b = $("soundBtn");
  const off = Sound.muted || !Sound.unlocked;
  b.innerHTML = off ? ICONS.soundOff : ICONS.soundOn;
  b.title = !Sound.unlocked && !Sound.muted ? "Sound starts after your first click" : "Sound (M)";
}

/* =================================================================== scene */

const Scene = {
  els: [$("vA"), $("vB")],
  active: 0,
  current: null,

  // Crossfade to a clip. Resolves once it is visible.
  async show(name, loop) {
    if (this.current === name && this.els[this.active].loop === loop) return this.els[this.active];
    const next = this.els[1 - this.active], prev = this.els[this.active];
    next.loop = loop;
    next.src = `/media/wallpapers/${name}.mp4`;
    next.currentTime = 0;
    await new Promise((res) => {
      const done = () => { next.removeEventListener("playing", done); res(); };
      next.addEventListener("playing", done);
      next.play().catch(done);
      setTimeout(done, 4000);
    });
    next.classList.add("on");
    prev.classList.remove("on");
    this.active = 1 - this.active;
    this.current = name;
    setTimeout(() => prev.pause(), 1000);
    return next;
  },

  ended(video, maxMs) {
    return new Promise((res) => {
      const done = () => { video.removeEventListener("ended", done); res(); };
      video.addEventListener("ended", done);
      setTimeout(done, maxMs);
    });
  },

  // Wait ms, re-checking the time of day so the scene follows the clock.
  async hold(ms, variant) {
    const end = Date.now() + ms;
    while (Date.now() < end) {
      await sleep(Math.min(30000, end - Date.now()));
      const s = timeOfDay().scene;
      await this.show(variant === "rain" ? `${s}_rain` : s, true);
    }
  },

  async run() {
    for (;;) {
      await this.show(timeOfDay().scene, true);
      await this.hold(rand(90, 360) * 1000, "clear");

      let s = timeOfDay().scene;
      const into = await this.show(`${s}_to_rain`, false);
      Sound.fadeRain(0.5, 5000);
      await this.ended(into, 20000);
      await this.show(`${s}_rain`, true);
      await this.hold(rand(60, 300) * 1000, "rain");

      s = timeOfDay().scene;
      const out = await this.show(`rain_to_${s}`, false);
      Sound.fadeRain(0, 5000);
      await this.ended(out, 20000);
    }
  },
};

/* =================================================================== state */

let S = null;          // last state from server
let clockOffset = 0;   // server epoch - local epoch (seconds)
let lastTasksKey = "";
const nowSec = () => Date.now() / 1000 + clockOffset;

async function api(path, method = "GET", body) {
  const res = await fetch(path, {
    method,
    headers: body !== undefined ? { "Content-Type": "application/json" } : {},
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
  if (!res.ok) throw new Error(`${method} ${path}: ${res.status}`);
  return res.json();
}

function accept(state) {
  S = state;
  clockOffset = state.now - Date.now() / 1000;
  render();
}

let offlineShown = false;
async function poll() {
  try {
    accept(await api("/api/state"));
    offlineShown = false;
  } catch {
    if (!offlineShown) { toast("Can't reach the dashboard server. Is server.py running?", 6000); offlineShown = true; }
  }
}

async function act(path, body, method = "POST") {
  try { accept(await api(path, method, body ?? {})); }
  catch (e) { toast("Something went wrong — " + e.message); }
}

/* =================================================================== tasks */

function renderTasks() {
  const tasks = S.tasks;
  const key = JSON.stringify(tasks) + S.sync;
  if (key === lastTasksKey) return;
  lastTasksKey = key;

  const open = tasks.filter((t) => !t.done), done = tasks.filter((t) => t.done);
  $("taskCount").textContent = tasks.length ? `${done.length} of ${tasks.length}` : "";
  $("clearDone").hidden = done.length === 0;
  $("emptyState").hidden = tasks.length > 0;

  const hasLinked = tasks.some((t) => t.google);
  const sync = $("syncStatus");
  const label = { ok: "Google Tasks", syncing: "Syncing", offline: "Offline", signin: "Google: sign in again" }[S.sync];
  sync.hidden = !(label && (hasLinked || S.sync === "signin"));
  sync.className = "sync " + S.sync;
  sync.lastElementChild.textContent = label || "";

  const list = $("taskList");
  list.replaceChildren(...[...open, ...done].map(taskRow));
}

function taskRow(t) {
  const li = document.createElement("li");
  li.className = "task" + (t.done ? " done" : "");
  li.tabIndex = 0;
  li.setAttribute("role", "checkbox");
  li.setAttribute("aria-checked", String(t.done));

  const check = document.createElement("span");
  check.className = "check";
  check.innerHTML = ICONS.check;

  const body = document.createElement("div");
  body.className = "task-body";
  const title = document.createElement("div");
  title.className = "task-title";
  title.textContent = t.title;
  body.append(title);

  if (t.google && t.sync === "error") {
    const sub = document.createElement("div");
    sub.className = "task-sub err";
    sub.textContent = t.sync_error || "Couldn't sync with Google";
    body.append(sub);
  }

  const side = document.createElement("div");
  side.className = "task-side";
  if (t.google) {
    const m = document.createElement("span");
    m.className = "link-mark " + (t.sync || "ok");
    m.innerHTML = ICONS.link;
    m.title = t.sync === "pending" ? "Syncing with Google Tasks…"
      : t.sync === "error" ? (t.sync_error || "Sync error")
      : `Linked to Google Tasks${t.google.list_title ? " · " + t.google.list_title : ""}`;
    side.append(m);
  }
  const rm = document.createElement("button");
  rm.className = "icon-btn remove";
  rm.title = t.google ? "Remove from dashboard (stays in Google Tasks)" : "Remove";
  rm.innerHTML = ICONS.x;
  rm.addEventListener("click", (e) => { e.stopPropagation(); act(`/api/tasks/${t.id}`, {}, "DELETE"); });
  side.append(rm);

  li.append(check, body, side);
  const toggle = () => {
    t.done = !t.done;           // optimistic
    li.classList.toggle("done", t.done);
    act(`/api/tasks/${t.id}/done`, { done: t.done });
  };
  li.addEventListener("click", toggle);
  li.addEventListener("keydown", (e) => { if (e.key === " " || e.key === "Enter") { e.preventDefault(); e.stopPropagation(); toggle(); } });
  return li;
}

$("addForm").addEventListener("submit", (e) => {
  e.preventDefault();
  const input = $("addInput"), title = input.value.trim();
  if (!title) return;
  input.value = "";
  act("/api/tasks", { title });
});
$("addInput").addEventListener("keydown", (e) => { if (e.key === "Escape") e.target.blur(); });
$("clearDone").addEventListener("click", () => act("/api/tasks/clear-done"));

/* =================================================================== focus */

const focusEl = $("focus");
focusEl.addEventListener("keydown", (e) => {
  if (e.key === "Enter" || e.key === "Escape") {
    if (e.key === "Escape") focusEl.value = S?.focus ?? "";
    focusEl.blur();
  }
});
focusEl.addEventListener("blur", () => {
  if (S && focusEl.value.trim() !== S.focus) act("/api/focus", { text: focusEl.value });
});

/* ========================================================= timer/stopwatch */

let finishedAt = 0;
let handledEnd = null;

function fmtMMSS(sec) {
  sec = Math.max(0, Math.ceil(sec));
  const h = Math.floor(sec / 3600), m = Math.floor((sec % 3600) / 60), s = sec % 60;
  const mm = String(m).padStart(2, "0"), ss = String(s).padStart(2, "0");
  return h ? `${h}:${mm}:${ss}` : `${mm}:${ss}`;
}

function renderTimer() {
  const t = S.timer, sec = $("timerSec");
  const running = !!t.ends_at, paused = !running && t.remaining != null;
  const total = (t.minutes || 25) * 60;
  let left = running ? t.ends_at - nowSec() : paused ? t.remaining : total;

  if (running && left <= 0 && handledEnd !== t.ends_at) {
    handledEnd = t.ends_at;
    finishedAt = Date.now();
    Sound.chime();
    act("/api/timer", { action: "reset" });
    left = 0;
  }
  const finished = !running && !paused && Date.now() - finishedAt < 120000;

  sec.classList.toggle("active", running || paused);
  sec.classList.toggle("paused", paused);
  sec.classList.toggle("finished", finished);
  $("timerLabel").textContent = finished ? "Done — take a break" : (t.label || "Focus timer");
  $("timerValue").textContent = finished && !running ? "00:00" : fmtMMSS(left);
  $("timerBar").style.width = running || paused ? `${(1 - Math.max(0, left) / total) * 100}%` : "0%";
  $("timerToggle").innerHTML = running ? ICONS.pause : ICONS.play;
  $("timerReset").disabled = !(running || paused) && !finished;
  document.title = running ? `${fmtMMSS(left)} · Study` : "Study Dashboard";
}

function renderStopwatch() {
  const sw = S.stopwatch;
  const running = !!sw.started_at;
  const total = (sw.elapsed || 0) + (running ? nowSec() - sw.started_at : 0);
  const h = Math.floor(total / 3600), m = Math.floor((total % 3600) / 60);
  $("swValue").innerHTML = `${h}<small>h</small> ${String(m).padStart(2, "0")}<small>m</small>`;
  document.querySelector(".stopwatch").classList.toggle("running", running);
  $("swToggle").innerHTML = running ? ICONS.pause : ICONS.play;
  $("swReset").disabled = !running && !total;
}

$("timerToggle").addEventListener("click", () => { finishedAt = 0; act("/api/timer", { action: "toggle" }); });
$("timerReset").addEventListener("click", () => { finishedAt = 0; act("/api/timer", { action: "reset" }); });
$("timerPlus").addEventListener("click", () => act("/api/timer", { action: "set_minutes", minutes: (S.timer.minutes || 25) + 5 }));
$("timerMinus").addEventListener("click", () => act("/api/timer", { action: "set_minutes", minutes: Math.max(5, (S.timer.minutes || 25) - 5) }));
$("swToggle").addEventListener("click", () => act("/api/stopwatch", { action: "toggle" }));
$("swReset").addEventListener("click", () => act("/api/stopwatch", { action: "reset" }));

/* =================================================================== clock */

function renderClock() {
  const d = new Date();
  const h12 = d.getHours() % 12 || 12;
  const ampm = d.getHours() < 12 ? "AM" : "PM";
  $("clock").innerHTML = `${h12}:${String(d.getMinutes()).padStart(2, "0")}<span class="ampm">${ampm}</span>`;
  $("greeting").textContent = timeOfDay(d.getHours()).greeting;
  $("date").textContent = d.toLocaleDateString(undefined, { weekday: "long", month: "long", day: "numeric" });
}

function render() {
  if (!S) return;
  renderTasks();
  renderTimer();
  renderStopwatch();
  if (document.activeElement !== focusEl && focusEl.value !== S.focus) focusEl.value = S.focus;
}

/* ================================================================ controls */

const DIM = [0, 0.3, 0.55];
let dim = prefs.get("dim", 0);
function applyDim() {
  $("dim").style.opacity = DIM[dim];
  $("dimBtn").classList.toggle("on", dim > 0);
}
function cycleDim() { dim = (dim + 1) % DIM.length; prefs.set("dim", dim); applyDim(); }

function setPanel(hidden) {
  document.body.classList.toggle("panel-hidden", hidden);
  $("panelBtn").classList.toggle("on", !hidden);
  $("panelBtn").title = hidden ? "Show tasks (H)" : "Hide tasks (H)";
  prefs.set("panelHidden", hidden);
}
function toggleFullscreen() {
  document.fullscreenElement ? document.exitFullscreen() : document.documentElement.requestFullscreen().catch(() => {});
}
function toggleHelp(force) {
  const el = $("shortcuts");
  el.hidden = force !== undefined ? !force : !el.hidden;
}

$("soundBtn").addEventListener("click", () => Sound.toggle());
$("dimBtn").addEventListener("click", cycleDim);
$("panelBtn").addEventListener("click", () => setPanel(!document.body.classList.contains("panel-hidden")));
$("fsBtn").addEventListener("click", toggleFullscreen);
$("helpBtn").addEventListener("click", (e) => { e.stopPropagation(); toggleHelp(); });
document.addEventListener("click", (e) => { if (!$("shortcuts").contains(e.target)) toggleHelp(false); });

document.addEventListener("keydown", (e) => {
  const tag = (e.target.tagName || "").toLowerCase();
  if (tag === "input" || tag === "textarea" || e.ctrlKey || e.metaKey || e.altKey) return;
  const k = e.key.toLowerCase();
  const map = {
    n: () => { setPanel(false); $("addInput").focus(); },
    " ": () => $("timerToggle").click(),
    r: () => $("timerReset").click(),
    s: () => $("swToggle").click(),
    h: () => $("panelBtn").click(),
    d: cycleDim,
    m: () => Sound.toggle(),
    f: toggleFullscreen,
    "?": () => toggleHelp(),
    escape: () => toggleHelp(false),
  };
  if (map[k]) { e.preventDefault(); map[k](); }
});

// Fade the dock and hide the cursor when the mouse is still.
let idleTimer;
function wake() {
  document.body.classList.remove("idle");
  clearTimeout(idleTimer);
  idleTimer = setTimeout(() => document.body.classList.add("idle"), 6000);
}
["pointermove", "pointerdown", "keydown"].forEach((ev) => window.addEventListener(ev, wake, { passive: true }));

/* ==================================================================== boot */

setPanel(prefs.get("panelHidden", false));
applyDim();
renderSoundBtn();
renderClock();
Sound.init();
wake();
poll();
setInterval(poll, 1500);
setInterval(() => { renderClock(); if (S) { renderTimer(); renderStopwatch(); } }, 500);
Scene.run();
