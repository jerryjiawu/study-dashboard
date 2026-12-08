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
  target: '<svg class="icon" viewBox="0 0 24 24"><circle cx="12" cy="12" r="8"/><circle cx="12" cy="12" r="3"/></svg>',
};

function toast(msg, ms = 3500) {
  const el = $("toast");
  el.textContent = msg;
  el.hidden = false;
  clearTimeout(toast.t);
  toast.t = setTimeout(() => (el.hidden = true), ms);
}

/* ================================================================ time of day */

// Real weather for University Hill (from /api/weather), or null when offline.
let WX = null;
const wxFresh = () => WX && Date.now() / 1000 - WX.fetched < 3600;

// Scene follows the real sun: "sunset" clip from 30 min before to 60 min after
// sunrise and from 60 min before to 30 min after sunset; night outside that.
function sceneNow(h) {
  if (wxFresh()) {
    const now = Date.now() / 1000, r = WX.sunrise, s = WX.sunset;
    if (now < r - 1800 || now > s + 1800) return "night";
    if (now < r + 3600 || now > s - 3600) return "sunset";
    return "day";
  }
  // offline fallback: fixed hours
  if (h >= 5 && h < 12) return "sunset";
  if (h >= 12 && h < 17) return "day";
  if (h >= 17 && h < 20) return "sunset";
  return "night";
}

function timeOfDay(h = new Date().getHours()) {
  const greeting = h >= 5 && h < 12 ? "Good morning" : h >= 12 && h < 17 ? "Good afternoon" : h >= 17 && h < 21 ? "Good evening" : "Good night";
  return { greeting, scene: sceneNow(h) };
}

// Rain follows the real weather; with no data, fall back to random showers.
const fallbackRain = { on: false, until: Date.now() + rand(90, 360) * 1000 };
let forceRain = prefs.get("forceRain", false);
function wantRain() {
  if (forceRain) return true;
  if (wxFresh()) return WX.raining;
  if (Date.now() > fallbackRain.until) {
    fallbackRain.on = !fallbackRain.on;
    fallbackRain.until = Date.now() + (fallbackRain.on ? rand(60, 300) : rand(90, 360)) * 1000;
  }
  return fallbackRain.on;
}

async function pollWeather() {
  try {
    const w = await api("/api/weather");
    if (w.status === "ok") WX = w;
  } catch {}
  renderWeather();
}

function renderWeather() {
  const el = $("wx");
  if (!wxFresh()) { el.textContent = ""; return; }
  const t = WX.temp != null ? `${Math.round(WX.unit === "f" ? WX.temp * 1.8 + 32 : WX.temp)}°` : "";
  el.textContent = [t, WX.label, WX.place].filter(Boolean).join(" · ");
  el.title = `Sunrise ${fmtTime(new Date(WX.sunrise * 1000))} · Sunset ${fmtTime(new Date(WX.sunset * 1000))}` +
    (WX.stale ? " · (offline, showing last known weather)" : "");
}

/* ==================================================================== quote */

// One quote a day. The server caches it by date; poll hourly so it rolls over after midnight.
let quoteDate = null;
async function pollQuote() {
  try {
    const q = await api("/api/quote");
    if (!q.text || (q.date === quoteDate && q.source !== "builtin")) return;
    quoteDate = q.source === "builtin" ? null : q.date;  // keep retrying until the real one arrives
    $("quoteText").textContent = q.text;
    $("quoteAuthor").textContent = q.author && q.author !== "Unknown" ? q.author : "";
    $("quote").hidden = false;
  } catch {}
}

/* ================================================================= presence */

// Ping every 10 s; shows how many people have the dashboard open.
async function pollOnline() {
  let n = null;
  try { n = (await api("/api/presence")).online; } catch {}
  const el = $("online");
  el.hidden = !n;
  if (n) el.textContent = n === 1 ? "1 person studying now" : `${n} people studying now`;
}

/* ==================================================================== audio */

// The files in sounds/smooth are evened-out copies (tools/make_sounds.py).

// A gapless ambient loop: fades in and out, glides between volumes.
class Loop {
  constructor(name) { this.url = `/media/sounds/smooth/${name}.ogg`; this.paused = true; this._v = 0; }
  get volume() { return this._v; }
  set volume(v) {
    this._v = v;
    if (this.gain && !this.paused) this.glide(v, 0.15);
  }
  glide(v, tau) {
    const t = Sound.ctx.currentTime, g = this.gain.gain;
    g.cancelScheduledValues(t);
    g.setTargetAtTime(v, t, tau);
  }
  async play() {
    if (!this.paused || !Sound.ctx) return;
    this.paused = false;
    const run = (this.run = {});
    try {
      this.loading ??= fetch(this.url).then((r) => { if (!r.ok) throw new Error(r.status); return r.arrayBuffer(); }).then((b) => Sound.ctx.decodeAudioData(b));
      const buffer = await this.loading;
      if (this.run !== run) return;  // paused while loading
      this.gain = new GainNode(Sound.ctx, { gain: 0 });
      this.src = new AudioBufferSourceNode(Sound.ctx, { buffer, loop: true });
      this.src.connect(this.gain).connect(Sound.ctx.destination);
      this.src.start(0, Math.random() * buffer.duration);
      this.glide(this._v, 0.8);
    } catch (e) {
      this.loading = null;
      if (this.run === run) this.paused = true;
      throw e;
    }
  }
  pause() {
    if (this.paused) return;
    this.paused = true;
    this.run = null;
    if (!this.src) return;
    this.glide(0, 0.15);
    this.src.stop(Sound.ctx.currentTime + 1);
    this.src = this.gain = null;
  }
}

// The built-in songs, each crossfading into the next.
class Music {
  constructor(urls, fade = 7) {
    this.urls = urls; this.fade = fade; this.next = 0;
    this.els = [new Audio(), new Audio()];
    this.cur = 0;
    this.volume = 0;
    this.level = 0;  // fades in on play and out on pause
    this.paused = true;
    this.els.forEach((el, i) => {
      el.addEventListener("ended", () => { if (i === this.cur) this.advance(); });
      el.addEventListener("error", () => { if (i === this.cur && el.src) setTimeout(() => this.advance(), 5000); });
    });
  }
  async play() {
    if (!this.paused) return;
    this.paused = false;
    this.timer ??= setInterval(() => this.tick(), 50);
    if (!this.els[this.cur].src) this.advance();
    else this.els.forEach((el) => { if (el.src && !el.ended) el.play().catch(() => {}); });
  }
  pause() { this.paused = true; }  // tick() fades out, then stops
  advance() {
    this.cur = 1 - this.cur;
    const el = this.els[this.cur];
    el.src = this.urls[this.next];
    this.next = (this.next + 1) % this.urls.length;
    el.volume = 0;
    if (!this.paused) el.play().catch(() => {});
  }
  tick() {
    this.level = Math.max(0, Math.min(1, this.level + (this.paused ? -0.08 : 0.04)));
    if (this.paused && this.level === 0) {
      this.els.forEach((el) => el.pause());
      clearInterval(this.timer);
      this.timer = null;
      return;
    }
    const now = this.els[this.cur];
    if (!this.paused && now.duration - now.currentTime < this.fade) this.advance();
    for (const el of this.els) {
      const left = el.duration ? el.duration - el.currentTime : this.fade;
      const edge = Math.max(0, Math.min(1, el.currentTime / this.fade, left / this.fade));
      el.volume = Math.max(0, Math.min(1, this.volume * this.level * Math.sin(edge * Math.PI / 2)));
    }
  }
}

// Saved volume (0 to 1) of each sound.
const VOL_DEFAULTS = { rainforest: 0.25, wind: 0.25, rain: 0.5, music: 0.12, lofi: 0.4 };

const Sound = {
  vol: { ...VOL_DEFAULTS, ...prefs.get("volumes", {}) },
  unlocked: false,
  muted: prefs.get("muted", false),
  rainLevel: 0,  // 0 = dry, 1 = raining; scaled by vol.rain
  music: new Music(Array.from({ length: 7 }, (_, i) => `/media/sounds/smooth/track${i + 1}.ogg`).sort(() => Math.random() - 0.5)),
  lofi: new Audio(),
  rainforest: new Loop("rainforest"),
  wind: new Loop("wind"),
  rain: new Loop("rain"),
  ctx: null,

  init() {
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
    [this.rainforest, this.wind].forEach((a) => a.play().catch(() => {}));
    if (this.rainLevel > 0) this.rain.play().catch(() => {});
    this.startMusic();
  },
  // Lofi radio takes the place of the built-in music while it's on.
  startMusic() {
    if (!this.unlocked || this.muted) return;
    if (Lofi.on) { this.music.pause(); Lofi.connect(); }
    else this.music.play().catch(() => {});
  },
  stopAll() {
    [this.rainforest, this.wind, this.rain, this.music].forEach((a) => a.pause());
    Lofi.disconnect();
  },
  apply() {
    // muting stops the sounds (stopAll), so volumes don't depend on it
    for (const k of ["rainforest", "wind", "music", "lofi"]) this[k].volume = this.vol[k];
    this.rain.volume = this.vol.rain * this.rainLevel;
  },
  setVolume(k, v) {
    this.vol[k] = v;
    prefs.set("volumes", this.vol);
    if (this.muted) this.toggle();  // moving a slider means you want to hear it
    this.apply();
  },
  resetVolumes() {
    Object.assign(this.vol, VOL_DEFAULTS);
    prefs.set("volumes", this.vol);
    this.apply();
    renderMixer();
  },
  toggle() {
    this.muted = !this.muted;
    prefs.set("muted", this.muted);
    this.apply();
    if (this.unlocked) this.muted ? this.stopAll() : this.startAll();
    renderSoundBtn();
  },
  async fadeRain(to, ms) {
    const from = this.rainLevel, steps = 30, run = (this.fade = {});
    if (to > 0 && this.unlocked && !this.muted) this.rain.play().catch(() => {});
    for (let i = 1; i <= steps; i++) {
      if (this.fade !== run) return;  // a newer fade took over
      this.rainLevel = from + (to - from) * (i / steps);
      this.apply();
      await sleep(ms / steps);
    }
    if (to === 0 && this.fade === run) this.rain.pause();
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

/* ===================================================================== lofi */

// Lofi Girl's live radio, streamed through the local server (lofi.py).
const Lofi = {
  on: prefs.get("lofiOn", false),
  station: prefs.get("lofiStation", ""),
  live: false,       // connected (or connecting) right now
  status: "",
  retryMs: 3000,
  timer: null,

  init() {
    const a = Sound.lofi;
    a.addEventListener("playing", () => { this.retryMs = 3000; this.say("Live"); });
    a.addEventListener("waiting", () => this.say("Buffering…"));
    // streams drop now and then (addresses expire): reconnect
    for (const ev of ["ended", "error"]) a.addEventListener(ev, () => {
      if (!this.live) return;
      this.say("Reconnecting…");
      clearTimeout(this.timer);
      this.timer = setTimeout(() => { if (this.live) this.load(); }, this.retryMs);
      this.retryMs = Math.min(this.retryMs * 2, 60000);
    });
    $("lofiToggle").addEventListener("click", () => this.toggle());
    $("lofiStation").addEventListener("change", (e) => this.tune(e.target.value));
    this.render();
  },
  say(s) { if (this.live) { this.status = s; this.render(); } },
  load() {
    Sound.lofi.src = `/api/lofi/stream?station=${encodeURIComponent(this.station)}&t=${Date.now()}`;
    Sound.lofi.play().catch(() => {});
  },
  connect() {
    if (this.live) return;
    this.live = true;
    this.say("Connecting…");
    this.load();
  },
  disconnect() {
    clearTimeout(this.timer);
    this.live = false;
    this.retryMs = 3000;
    Sound.lofi.pause();
    Sound.lofi.removeAttribute("src");  // really close the stream, or it would keep downloading
    Sound.lofi.load();
    this.render();
  },
  toggle() {
    // paused only because sound is muted: play means unmute
    this.on = this.on && Sound.muted ? true : !this.on;
    prefs.set("lofiOn", this.on);
    if (!this.on) this.disconnect();
    if (this.on && Sound.muted) Sound.toggle(); else Sound.startMusic();
    this.render();
  },
  tune(id) {
    this.station = id;
    prefs.set("lofiStation", id);
    if (this.live) { this.disconnect(); this.connect(); }
  },
  async loadStations() {
    const sel = $("lofiStation");
    try {
      const { stations } = await api("/api/lofi/stations");
      if (!stations.length) throw new Error("none");
      sel.replaceChildren(...stations.map((s) => new Option(s.title, s.id)));
      if (!stations.some((s) => s.id === this.station)) this.station = stations[0].id;
      sel.value = this.station;
      sel.disabled = false;
    } catch { sel.replaceChildren(new Option("Can't load stations")); sel.disabled = true; }
  },
  render() {
    const b = $("lofiToggle");
    const html = this.live ? ICONS.pause : ICONS.play;
    if (b.dataset.live !== String(this.live)) { b.dataset.live = this.live; b.innerHTML = html; }
    $("lofiSec").classList.toggle("running", this.live && this.status === "Live");
    $("lofiValue").textContent = this.live ? this.status : this.on && Sound.muted ? "Muted" : "Off";
  },
};

function renderSoundBtn() {
  const b = $("soundBtn");
  const off = Sound.muted || !Sound.unlocked;
  b.innerHTML = off ? ICONS.soundOff : ICONS.soundOn;
  b.title = !Sound.unlocked && !Sound.muted ? "Sound starts after your first click" : "Sound volumes (V)";
  $("muteBtn").textContent = Sound.muted ? "Unmute" : "Mute";
  $("mixer").classList.toggle("muted", Sound.muted);
}

const sliders = [...document.querySelectorAll("#mixer input[type=range]")];
function renderMixer() {
  for (const el of sliders) {
    el.value = Math.round(Sound.vol[el.dataset.sound] * 100);
    showVolume(el);
  }
}
function showVolume(el) {
  el.style.setProperty("--fill", el.value + "%");
  el.nextElementSibling.textContent = el.value + "%";
}
function renderRainBtn() {
  const b = $("rainBtn");
  b.classList.toggle("on", forceRain);
  b.setAttribute("aria-pressed", forceRain);
  b.lastElementChild.textContent = forceRain ? "On" : "Off";
}
function toggleForceRain() {
  forceRain = !forceRain;
  prefs.set("forceRain", forceRain);
  if (forceRain && Sound.muted) Sound.toggle();
  renderRainBtn();
  Scene.wake();
}
function toggleMixer(force) {
  const el = $("mixer");
  el.hidden = force !== undefined ? !force : !el.hidden;
  if (!el.hidden) { toggleHelp(false); Lofi.loadStations(); }
}

/* =================================================================== scene */

const CLIPS = 3;  // raise when a clip changes: browsers cache them for a day
const Scene = {
  els: [$("vA"), $("vB")],
  active: 0,
  current: null,

  // Crossfade to a clip. Resolves once it is visible.
  async show(name, loop) {
    if (this.current === name && this.els[this.active].loop === loop) return this.els[this.active];
    const next = this.els[1 - this.active], prev = this.els[this.active];
    next.loop = loop;
    next.src = `/media/wallpapers/${name}.mp4?v=${CLIPS}`;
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

  raining: false,
  wake() {},  // replaced while idling, to react right away
  idle(ms) {
    return new Promise((res) => { this.wake = res; setTimeout(res, ms); });
  },

  // Every 15 s: follow the sun (day/sunset/night) and the weather (rain or not),
  // playing the transition clip whenever rain starts or stops.
  async run() {
    await pollWeather();
    if (wantRain()) {  // already raining when the page opens: skip the transition
      this.raining = true;
      Sound.fadeRain(1, 1500);
    }
    for (;;) {
      const s = timeOfDay().scene;
      const want = wantRain();
      if (want && !this.raining) {
        const v = await this.show(`${s}_to_rain`, false);
        Sound.fadeRain(1, 5000);
        await this.ended(v, 20000);
        this.raining = true;
      } else if (!want && this.raining) {
        const v = await this.show(`rain_to_${s}`, false);
        Sound.fadeRain(0, 5000);
        await this.ended(v, 20000);
        this.raining = false;
      }
      await this.show(this.raining ? `${s}_rain` : s, true);
      if (wantRain() === this.raining) await this.idle(15000);  // else it was toggled mid-transition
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
  const key = JSON.stringify(tasks) + S.sync + S.current_task_id + Math.floor(Date.now() / 60000);
  if (key === lastTasksKey) return;
  lastTasksKey = key;

  const open = tasks.filter((t) => !t.done), done = tasks.filter((t) => t.done);
  $("taskCount").textContent = tasks.length ? `${done.length} of ${tasks.length}` : "";
  $("clearDone").hidden = done.length === 0;
  $("emptyState").hidden = tasks.length > 0;

  const hasLinked = tasks.some((t) => t.google);
  const sync = $("syncStatus");
  const label = { ok: "Google Tasks", syncing: "Syncing", offline: "Offline", signin: "Sign in again" }[S.sync];
  sync.hidden = !(label && (hasLinked || S.sync === "signin"));
  sync.className = "sync " + S.sync;
  sync.lastElementChild.textContent = label || "";

  const list = $("taskList");
  list.replaceChildren(...[...open, ...done].map(taskRow));
}

// "6 – 7 PM" for study blocks, "Due tomorrow" for Google tasks.
function taskMeta(t) {
  if (t.source?.start) {
    const s = new Date(t.source.start), e = new Date(t.source.end), now = new Date();
    const range = `${fmtTime(s)} – ${fmtTime(e)}`;
    if (s <= now && now < e) return { text: "Now · " + range, cls: "now" };
    return { text: range, cls: e <= now ? "late" : "" };
  }
  if (t.due) {
    const today = new Date().toLocaleDateString("en-CA");
    const tmr = new Date(Date.now() + 864e5).toLocaleDateString("en-CA");
    if (t.due < today) return { text: "Overdue", cls: "late" };
    if (t.due === today) return { text: "Due today", cls: "" };
    if (t.due === tmr) return { text: "Due tomorrow", cls: "" };
    return { text: "Due " + new Date(t.due + "T12:00").toLocaleDateString(undefined, { month: "short", day: "numeric" }), cls: "" };
  }
  return null;
}

function taskRow(t) {
  const li = document.createElement("li");
  li.className = "task" + (t.done ? " done" : "") + (t.id === S.current_task_id ? " current" : "");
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

  const meta = taskMeta(t);
  if (meta && !t.done) {
    const sub = document.createElement("div");
    sub.className = "task-sub" + (meta.cls ? " " + meta.cls : "");
    sub.textContent = meta.text;
    body.append(sub);
  }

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
  const actions = document.createElement("div");
  actions.className = "task-actions";
  if (!t.done) {
    const pin = document.createElement("button");
    pin.className = "icon-btn pin";
    pin.title = "Make this the current task";
    pin.innerHTML = ICONS.target;
    pin.addEventListener("click", (e) => { e.stopPropagation(); act("/api/current", { task_id: t.id }); });
    actions.append(pin);
  }
  const rm = document.createElement("button");
  rm.className = "icon-btn remove";
  rm.title = t.google ? "Remove from dashboard (stays in Google Tasks)" : "Remove";
  rm.innerHTML = ICONS.x;
  rm.addEventListener("click", (e) => { e.stopPropagation(); act(`/api/tasks/${t.id}`, {}, "DELETE"); });
  actions.append(rm);

  li.append(check, body, side, actions);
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

/* ============================================================ current task */

let completing = null;

function renderCurrent() {
  const el = $("current");
  if (completing) return;  // let the check animation finish
  const t = S.tasks.find((x) => x.id === S.current_task_id);
  el.hidden = !t;
  if (!t) return;
  el.dataset.id = t.id;
  $("currentTitle").textContent = t.title;
  $("currentTitle").title = t.title;
  $("currentLink").hidden = !t.google;
  $("currentLink").className = "link-mark " + (t.sync || "ok");
}

$("currentCheck").addEventListener("click", () => {
  const id = $("current").dataset.id;
  if (!id || completing) return;
  completing = id;
  $("current").classList.add("completing");
  setTimeout(async () => {
    await act(`/api/tasks/${id}/done`, { done: true });
    completing = null;
    $("current").classList.remove("completing");
    renderCurrent();
  }, 450);
});

/* ================================================================ calendar */

let CAL = null;

async function pollCal(force) {
  try {
    CAL = await api("/api/calendar" + (force ? "?refresh=1" : ""));
  } catch (e) {
    // 404 = the page is newer than the running server.py
    CAL = { status: String(e.message).endsWith("404") ? "outdated" : "error", events: [] };
  }
  renderCal();
}

const hoursOf = (d) => d.getHours() + d.getMinutes() / 60 + d.getSeconds() / 3600;

function fmtTime(d) {
  const h = d.getHours() % 12 || 12, m = d.getMinutes(), ap = d.getHours() < 12 ? "AM" : "PM";
  return m ? `${h}:${String(m).padStart(2, "0")} ${ap}` : `${h} ${ap}`;
}
function fmtHour(h) {
  const hh = h % 24, ap = hh < 12 ? "AM" : "PM";
  return `${hh % 12 || 12} ${ap}`;
}
function fmtIn(mins) {
  if (mins < 60) return `in ${Math.max(1, Math.round(mins))} min`;
  const h = Math.floor(mins / 60), m = Math.round(mins % 60);
  return m ? `in ${h}h ${m}m` : `in ${h}h`;
}

// Greedy lane assignment so overlapping events sit side by side.
function layoutLanes(evs) {
  const out = [];
  let cluster = [], clusterEnd = -1;
  const flush = () => {
    const lanes = [];
    for (const e of cluster) {
      let i = lanes.findIndex((end) => end <= e.sh);
      if (i === -1) { i = lanes.length; lanes.push(0); }
      lanes[i] = e.eh;
      e.lane = i;
    }
    cluster.forEach((e) => (e.lanes = lanes.length));
    out.push(...cluster);
    cluster = [];
  };
  for (const e of evs) {
    if (cluster.length && e.sh >= clusterEnd) flush();
    cluster.push(e);
    clusterEnd = Math.max(clusterEnd, e.eh);
  }
  if (cluster.length) flush();
  return out;
}

function renderCal() {
  const now = new Date();
  const dayStart = new Date(now); dayStart.setHours(0, 0, 0, 0);
  const dayEnd = new Date(dayStart); dayEnd.setDate(dayEnd.getDate() + 1);
  const events = CAL?.events || [];

  const timed = events.filter((e) => !e.all_day).map((e) => {
    const s = new Date(Math.max(new Date(e.start), dayStart));
    const en = new Date(Math.min(new Date(e.end), dayEnd));
    return { ...e, s, en, sh: hoursOf(s), eh: en >= dayEnd ? 24 : hoursOf(en) };
  }).filter((e) => e.eh > e.sh).sort((a, b) => a.sh - b.sh || b.eh - a.eh);

  const nowH = hoursOf(now);
  let startH = 7, endH = 22;
  for (const e of timed) { startH = Math.min(startH, Math.floor(e.sh)); endH = Math.max(endH, Math.ceil(e.eh)); }
  startH = Math.min(startH, Math.floor(nowH));
  endH = Math.min(24, Math.max(endH, Math.ceil(nowH + 0.01)));

  // header: day progress + events done
  const pct = Math.max(0, Math.min(1, (nowH - startH) / (endH - startH)));
  $("dayBar").style.width = `${pct * 100}%`;
  $("dayPct").textContent = `${Math.round(pct * 100)}% of day`;
  const done = timed.filter((e) => e.en <= now).length;
  $("calSummary").textContent = timed.length ? `${done} of ${timed.length} done` : "";

  // now / next line
  const nowEl = $("calNow");
  const status = CAL?.status;
  nowEl.className = "cal-now";
  if (status && status !== "ok") {
    nowEl.classList.add("msg");
    nowEl.textContent = {
      off: "Connect Google in Settings to see today's events.",
      scope: "Calendar access needed: sign in to Google again in Settings.",
      signin: "Google sign-in expired. Click \"Sign in again\" in the task panel.",
      error: "Couldn't load your calendar. Retrying shortly.",
      outdated: "The dashboard server is out of date. Restart server.py (or start.bat).",
    }[status] || "";
  } else if (CAL) {
    const current = timed.filter((e) => e.s <= now && now < e.en);
    const next = timed.find((e) => e.s > now);
    const esc = (s) => s.replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
    if (current.length) {
      const c = current[current.length - 1];
      nowEl.innerHTML = `<span class="tag">Now</span><b>${esc(c.title)}</b> · until ${fmtTime(c.en)}`;
    } else if (next) {
      nowEl.innerHTML = `<span class="tag next">Next</span><b>${esc(next.title)}</b> · ${fmtIn((next.s - now) / 60000)}`;
    } else {
      nowEl.classList.add("msg");
      nowEl.textContent = timed.length ? "Nothing else scheduled today." : "Nothing scheduled today.";
    }
  } else {
    nowEl.textContent = "";
  }

  // all-day chips
  $("allDay").replaceChildren(...events.filter((e) => e.all_day).map((e) => {
    const d = document.createElement("div");
    d.style.setProperty("--c", e.color);
    d.textContent = e.title;
    d.title = `${e.title} · ${e.calendar}`;
    return d;
  }));

  // timeline
  const tl = $("timeline");
  const avail = tl.clientHeight || 600;
  const pph = Math.max(30, (avail - 18) / (endH - startH));
  const y = (h) => (h - startH) * pph + 10;
  const inner = document.createElement("div");
  inner.className = "timeline-inner";
  inner.style.height = `${y(endH) + 8}px`;

  const past = document.createElement("div");
  past.className = "past";
  past.style.height = `${y(nowH)}px`;
  const rail = document.createElement("div");
  rail.className = "rail";
  rail.style.top = `${y(startH)}px`;
  rail.style.height = `${y(nowH) - y(startH)}px`;
  inner.append(past, rail);

  for (let h = startH; h <= endH; h++) {
    const line = document.createElement("div");
    line.className = "hour";
    line.style.top = `${y(h)}px`;
    line.innerHTML = `<span>${fmtHour(h)}</span>`;
    inner.append(line);
  }

  const left = 60, right = 10, width = tl.clientWidth - left - right;
  for (const e of layoutLanes(timed)) {
    const el = document.createElement("div");
    const top = y(e.sh), h = Math.max(18, (e.eh - e.sh) * pph - 2);
    el.className = "event" + (e.en <= now ? " past-ev" : e.s <= now ? " now-ev" : "");
    el.style.setProperty("--c", e.color);
    el.style.top = `${top}px`;
    el.style.height = `${h}px`;
    el.style.left = `${left + (width / e.lanes) * e.lane}px`;
    el.style.width = `${width / e.lanes - 2}px`;
    el.title = `${e.title}\n${fmtTime(e.s)} – ${fmtTime(e.en)}${e.location ? "\n" + e.location : ""}\n${e.calendar}`;
    const t = document.createElement("div");
    t.className = "t";
    t.textContent = e.title;
    el.append(t);
    if (h >= 34) {
      const w = document.createElement("div");
      w.className = "w";
      w.textContent = `${fmtTime(e.s)} – ${fmtTime(e.en)}`;
      el.append(w);
    }
    inner.append(el);
  }

  const nl = document.createElement("div");
  nl.className = "now-line";
  nl.style.top = `${y(nowH)}px`;
  inner.append(nl);

  const keepScroll = tl.scrollTop;
  tl.replaceChildren(inner);
  if (inner.offsetHeight > tl.clientHeight) {
    tl.scrollTop = renderCal.scrolled ? keepScroll : Math.max(0, y(nowH) - tl.clientHeight / 3);
    renderCal.scrolled = true;
  }
}

function render() {
  if (!S) return;
  renderCurrent();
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
function setCal(hidden) {
  document.body.classList.toggle("cal-hidden", hidden);
  $("calBtn").classList.toggle("on", !hidden);
  $("calBtn").title = hidden ? "Show calendar (C)" : "Hide calendar (C)";
  prefs.set("calHidden", hidden);
}
function toggleFullscreen() {
  if (window.pywebview?.api) return window.pywebview.api.toggle_fullscreen();  // desktop app
  document.fullscreenElement ? document.exitFullscreen() : document.documentElement.requestFullscreen().catch(() => {});
}
function toggleHelp(force) {
  const el = $("shortcuts");
  el.hidden = force !== undefined ? !force : !el.hidden;
  if (!el.hidden) toggleMixer(false);
}

$("soundBtn").addEventListener("click", () => toggleMixer());
$("muteBtn").addEventListener("click", () => Sound.toggle());
$("rainBtn").addEventListener("click", toggleForceRain);
$("volReset").addEventListener("click", () => Sound.resetVolumes());
async function googleSignIn() {
  try {
    const r = await api("/api/google/signin", "POST", {});
    toast(r.status === "opened" ? "Finish signing in to Google in your browser." : "A Google sign-in page is already open in your browser.", 8000);
  } catch { toast("Couldn't open Google sign-in."); }
}
$("syncStatus").addEventListener("click", () => { if (S?.sync === "signin") googleSignIn(); });
sliders.forEach((el) => el.addEventListener("input", () => {
  Sound.setVolume(el.dataset.sound, el.value / 100);
  showVolume(el);
}));
$("dimBtn").addEventListener("click", cycleDim);
$("panelBtn").addEventListener("click", () => setPanel(!document.body.classList.contains("panel-hidden")));
$("calBtn").addEventListener("click", () => setCal(!document.body.classList.contains("cal-hidden")));
$("fsBtn").addEventListener("click", toggleFullscreen);
// Exam checklist: a view inside the dashboard (web/checklist.js).
const openChecklist = () => window.Checklist && window.Checklist.toggle();
$("examBtn").addEventListener("click", openChecklist);
$("helpBtn").addEventListener("click", (e) => { e.stopPropagation(); toggleHelp(); });
document.addEventListener("click", (e) => { if (!$("shortcuts").contains(e.target)) toggleHelp(false); });
document.addEventListener("pointerdown", (e) => {
  if (!$("mixer").contains(e.target) && !$("soundBtn").contains(e.target)) toggleMixer(false);
});

document.addEventListener("keydown", (e) => {
  const tag = (e.target.tagName || "").toLowerCase();
  if (tag === "select" || (tag === "input" && e.target.type !== "range") || tag === "textarea" || e.ctrlKey || e.metaKey || e.altKey) return;
  const k = e.key.toLowerCase();
  if (k === "escape" && !$("mixer").hidden) { e.preventDefault(); return toggleMixer(false); }
  if (window.Checklist && window.Checklist.isOpen()) {
    // while the checklist is showing, H hides finished items and Esc goes back
    if (k === "h") { e.preventDefault(); return window.Checklist.hideDone(); }
    if (k === "escape") { e.preventDefault(); return window.Checklist.close(); }
    if (k === "n" || k === "c") return;  // those panels are hidden
  }
  const map = {
    n: () => { setPanel(false); $("addInput").focus(); },
    " ": () => $("timerToggle").click(),
    r: () => $("timerReset").click(),
    s: () => $("swToggle").click(),
    h: () => $("panelBtn").click(),
    c: () => $("calBtn").click(),
    d: cycleDim,
    e: openChecklist,
    m: () => Sound.toggle(),
    v: () => toggleMixer(),
    l: () => Lofi.toggle(),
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
setCal(prefs.get("calHidden", false));
renderCal();
pollCal();
setInterval(pollCal, 60000);
setInterval(renderCal, 30000);
let resizeT;
window.addEventListener("resize", () => { clearTimeout(resizeT); resizeT = setTimeout(renderCal, 150); });
applyDim();
renderSoundBtn();
renderMixer();
renderRainBtn();
renderClock();
Lofi.init();
Sound.init();
wake();
poll();
setInterval(poll, 1500);
setInterval(() => { renderClock(); if (S) { renderTimer(); renderStopwatch(); } }, 500);
Scene.run();
setInterval(pollWeather, 5 * 60000);  // server caches for 10 min
pollOnline();
setInterval(pollOnline, 10000);
pollQuote();
setInterval(pollQuote, 60 * 60000);
