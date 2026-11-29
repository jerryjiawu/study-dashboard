"""Study dashboard web server.

    python server.py            # serves http://127.0.0.1:8765 and opens it
    python server.py --no-browser --port 9000

Serves the web UI from ./web, the videos/sounds, and a small JSON API that
reads/writes the same state file the MCP server uses. A background thread
syncs linked tasks with Google Tasks.
"""

from __future__ import annotations

import argparse
import threading
import time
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
        st["tasks"] = [t for t in st["tasks"] if t["id"] != task_id]
        out = public_state(st)
    return jsonify(out)


@app.post("/api/tasks/clear-done")
def clear_done():
    with store.transaction() as st:
        st["tasks"] = [t for t in st["tasks"] if not t["done"]]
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
    sync_wake.set()
    return jsonify({"ok": True})


# ----------------------------------------------------------------------- sync

def sync_loop():
    """Push dashboard check-offs right away; pull changes made in Google every 45s."""
    global sync_status
    last_pull = 0.0
    last_retry = time.time()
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
