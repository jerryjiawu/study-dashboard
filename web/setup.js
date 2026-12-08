// Setup guide: shown on first run, and from the dock's settings button.
(() => {
"use strict";
const box = $("setup");
const steps = [...box.querySelectorAll("section")];
let at = 0, first = false, info = null, poll = null, fileError = false;

$("suDots").replaceChildren(...steps.map(() => document.createElement("i")));

function show(i) {
  at = Math.max(0, Math.min(steps.length - 1, i));
  steps.forEach((s, n) => (s.hidden = n !== at));
  [...$("suDots").children].forEach((d, n) => d.classList.toggle("on", n <= at));
  $("suStep").textContent = steps[at].dataset.step;
  $("suBack").style.visibility = at ? "" : "hidden";
  const last = at === steps.length - 1;
  $("suSkip").style.visibility = last ? "hidden" : "";
  $("suSkip").textContent = first ? "Skip setup" : "Close";
  $("suNext").textContent = last ? "Start studying" : at === 0 ? "Get started" : "Next";
  clearInterval(poll);
  if (steps[at].contains($("suSignin"))) poll = setInterval(refresh, 2000);
  (steps[at].contains($("suQuery")) ? $("suQuery") : $("suNext")).focus();
}

async function refresh() {
  try { info = await api("/api/setup"); } catch { return; }
  render();
}

async function save(change) {
  try { info = await api("/api/setup", "POST", change); } catch { toast("Couldn't save that. Try again."); return; }
  render();
  if ("location" in change || "unit" in change) { await pollWeather(); Scene.wake(); }
  if ("presence" in change || "done" in change) pollOnline();
}

const press = (id, on) => $(id).setAttribute("aria-pressed", on);

function render() {
  const loc = info.location;
  $("suChosen").hidden = !loc;
  if (loc) $("suChosen").textContent = "Using " + (loc.place || `${loc.lat}, ${loc.lon}`) + (info.location_locked ? " (set by environment variables)" : "");
  for (const b of $("suUnit").children) b.classList.toggle("on", b.dataset.v === info.unit);

  const g = info.google;
  $("suGoogleSteps").hidden = g.client;
  $("suPick").textContent = g.client ? "Use a different JSON file" : "Choose the JSON file";
  $("suPick").hidden = g.signed_in;
  $("suSignin").hidden = !g.client;
  $("suSignin").textContent = g.signed_in ? "Sign in again" : "Sign in with Google";
  $("suSignin").disabled = g.busy;
  if (!fileError) {
    googleStatus(
      g.busy ? "Finish signing in, in your browser…" : g.error || (g.signed_in ? "Connected." : g.client ? "File saved. Now sign in." : ""),
      g.busy ? "" : g.error ? "err" : g.signed_in ? "ok" : "");
  }
  press("suSound", !Sound.muted);
  press("suLofi", Lofi.on);
  press("suPresence", info.presence);
  $("suData").textContent = info.data_dir;
  $("suMcp").textContent = JSON.stringify({ mcpServers: { "study-dashboard": info.mcp } }, null, 2);
}

/* ---------------------------------------------------------------- location */

function choose(r) {
  $("suResults").replaceChildren();
  $("suQuery").value = "";
  save({ location: { lat: r.lat, lon: r.lon, place: r.place } });
}

function message(text) {
  const p = document.createElement("p");
  p.textContent = text;
  $("suResults").replaceChildren(p);
}

let searchRun = 0;
async function search() {
  const q = $("suQuery").value.trim(), run = ++searchRun;
  if (q.length < 2) return $("suResults").replaceChildren();
  message("Searching…");
  let r;
  try { r = await api("/api/setup/search?q=" + encodeURIComponent(q)); } catch { r = { error: "Couldn't search. Try again." }; }
  if (run !== searchRun) return;  // a newer search is running
  if (r.error || !r.results.length) return message(r.error || "No places found. Try just the city name.");
  $("suResults").replaceChildren(...r.results.map((x) => {
    const b = document.createElement("button"), d = document.createElement("span");
    b.type = "button";
    d.textContent = x.detail;
    b.append(x.place, d);
    b.addEventListener("click", () => choose(x));
    return b;
  }));
}

let typing;
$("suQuery").addEventListener("input", () => { clearTimeout(typing); typing = setTimeout(search, 350); });
$("suSearch").addEventListener("submit", (e) => { e.preventDefault(); clearTimeout(typing); search(); });
$("suLocate").addEventListener("click", async () => {
  searchRun++;
  $("suLocate").disabled = true;
  message("Looking…");
  let r;
  try { r = await api("/api/setup/locate", "POST", {}); } catch { r = { error: "Couldn't detect your location. Search for your city instead." }; }
  $("suLocate").disabled = false;
  r.error ? message(r.error) : choose(r);
});
$("suUnit").addEventListener("click", (e) => { if (e.target.dataset.v) save({ unit: e.target.dataset.v }); });

/* ------------------------------------------------------------------ google */

function googleStatus(text, cls) {
  $("suGoogleStatus").textContent = text;
  $("suGoogleStatus").className = "su-status " + cls;
}

$("suPick").addEventListener("click", () => $("suFile").click());
$("suFile").addEventListener("change", async () => {
  const f = $("suFile").files[0];
  if (!f) return;
  let r;
  try { r = await api("/api/setup/google-client", "POST", { text: f.size < 20000 ? await f.text() : "" }); }
  catch { r = { error: "Couldn't save that file. Try again." }; }
  $("suFile").value = "";
  fileError = !!r.error;
  if (r.error) googleStatus(r.error, "err");
  refresh();
});
$("suSignin").addEventListener("click", async () => {
  fileError = false;
  try { await api("/api/google/signin", "POST", {}); } catch { toast("Couldn't open Google sign-in."); }
  refresh();
});

/* ------------------------------------------------------------- preferences */

$("suSound").addEventListener("click", () => { Sound.toggle(); Lofi.render(); render(); });
$("suLofi").addEventListener("click", () => { Lofi.toggle(); render(); });
$("suPresence").addEventListener("click", () => save({ presence: !info.presence }));

/* -------------------------------------------------------------- navigation */

function close() {
  clearInterval(poll);
  box.hidden = true;
  document.activeElement?.blur();
  if (info?.needed) save({ done: true });
}
$("suNext").addEventListener("click", () => (at === steps.length - 1 ? close() : show(at + 1)));
$("suBack").addEventListener("click", () => show(at - 1));
$("suSkip").addEventListener("click", close);

// Keep the dashboard's shortcuts quiet, and Tab inside the guide, while it's open.
window.addEventListener("keydown", (e) => {
  if (box.hidden) return;
  e.stopPropagation();
  if (e.key === "Escape" && !first) close();
  if (e.key === "Tab") {
    const f = [...box.querySelectorAll("button, input:not([type=file]), a, summary")]
      .filter((x) => x.offsetParent && !x.disabled && getComputedStyle(x).visibility !== "hidden");
    const i = f.indexOf(document.activeElement);
    if (i < 0 || (e.shiftKey ? i === 0 : i === f.length - 1)) {
      e.preventDefault();
      f[e.shiftKey ? f.length - 1 : 0].focus();
    }
  }
}, true);

async function open(step) {
  await refresh();
  if (!info) return toast("Can't open settings. Restart the dashboard and try again.");
  first = info.needed;
  box.hidden = false;
  show(step);
}
$("setupBtn").addEventListener("click", () => open(1));
(async () => { await refresh(); if (info?.needed) open(0); })();
})();
