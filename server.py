"""Study dashboard web server.

    python server.py            # serves http://127.0.0.1:8765 and opens it
    python server.py --no-browser --port 9000

Serves the web UI from ./web, the videos/sounds, and a small JSON API that
reads/writes the same state file the MCP server uses. A background thread
syncs linked tasks with Google Tasks.
"""

from __future__ import annotations

import argparse
import json
import os
import socket
import threading
import time
import urllib.parse
import urllib.request
import uuid
import webbrowser
from pathlib import Path

from flask import Flask, Response, abort, jsonify, request, send_from_directory

import gtasks
import lofi
import store

ROOT = Path(__file__).resolve().parent
WEB = ROOT / "web"

app = Flask(__name__, static_folder=None)
ALLOWED_HOSTS: set[str] = set()

sync_wake = threading.Event()
fill_requested = threading.Event()
sync_status = "off"  # off | ok | syncing | offline | signin


# ------------------------------------------------------------------- security

@app.before_request
def local_only():
    # Blocks DNS-rebinding: only answer requests addressed to our own host:port.
    if request.host not in ALLOWED_HOSTS:
        abort(403)
    # State changes must be JSON, which cross-site pages can't send without CORS.
    if request.method in ("POST", "DELETE", "PATCH") and not request.is_json:
        abort(415)


# --------------------------------------------------------------------- static

@app.get("/")
def index():
    return send_from_directory(WEB, "index.html", max_age=0)


@app.get("/web/<path:name>")
def web_file(name):
    return send_from_directory(WEB, name, max_age=0)


@app.get("/media/wallpapers/<path:name>")
def wallpaper(name):
    return send_from_directory(ROOT / "wallpapers", name, max_age=86400)


@app.get("/media/sounds/<path:name>")
def sound(name):
    return send_from_directory(ROOT / "sounds", name, max_age=86400)


@app.get("/favicon.png")
def favicon():
    return send_from_directory(ROOT, "icon.png")


# ------------------------------------------------------------------ checklist
# The exam checklist is any *checklist*.html in this folder (newest wins). The
# /checklist page restyles it; ticks are kept in state.json. Its file:/// links
# point into Documents, which browsers won't open from a web page, so files there
# are served under /local/ (PDFs, pages, images) or opened with Windows (others).

FILES_ROOT = Path(os.environ.get("STUDY_DASHBOARD_FILES", ROOT.parent)).resolve()
LOCAL_SERVE = {".pdf", ".html", ".htm", ".png", ".jpg", ".jpeg", ".gif", ".svg", ".txt", ".md", ".css", ".js", ".mp4"}
OPEN_OK = {".pdf", ".docx", ".doc", ".pptx", ".ppt", ".xlsx", ".xls", ".csv", ".txt", ".md", ".png", ".jpg",
           ".jpeg", ".gif", ".html", ".htm", ".ipynb", ".c", ".h", ".ino", ".zip", ".mp4"}


def checklist_file() -> Path | None:
    found = [p for p in ROOT.glob("*.html") if "checklist" in p.name.lower()]
    return max(found, key=lambda p: p.stat().st_mtime) if found else None


def local_path(rel: str) -> Path:
    p = (FILES_ROOT / rel).resolve()
    if p != FILES_ROOT and FILES_ROOT not in p.parents:
        abort(403)
    if not p.exists():
        abort(404)
    return p


@app.get("/checklist")
def checklist_page():
    return send_from_directory(WEB, "checklist.html", max_age=0)


@app.get("/api/checklist")
def checklist_get():
    f = checklist_file()
    if f is None:
        return jsonify({"status": "missing"})
    return jsonify({
        "status": "ok",
        "name": f.name,
        "html": f.read_text(encoding="utf-8", errors="replace"),
        "checked": store.load().get("checklist", {}),
        "files_root": FILES_ROOT.as_posix(),
    })


@app.post("/api/checklist")
def checklist_set():
    b = body()
    key = str(b.get("key", ""))[:40]
    if not key:
        abort(400)
    with store.transaction() as st:
        cl = st.setdefault("checklist", {})
        if b.get("done"):
            cl[key] = True
        else:
            cl.pop(key, None)
        out = dict(cl)
    return jsonify({"checked": out})


@app.get("/local/<path:rel>")
def local_file(rel):
    p = local_path(rel)
    if p.is_dir() or p.suffix.lower() not in LOCAL_SERVE:
        abort(403)
    resp = send_from_directory(p.parent, p.name, max_age=0)
    if p.suffix.lower() in (".html", ".htm", ".svg"):
        # opaque origin: a local page can't call this dashboard's API
        resp.headers["Content-Security-Policy"] = "sandbox allow-scripts allow-popups allow-popups-to-escape-sandbox allow-forms"
    return resp


@app.post("/api/open")
def open_local():
    p = local_path(str(body().get("path", "")))
    if not p.is_dir() and p.suffix.lower() not in OPEN_OK:
        abort(403)  # documents and folders only, never programs or scripts
    os.startfile(p)  # noqa: S606 - Windows: open with the default app / Explorer
    return jsonify({"ok": True})


# ------------------------------------------------------------------------ api

def public_state(st: dict) -> dict:
    return {
        "tasks": st["tasks"],
        "focus": st["focus"],
        "timer": st["timer"],
        "stopwatch": st["stopwatch"],
        "current_task_id": (store.current_task(st) or {}).get("id"),
        "sync": sync_status,
        "now": time.time(),
    }


def body() -> dict:
    return request.get_json(silent=True) or {}


@app.get("/api/state")
def get_state():
    return jsonify(public_state(store.load()))


@app.post("/api/tasks")
def add_task():
    title = str(body().get("title", "")).strip()
    if not title:
        abort(400)
    with store.transaction() as st:
        st["tasks"].append(store.make_task(title[:300]))
        out = public_state(st)
    return jsonify(out)


@app.post("/api/tasks/<task_id>/done")
def set_done(task_id):
    done = bool(body().get("done", True))
    with store.transaction() as st:
        t = store.find_task(st, task_id)
        if t is None:
            abort(404)
        store.set_done(t, done)
        out = public_state(st)
    sync_wake.set()
    return jsonify(out)


@app.delete("/api/tasks/<task_id>")
def remove_task(task_id):
    with store.transaction() as st:
        store.remove_tasks(st, lambda t: t["id"] == task_id)
        out = public_state(st)
    return jsonify(out)


@app.post("/api/tasks/clear-done")
def clear_done():
    with store.transaction() as st:
        store.remove_tasks(st, lambda t: t["done"])
        out = public_state(st)
    return jsonify(out)


@app.post("/api/timer")
def timer():
    b = body()
    with store.transaction() as st:
        store.timer_action(st, str(b.get("action", "")), b.get("minutes"), b.get("label"))
        out = public_state(st)
    return jsonify(out)


@app.post("/api/stopwatch")
def stopwatch():
    with store.transaction() as st:
        store.stopwatch_action(st, str(body().get("action", "")))
        out = public_state(st)
    return jsonify(out)


@app.post("/api/current")
def set_current():
    task_id = body().get("task_id")
    with store.transaction() as st:
        if task_id and store.find_task(st, task_id) is None:
            abort(404)
        st["current_task_id"] = task_id or None
        out = public_state(st)
    return jsonify(out)


_cal_cache = {"key": None, "at": 0.0, "data": None}
_cal_lock = threading.Lock()


@app.get("/api/calendar")
def calendar():
    """Today's events, cached for 60s so the page can poll freely."""
    from datetime import date

    force = request.args.get("refresh") == "1"
    key = date.today().isoformat()
    with _cal_lock:
        c = _cal_cache
        if not force and c["key"] == key and time.time() - c["at"] < 60:
            return jsonify(c["data"])
        if not gtasks.is_configured():
            data = {"status": "off", "events": []}
        elif not gtasks.has_scope(gtasks.CALENDAR_SCOPE):
            data = {"status": "scope", "events": []}
        else:
            try:
                data = {"status": "ok", "events": gtasks.calendar_day()}
            except gtasks.NotAuthorized:
                data = {"status": "signin", "events": []}
            except Exception as e:
                # Keep showing the last good schedule if the network blips.
                if c["key"] == key and c["data"] and c["data"]["status"] == "ok":
                    return jsonify({**c["data"], "stale": True})
                data = {"status": "error", "error": str(e)[:200], "events": []}
        data["date"] = key
        c.update(key=key, at=time.time(), data=data)
        return jsonify(data)


# --------------------------------------------------------------------- weather
# Real weather + sunrise/sunset for the wallpaper, from Open-Meteo (free, no key).
# Only the coordinates are sent. Default: University Hill / UBC, Vancouver.

WEATHER_LAT = float(os.environ.get("STUDY_DASHBOARD_LAT", "49.2606"))
WEATHER_LON = float(os.environ.get("STUDY_DASHBOARD_LON", "-123.2460"))
WEATHER_PLACE = os.environ.get("STUDY_DASHBOARD_PLACE", "University Hill")

WMO = {
    0: "Clear", 1: "Mostly clear", 2: "Partly cloudy", 3: "Overcast", 45: "Fog", 48: "Fog",
    51: "Light drizzle", 53: "Drizzle", 55: "Heavy drizzle", 56: "Freezing drizzle", 57: "Freezing drizzle",
    61: "Light rain", 63: "Rain", 65: "Heavy rain", 66: "Freezing rain", 67: "Freezing rain",
    71: "Light snow", 73: "Snow", 75: "Heavy snow", 77: "Snow grains",
    80: "Showers", 81: "Showers", 82: "Heavy showers", 85: "Snow showers", 86: "Snow showers",
    95: "Thunderstorm", 96: "Thunderstorm", 99: "Thunderstorm",
}
RAIN_CODES = set(range(51, 68)) | {80, 81, 82, 95, 96, 99}

_wx = {"at": 0.0, "data": None}
_wx_lock = threading.Lock()


def fetch_weather() -> dict:
    from datetime import datetime, timedelta, timezone

    q = urllib.parse.urlencode({
        "latitude": WEATHER_LAT, "longitude": WEATHER_LON,
        "current": "temperature_2m,weather_code,precipitation,is_day",
        "daily": "sunrise,sunset", "timezone": "auto", "forecast_days": 1,
    })
    req = urllib.request.Request(f"https://api.open-meteo.com/v1/forecast?{q}", headers={"User-Agent": "study-dashboard"})
    with urllib.request.urlopen(req, timeout=8) as r:
        d = json.load(r)
    tz = timezone(timedelta(seconds=d.get("utc_offset_seconds", 0)))
    epoch = lambda s: datetime.fromisoformat(s).replace(tzinfo=tz).timestamp()  # noqa: E731
    cur = d["current"]
    code = int(cur.get("weather_code", 0))
    return {
        "status": "ok",
        "place": WEATHER_PLACE,
        "code": code,
        "label": WMO.get(code, "—"),
        "temp": cur.get("temperature_2m"),
        "raining": code in RAIN_CODES or (cur.get("precipitation") or 0) >= 0.2 and code < 70,
        "is_day": bool(cur.get("is_day")),
        "sunrise": epoch(d["daily"]["sunrise"][0]),
        "sunset": epoch(d["daily"]["sunset"][0]),
        "fetched": time.time(),
    }


@app.get("/api/weather")
def weather():
    with _wx_lock:
        if _wx["data"] and time.time() - _wx["at"] < 600:
            return jsonify(_wx["data"])
        try:
            _wx["data"], _wx["at"] = fetch_weather(), time.time()
        except Exception as e:
            print(f"weather fetch failed: {e}")
            _wx["at"] = time.time() - 480  # retry in ~2 minutes
            if _wx["data"]:
                return jsonify({**_wx["data"], "stale": True})
            return jsonify({"status": "error"})
        return jsonify(_wx["data"])


# ----------------------------------------------------------------------- quote
# One encouraging quote per day from ZenQuotes' quote of the day (free, no key).
# Cached on disk by date, so the API is hit at most about once a day.

QUOTE_PATH = store.data_dir() / "quote.json"
QUOTE_FALLBACK = [
    ("It always seems impossible until it's done.", "Nelson Mandela"),
    ("The secret of getting ahead is getting started.", "Mark Twain"),
    ("Success is the sum of small efforts, repeated day in and day out.", "Robert Collier"),
    ("You don't have to see the whole staircase, just take the first step.", "Martin Luther King Jr."),
    ("Learning never exhausts the mind.", "Leonardo da Vinci"),
    ("It does not matter how slowly you go as long as you do not stop.", "Confucius"),
    ("The expert in anything was once a beginner.", "Helen Hayes"),
    ("Small steps every day add up to big results.", "Unknown"),
    ("Don't watch the clock; do what it does. Keep going.", "Sam Levenson"),
    ("Discipline is choosing between what you want now and what you want most.", "Abraham Lincoln"),
]
_quote_lock = threading.Lock()
_quote_retry = {"at": 0.0}


def fetch_quote() -> dict:
    req = urllib.request.Request("https://zenquotes.io/api/today", headers={"User-Agent": "study-dashboard"})
    with urllib.request.urlopen(req, timeout=8) as r:
        d = json.load(r)
    q = d[0] if isinstance(d, list) and d else {}
    text, author = str(q.get("q", "")).strip(), str(q.get("a", "")).strip()
    if not text or "zenquotes.io" in text.lower():  # rate-limit notice comes back as a "quote"
        raise ValueError("no quote in response")
    return {"text": text, "author": author}


@app.get("/api/quote")
def quote():
    from datetime import date

    today = date.today().isoformat()
    with _quote_lock:
        cached = None
        try:
            cached = json.loads(QUOTE_PATH.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
        if cached and cached.get("date") == today:
            return jsonify(cached)
        if time.time() >= _quote_retry["at"]:
            try:
                q = {**fetch_quote(), "date": today, "source": "zenquotes"}
                tmp = QUOTE_PATH.with_suffix(".tmp")
                tmp.write_text(json.dumps(q), encoding="utf-8")
                os.replace(tmp, QUOTE_PATH)
                return jsonify(q)
            except Exception as e:
                print(f"quote fetch failed: {e}")
                _quote_retry["at"] = time.time() + 900  # try again in 15 minutes
        text, author = QUOTE_FALLBACK[date.today().toordinal() % len(QUOTE_FALLBACK)]
        return jsonify({"text": text, "author": author, "date": today, "source": "builtin"})


# ------------------------------------------------------------------------ lofi

@app.get("/api/lofi/stations")
def lofi_stations():
    try:
        return jsonify({"stations": lofi.stations()})
    except lofi.Unavailable as e:
        print(f"lofi: {e}")
        return jsonify({"stations": [], "error": str(e)[:200]})


@app.get("/api/lofi/stream")
def lofi_stream():
    # Each stream runs ffmpeg, so other websites don't get to start one.
    if request.headers.get("Sec-Fetch-Site") in ("cross-site", "same-site"):
        abort(403)
    try:
        stream = lofi.open_stream(request.args.get("station", ""))
    except lofi.Unavailable as e:
        print(f"lofi: {e}")
        return jsonify({"error": str(e)[:200]}), 503
    resp = Response(stream, mimetype="audio/aac", headers={"Cache-Control": "no-store"})
    resp.call_on_close(stream.close)
    return resp


# -------------------------------------------------------------------- presence
# While a dashboard page is open it asks for this every 10 s. We pass on one
# anonymous ping (a random id, nothing else) and get back how many people are
# online. STUDY_DASHBOARD_PRESENCE_URL points it elsewhere; "off" disables it.

PRESENCE_URL = os.environ.get("STUDY_DASHBOARD_PRESENCE_URL", "https://filesharing-pytca.ondigitalocean.app/study/ping")
PRESENCE_ID_PATH = store.data_dir() / "presence_id.txt"
_presence_lock = threading.Lock()
_presence = {"id": None, "at": float("-inf"), "online": None}


def presence_id() -> str:
    try:
        saved = PRESENCE_ID_PATH.read_text(encoding="ascii").strip()
        return uuid.UUID(hex=saved).hex
    except (OSError, ValueError):
        new = uuid.uuid4().hex
        PRESENCE_ID_PATH.write_text(new, encoding="ascii")
        return new


@app.get("/api/presence")
def presence():
    if PRESENCE_URL.lower() in ("", "off"):
        return jsonify({"online": None})
    with _presence_lock:  # several open tabs still make one ping every ~10 s
        if time.monotonic() - _presence["at"] >= 8:
            try:
                _presence["id"] = _presence["id"] or presence_id()
                req = urllib.request.Request(
                    PRESENCE_URL, data=json.dumps({"id": _presence["id"]}).encode(),
                    headers={"Content-Type": "application/json", "User-Agent": "study-dashboard"})
                with urllib.request.urlopen(req, timeout=5) as r:
                    _presence["online"] = int(json.load(r)["online"])
            except Exception:
                _presence["online"] = None  # offline: the page hides the count
            _presence["at"] = time.monotonic()
        return jsonify({"online": _presence["online"]})


@app.post("/api/focus")
def focus():
    with store.transaction() as st:
        st["focus"] = str(body().get("text", "")).strip()[:200]
        out = public_state(st)
    return jsonify(out)


_signin_lock = threading.Lock()


def _signin():
    try:
        gtasks.authorize_interactive(timeout=300)  # opens the default browser on this computer
        _cal_cache["at"] = 0.0
        fill_requested.set()
        sync_wake.set()
        print("Google sign-in finished")
    except Exception as e:
        print(f"Google sign-in failed: {e}")
    finally:
        _signin_lock.release()


@app.post("/api/google/signin")
def google_signin():
    if not _signin_lock.acquire(blocking=False):
        return jsonify({"status": "waiting"})  # a sign-in page is already open
    threading.Thread(target=_signin, daemon=True).start()
    return jsonify({"status": "opened"})


@app.post("/api/sync")
def sync_now():
    if gtasks.is_configured():
        gtasks.retry_errors()
    fill_requested.set()
    sync_wake.set()
    return jsonify({"ok": True})


# ----------------------------------------------------------------------- sync

def sync_loop():
    """Push dashboard check-offs right away; pull changes made in Google every 45s."""
    global sync_status
    last_pull = 0.0
    last_retry = time.time()
    last_fill, fill_day = 0.0, None
    while True:
        woke = sync_wake.wait(timeout=2)
        sync_wake.clear()
        if not gtasks.is_configured():
            sync_status = "off"
            continue
        try:
            now = time.time()
            if now - last_retry > 60:
                gtasks.retry_errors()
                last_retry = now
            if any(t.get("google") and t.get("sync") == "pending" for t in store.load()["tasks"]):
                sync_status = "syncing"
                gtasks.push_pending()
            # Fill in today's study blocks + due-soon Google tasks: at start,
            # every 5 minutes (new blocks/tasks), and when the date changes.
            day = time.strftime("%Y-%m-%d")
            if fill_requested.is_set() or day != fill_day or now - last_fill > 300:
                fill_requested.clear()
                try:
                    gtasks.autofill_today()
                except gtasks.NotAuthorized:
                    raise
                except Exception as e:
                    print(f"autofill failed: {e}")
                last_fill, fill_day = now, day
            if woke or now - last_pull > 45:
                gtasks.pull_remote()
                last_pull = now
            sync_status = "ok"
        except gtasks.NotAuthorized:
            sync_status = "signin"
        except Exception:
            sync_status = "offline"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--no-browser", action="store_true")
    args = ap.parse_args()

    # Windows lets two servers share a port; don't start a second one.
    with socket.socket() as s:
        s.settimeout(1)
        if s.connect_ex(("127.0.0.1", args.port)) == 0:
            print(f"Port {args.port} is already in use; is the dashboard already running?")
            return

    ALLOWED_HOSTS.update({f"127.0.0.1:{args.port}", f"localhost:{args.port}"})
    threading.Thread(target=sync_loop, daemon=True).start()
    url = f"http://127.0.0.1:{args.port}/"
    print(f"Study dashboard: {url}")
    if not args.no_browser:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    app.run(host="127.0.0.1", port=args.port, threaded=True, use_reloader=False)


if __name__ == "__main__":
    main()
