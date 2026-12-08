// Exam checklist. Reads the checklist HTML file from the server, rebuilds it as
// acrylic panels over the live wallpaper, and saves ticks to state.json (so they
// survive browser changes and show up everywhere).
//
// Runs in two places: inside the dashboard as a view (press E; exposed as
// window.Checklist), or standalone at /checklist (body.cl), where it also
// drives its own wallpaper and dim.
(() => {
"use strict";

const EMBED = !document.body.classList.contains("cl");

const $ = (id) => document.getElementById(id);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const prefs = {
  get(k, d) { try { const v = localStorage.getItem("sd." + k); return v === null ? d : JSON.parse(v); } catch { return d; } },
  set(k, v) { try { localStorage.setItem("sd." + k, JSON.stringify(v)); } catch {} },
};

const CHECK = '<svg viewBox="0 0 24 24"><path d="M5 12.5l4.5 4.5L19 7.5"/></svg>';
const ICON_EXT = '<svg class="icon" viewBox="0 0 24 24"><path d="M14 4h6v6M20 4l-9 9M18 14v6H4V6h6"/></svg>';
const ICON_FILE = '<svg class="icon" viewBox="0 0 24 24"><path d="M6 3h8l4 4v14H6z"/><path d="M14 3v4h4"/></svg>';

function toast(msg, ms = 3000) {
  const el = $("toast");
  el.textContent = msg;
  el.hidden = false;
  clearTimeout(toast.t);
  toast.t = setTimeout(() => (el.hidden = true), ms);
}

async function api(path, method = "GET", body) {
  const r = await fetch(path, {
    method,
    headers: body ? { "Content-Type": "application/json" } : {},
    body: body ? JSON.stringify(body) : undefined,
  });
  if (!r.ok) throw new Error(`${r.status}`);
  return r.json();
}

/* ============================================================== wallpaper */
// Same scene rules as the dashboard (real sun + real rain), without sound or
// the rain transition clips: this window just shows the matching loop.

let WX = null;
const wxFresh = () => WX && Date.now() / 1000 - WX.fetched < 3600;

function sceneNow() {
  if (wxFresh()) {
    const now = Date.now() / 1000, r = WX.sunrise, s = WX.sunset;
    if (now < r - 1800 || now > s + 1800) return "night";
    if (now < r + 3600 || now > s - 3600) return "sunset";
    return "day";
  }
  const h = new Date().getHours();
  if (h >= 5 && h < 12) return "sunset";
  if (h >= 12 && h < 17) return "day";
  if (h >= 17 && h < 20) return "sunset";
  return "night";
}

const CLIPS = 3;  // raise when a clip changes: browsers cache them for a day
const Scene = {
  els: [$("vA"), $("vB")],
  active: 0,
  current: null,
  async show(name) {
    if (this.current === name) return;
    const next = this.els[1 - this.active], prev = this.els[this.active];
    next.loop = true;
    next.src = `/media/wallpapers/${name}.mp4?v=${CLIPS}`;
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
  },
  async run() {
    for (let i = 0; ; i++) {
      if (i % 20 === 0) { try { const w = await api("/api/weather"); if (w.status === "ok") WX = w; } catch {} }
      const s = sceneNow();
      await this.show(prefs.get("forceRain", false) || (wxFresh() && WX.raining) ? `${s}_rain` : s);
      await sleep(15000);
    }
  },
};

const DIM = [0, 0.3, 0.55];
let dim = prefs.get("clDim", 1);  // a little darker than the dashboard by default: this is reading
function applyDim() {
  $("dim").style.opacity = DIM[dim];
  $("dimBtn").classList.toggle("on", dim > 0);
}

/* ================================================================= parsing */

const MONTHS = { jan: 0, feb: 1, mar: 2, apr: 3, may: 4, jun: 5, jul: 6, aug: 7, sep: 8, oct: 9, nov: 10, dec: 11 };

// "Sun Dec 13, 12:00 PM" / "Fri Dec 4, 11:59 PM" / "Tue Dec 15 3:30" -> Date
function parseWhen(text) {
  const m = /\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+(\d{1,2})(?:,?\s+(\d{1,2})(?::(\d{2}))?\s*(am|pm)?)?/i.exec(text || "");
  if (!m) return null;
  const now = new Date();
  let h = m[3] ? +m[3] : 23, min = m[4] ? +m[4] : (m[3] ? 0 : 59);
  if (m[5]) { const pm = m[5].toLowerCase() === "pm"; if (pm && h < 12) h += 12; if (!pm && h === 12) h = 0; }
  let d = new Date(now.getFullYear(), MONTHS[m[1].toLowerCase()], +m[2], h, min);
  if (d - now > 200 * 86400e3) d.setFullYear(d.getFullYear() - 1);  // e.g. a January date seen in December
  else if (now - d > 200 * 86400e3) d.setFullYear(d.getFullYear() + 1);
  return d;
}

function fmtClock(d) {
  return d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
}

function countdown(d) {
  const now = new Date();
  const ms = d - now;
  if (ms < -3 * 3600e3) return { text: "done", cls: "past" };
  if (ms < 0) return { text: "now", cls: "soon" };
  const day = (x) => new Date(x.getFullYear(), x.getMonth(), x.getDate());
  const days = Math.round((day(d) - day(now)) / 86400e3);
  if (days === 0) return { text: `today ${fmtClock(d)}`, cls: "soon" };
  if (days === 1) return { text: `tomorrow ${fmtClock(d)}`, cls: "soon" };
  return { text: `in ${days} days`, cls: days <= 3 ? "soon" : "" };
}

// Copy inline content, keeping only harmless formatting and links.
const KEEP = new Set(["B", "STRONG", "I", "EM", "A", "SPAN", "BR", "CODE", "SUB", "SUP", "SMALL", "U"]);
function clean(node) {
  if (node.nodeType === Node.TEXT_NODE) return document.createTextNode(node.textContent);
  if (node.nodeType !== Node.ELEMENT_NODE) return null;
  const frag = KEEP.has(node.tagName) ? document.createElement(node.tagName.toLowerCase()) : document.createDocumentFragment();
  if (node.tagName === "A") linkify(frag, node.getAttribute("href"));
  node.childNodes.forEach((c) => { const x = clean(c); if (x) frag.appendChild(x); });
  return frag;
}

let FILES_ROOT = "";
const SERVE = /\.(pdf|html?|png|jpe?g|gif|svg|txt|md|mp4)$/i;

// file:///C:/Users/.../Documents/x.pdf#page=3 -> /local/x.pdf#page=3 (or "open with Windows")
function linkify(a, href) {
  if (!href) return;
  if (/^file:/i.test(href)) {
    const [raw, hash = ""] = href.split("#");
    let path = decodeURIComponent(raw.replace(/^file:\/*/i, "")).replace(/\\/g, "/");
    const root = FILES_ROOT.replace(/\/+$/, "") + "/";
    if (path.toLowerCase().startsWith(root.toLowerCase())) {
      const rel = path.slice(root.length);
      a.dataset.kind = "file";
      if (SERVE.test(rel)) {
        a.href = "/local/" + rel.split("/").map(encodeURIComponent).join("/") + (hash ? "#" + hash : "");
        a.target = "_blank";
      } else {
        a.href = "#";
        a.dataset.open = rel;
        a.title = "Opens with Windows";
      }
    } else {
      a.href = "#";
      a.dataset.missing = path;
    }
    return;
  }
  if (/^https?:/i.test(href)) {
    a.href = href;
    a.target = "_blank";
    a.rel = "noopener noreferrer";
    a.dataset.kind = "web";
  }
}

/* ================================================================== render */

let CHECKED = {};
let SOURCE = "";
let keyOf = new Map();  // checkbox element in source doc -> key

function buildItem(li) {
  const box = li.querySelector("input[type=checkbox]");
  const key = keyOf.get(box);
  const span = li.querySelector(":scope > span") || li;
  const row = document.createElement("li");
  row.className = "item";
  row.dataset.key = key;

  const check = document.createElement("span");
  check.className = "check";
  check.innerHTML = CHECK;

  const body = document.createElement("div");
  const text = document.createElement("div");
  text.className = "item-text";
  const links = [];
  span.childNodes.forEach((c) => {
    if (c.nodeType === Node.ELEMENT_NODE && c.classList.contains("res")) {
      c.querySelectorAll("a").forEach((a) => links.push(a));
    } else if (!(c.nodeType === Node.ELEMENT_NODE && c.tagName === "INPUT")) {
      const x = clean(c);
      if (x) text.appendChild(x);
    }
  });
  body.appendChild(text);

  if (links.length) {
    const res = document.createElement("div");
    res.className = "res";
    links.forEach((src) => {
      const a = document.createElement("a");
      linkify(a, src.getAttribute("href"));
      a.innerHTML = a.dataset.kind === "web" ? ICON_EXT : ICON_FILE;
      a.append(src.textContent.trim());
      res.appendChild(a);
    });
    body.appendChild(res);
  }

  // dated items ("<b>Fri Dec 4, 11:00 AM</b> ...") turn amber when close and red when overdue
  const b = text.querySelector("b");
  const when = b && parseWhen(b.textContent);
  if (when) row.dataset.when = when.getTime();

  row.append(check, body);
  return row;
}

// h3 + ul pairs -> groups
function buildGroups(nodes) {
  const out = [];
  let group = null;
  for (const n of nodes) {
    if (n.tagName === "H3") {
      group = document.createElement("section");
      group.className = "group";
      group.innerHTML = `<div class="group-title"><span class="eyebrow"></span><span class="count"></span></div>`;
      group.querySelector(".eyebrow").textContent = n.textContent.trim();
      out.push(group);
    } else if (n.tagName === "UL") {
      if (!group) {
        group = document.createElement("section");
        group.className = "group";
        out.push(group);
      }
      const ul = document.createElement("ul");
      ul.className = "items";
      n.querySelectorAll(":scope > li").forEach((li) => ul.appendChild(buildItem(li)));
      group.appendChild(ul);
    }
  }
  return out;
}

function sectionHead(title, meta) {
  const head = document.createElement("div");
  head.className = "sec-head";
  head.innerHTML = `<div><h2></h2><div class="sec-meta"></div></div><div class="sec-count"><span></span><div class="bar"><div></div></div></div>`;
  head.querySelector("h2").textContent = title;
  const m = head.querySelector(".sec-meta");
  if (meta) m.textContent = meta; else m.remove();
  return head;
}

function build(html, name) {
  const doc = new DOMParser().parseFromString(html, "text/html");
  doc.querySelectorAll("script, style, link, iframe, object, embed").forEach((n) => n.remove());

  keyOf = new Map();
  doc.querySelectorAll("input[type=checkbox]").forEach((b, i) => keyOf.set(b, b.id || `i${i}`));

  const title = doc.querySelector("h1")?.textContent.trim() || name.replace(/\.html?$/i, "").replace(/_/g, " ");
  $("clTitle").textContent = title;
  document.title = title;
  const sub = doc.querySelector(".sub")?.textContent.trim();
  $("clSub").textContent = sub || "Exam checklist";

  const main = $("sections");
  main.innerHTML = "";
  const rail = $("rail");
  rail.innerHTML = "";

  // intro: exam table + anything before the first course section
  const secs = [...doc.querySelectorAll(".sec")];
  const introNodes = [...doc.body.children].filter((n) => !n.classList.contains("sec") && !["H1", "SCRIPT"].includes(n.tagName) && !n.classList.contains("sub"));
  if (introNodes.length) {
    const p = document.createElement("section");
    p.className = "sec-panel acrylic";
    p.id = "sec-intro";
    p.appendChild(sectionHead("Before finals", ""));
    const table = introNodes.find((n) => n.tagName === "TABLE");
    if (table) {
      const t = document.createElement("table");
      t.className = "exam-table";
      table.querySelectorAll("tr").forEach((tr) => {
        const row = t.insertRow();
        tr.querySelectorAll("td, th").forEach((td) => { const c = row.insertCell(); c.appendChild(clean(td)); });
      });
      p.appendChild(t);
    }
    buildGroups(introNodes.filter((n) => n.tagName !== "TABLE")).forEach((g) => p.appendChild(g));
    if (!p.querySelector(".item")) p.querySelector(".sec-count").remove();
    main.appendChild(p);
  }

  // one panel + one rail card per course
  secs.forEach((sec, i) => {
    const h2 = sec.querySelector("h2")?.textContent.trim() || `Section ${i + 1}`;
    const metaText = sec.querySelector(".meta")?.textContent.trim() || "";
    const p = document.createElement("section");
    p.className = "sec-panel acrylic";
    p.id = `sec-${i}`;
    p.appendChild(sectionHead(h2, metaText));
    sec.querySelectorAll(":scope > .note").forEach((n) => {
      const note = document.createElement("p");
      note.className = "sec-note";
      note.appendChild(clean(n));
      p.appendChild(note);
    });
    buildGroups([...sec.children]).forEach((g) => p.appendChild(g));
    main.appendChild(p);

    const card = document.createElement("button");
    card.className = "exam";
    card.dataset.sec = p.id;
    const parts = metaText.split("·").map((s) => s.trim());
    const when = parseWhen(metaText);
    if (when) card.dataset.when = when.getTime();
    card.innerHTML = `<div class="exam-head"><span class="exam-name"></span><span class="exam-when"></span></div>
      <div class="exam-sub"></div><div class="bar"><div></div></div><div class="exam-pct"></div>`;
    card.querySelector(".exam-name").textContent = h2;
    card.querySelector(".exam-sub").textContent = parts.slice(0, 2).join(" · ");
    card.addEventListener("click", () => document.getElementById(p.id).scrollIntoView({ behavior: "smooth", block: "start" }));
    rail.appendChild(card);
  });

  applyChecks();
}

function applyChecks() {
  const now = Date.now();
  let done = 0, total = 0;
  document.querySelectorAll(".item").forEach((it) => {
    const on = !!CHECKED[it.dataset.key];
    it.classList.toggle("done", on);
    const w = +it.dataset.when;
    it.classList.toggle("late", !!w && w < now);
    it.classList.toggle("soon", !!w && w >= now && w - now < 48 * 3600e3);
    total++; if (on) done++;
  });
  $("doneCount").textContent = done;
  $("totalCount").textContent = ` / ${total}`;
  $("doneBar").style.width = total ? `${(100 * done) / total}%` : "0";

  document.querySelectorAll(".group").forEach((g) => {
    const items = g.querySelectorAll(".item"), d = g.querySelectorAll(".item.done").length;
    const c = g.querySelector(".group-title .count");
    if (c) c.textContent = items.length ? `${d}/${items.length}` : "";
    g.classList.toggle("all-done", items.length > 0 && d === items.length);
  });

  const progress = {};
  document.querySelectorAll(".sec-panel").forEach((p) => {
    const items = p.querySelectorAll(".item"), d = p.querySelectorAll(".item.done").length;
    progress[p.id] = [d, items.length];
    const c = p.querySelector(".sec-count");
    if (c) {
      c.querySelector("span").textContent = items.length ? `${d} of ${items.length} done` : "";
      c.querySelector(".bar > div").style.width = items.length ? `${(100 * d) / items.length}%` : "0";
    }
  });

  let nextMarked = false;
  document.querySelectorAll(".exam").forEach((card) => {
    const [d, n] = progress[card.dataset.sec] || [0, 0];
    card.querySelector(".bar > div").style.width = n ? `${(100 * d) / n}%` : "0";
    card.querySelector(".exam-pct").textContent = n ? `${d}/${n} · ${Math.round((100 * d) / n)}%` : "";
    const w = +card.dataset.when;
    const whenEl = card.querySelector(".exam-when");
    if (w) {
      const c = countdown(new Date(w));
      whenEl.textContent = c.text;
      whenEl.className = "exam-when " + (c.cls === "soon" ? "soon" : "");
      card.classList.toggle("is-past", c.cls === "past");
      const isNext = !nextMarked && c.cls !== "past";
      card.classList.toggle("next", isNext);
      if (isNext) nextMarked = true;
    }
  });
}

/* ================================================================== events */

$("sections").addEventListener("click", async (e) => {
  const a = e.target.closest("a");
  if (a) {
    if (a.dataset.open) {
      e.preventDefault();
      try { await api("/api/open", "POST", { path: a.dataset.open }); toast(`Opening ${a.textContent.trim()}…`); }
      catch (err) { toast(err.message === "404" ? "That file isn't there anymore." : "Couldn't open that file."); }
    } else if (a.dataset.missing) {
      e.preventDefault();
      toast("That file is outside Documents, so it can't be opened from here.");
    }
    return;  // links never toggle the item
  }
  const it = e.target.closest(".item");
  if (!it) return;
  const key = it.dataset.key, on = !CHECKED[key];
  if (on) CHECKED[key] = true; else delete CHECKED[key];
  applyChecks();
  try {
    const r = await api("/api/checklist", "POST", { key, done: on });
    CHECKED = r.checked;
  } catch {
    toast("Couldn't save. Is the dashboard server running?");
  }
  applyChecks();
});

function setHideDone(on) {
  document.body.classList.toggle("hide-done", on);
  $("hideDone").classList.toggle("on", on);
  $("hideDone").textContent = on ? "Show done" : "Hide done";
  prefs.set("clHideDone", on);
}
$("hideDone").addEventListener("click", () => setHideDone(!document.body.classList.contains("hide-done")));
/* ==================================================================== boot */

async function load() {
  try {
    const r = await api("/api/checklist");
    if (r.status !== "ok") {
      $("sections").innerHTML = '<p class="loading">No checklist found. Put a file with "checklist" in its name (e.g. Final_Exam_Checklist.html) in the study-dashboard folder.</p>';
      return;
    }
    FILES_ROOT = r.files_root;
    CHECKED = r.checked || {};
    if (r.html !== SOURCE) { SOURCE = r.html; build(r.html, r.name); }
    else applyChecks();
  } catch {
    if (!SOURCE) $("loading").textContent = "Can't reach the dashboard server.";
  }
}

setHideDone(prefs.get("clHideDone", false));

if (EMBED) {
  // Dashboard view: shown in place of the task/clock/calendar panels.
  let timer = null;
  const view = $("clView");
  const Checklist = {
    isOpen: () => document.body.classList.contains("cl-open"),
    open() {
      view.hidden = false;
      document.body.classList.add("cl-open");
      load();
      clearInterval(timer);
      timer = setInterval(load, 15000);  // edits to the file, ticks from elsewhere
      prefs.set("clOpen", true);
    },
    close() {
      view.hidden = true;
      document.body.classList.remove("cl-open");
      clearInterval(timer);
      prefs.set("clOpen", false);
    },
    toggle() { this.isOpen() ? this.close() : this.open(); },
    hideDone() { $("hideDone").click(); },
  };
  $("dashBtn").addEventListener("click", () => Checklist.close());
  window.Checklist = Checklist;
  if (prefs.get("clOpen", false)) Checklist.open();
} else {
  $("dimBtn").addEventListener("click", () => { dim = (dim + 1) % DIM.length; prefs.set("clDim", dim); applyDim(); });
  $("dashBtn").addEventListener("click", () => { location.href = "/"; });
  document.addEventListener("keydown", (e) => {
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    const k = e.key.toLowerCase();
    if (k === "h") $("hideDone").click();
    else if (k === "d") $("dimBtn").click();
  });
  applyDim();
  load();
  setInterval(load, 15000);
  Scene.run();
}
})();
