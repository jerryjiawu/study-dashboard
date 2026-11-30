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
import threading
import time
import urllib.parse
import urllib.request
import webbrowser
from pathlib import Path

from flask import Flask, abort, jsonify, request, send_from_directory

import gtasks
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


@app.post("/api/focus")
def focus():
    with store.transaction() as st:
        st["focus"] = str(body().get("text", "")).strip()[:200]
        out = public_state(st)
    return jsonify(out)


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

    ALLOWED_HOSTS.update({f"127.0.0.1:{args.port}", f"localhost:{args.port}"})
    threading.Thread(target=sync_loop, daemon=True).start()
    url = f"http://127.0.0.1:{args.port}/"
    print(f"Study dashboard: {url}")
    if not args.no_browser:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    app.run(host="127.0.0.1", port=args.port, threaded=True, use_reloader=False)


if __name__ == "__main__":
    main()
