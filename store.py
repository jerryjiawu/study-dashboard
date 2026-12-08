"""Shared state for the study dashboard.

Both the dashboard (main.py) and the MCP server (mcp_server.py) read and write
one JSON file. Every access goes through `transaction()` / `load()`, which take
a cross-process lock file so the two processes never clobber each other.

State lives outside the project folder (default: %LOCALAPPDATA%/StudyDashboard)
because OneDrive likes to lock files it is syncing, which breaks atomic writes.
Override with the STUDY_DASHBOARD_HOME environment variable.
"""

from __future__ import annotations

import json
import os
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path


def data_dir() -> Path:
    override = os.environ.get("STUDY_DASHBOARD_HOME")
    if override:
        base = Path(override)
    else:
        root = os.environ.get("LOCALAPPDATA") or str(Path.home() / ".local" / "share")
        base = Path(root) / "StudyDashboard"
    base.mkdir(parents=True, exist_ok=True)
    return base


STATE_PATH = data_dir() / "state.json"
SETTINGS_PATH = data_dir() / "settings.json"
LOCK_PATH = data_dir() / "state.lock"
STALE_LOCK_SECONDS = 10


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def load_settings() -> dict:
    """Setup choices: location, unit, presence, setup_done.

    legacy_location marks installs from before the setup guide existed: they skip
    it and keep the old default location.
    """
    import json

    try:
        return json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
    except FileNotFoundError:
        pass
    except (OSError, ValueError):
        return {"setup_done": True}
    old = STATE_PATH.exists()
    return save_settings({"setup_done": old, "legacy_location": old})


def save_settings(s: dict) -> dict:
    import json

    tmp = SETTINGS_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(s, indent=2), encoding="utf-8")
    os.replace(tmp, SETTINGS_PATH)
    return s


def new_id() -> str:
    return uuid.uuid4().hex[:8]


def empty_state() -> dict:
    return {
        "version": 1,
        "tasks": [],
        # Short line shown under the clock, e.g. "Ch. 4 - Thermodynamics".
        "focus": "",
        # Focus timer. ends_at / remaining are seconds; running timers use ends_at.
        "timer": {"label": "", "minutes": 25, "ends_at": None, "remaining": None},
        # Stopwatch. elapsed = banked seconds; started_at = epoch while running.
        "stopwatch": {"started_at": None, "elapsed": 0},
        # Pinned "current task". If unset or already done, the first open task is current.
        "current_task_id": None,
        # auto-added items the user removed: {auto_key: date}, so they stay gone
        "dismissed": {},
        # exam checklist ticks: {checkbox key: true}
        "checklist": {},
    }


def current_task(state: dict) -> dict | None:
    """Pinned task if still open; else the study block happening now; else the first open task."""
    pinned = find_task(state, state.get("current_task_id") or "")
    if pinned and not pinned["done"]:
        return pinned
    open_tasks = [t for t in state["tasks"] if not t["done"]]
    now = datetime.now(timezone.utc)
    for t in open_tasks:
        src = t.get("source") or {}
        try:
            if datetime.fromisoformat(src["start"]) <= now < datetime.fromisoformat(src["end"]):
                return t
        except (KeyError, TypeError, ValueError):
            continue
    return open_tasks[0] if open_tasks else None


def remove_tasks(state: dict, predicate) -> int:
    """Remove matching tasks; auto-added ones are remembered so autofill won't re-add them."""
    keep, removed = [], 0
    today = datetime.now().astimezone().date().isoformat()
    for t in state["tasks"]:
        if predicate(t):
            removed += 1
            if t.get("auto_key"):
                state.setdefault("dismissed", {})[t["auto_key"]] = today
        else:
            keep.append(t)
    state["tasks"] = keep
    return removed


# ------------------------------------------------------------ timer/stopwatch

def timer_action(state: dict, action: str, minutes: int | None = None, label: str | None = None) -> dict:
    """start | pause | resume | toggle | reset | set_minutes. Mutates state."""
    t = state["timer"]
    now = time.time()
    if minutes is not None:
        minutes = max(1, min(int(minutes), 240))
    if label is not None:
        t["label"] = label.strip()
    if action == "toggle":
        action = "pause" if t.get("ends_at") else ("resume" if t.get("remaining") is not None else "start")
    if action == "start":
        if minutes is not None:
            t["minutes"] = minutes
        t["ends_at"] = now + t.get("minutes", 25) * 60
        t["remaining"] = None
    elif action == "pause" and t.get("ends_at"):
        t["remaining"] = max(0.0, t["ends_at"] - now)
        t["ends_at"] = None
    elif action == "resume" and t.get("remaining") is not None:
        t["ends_at"] = now + t["remaining"]
        t["remaining"] = None
    elif action == "reset":
        t.update({"ends_at": None, "remaining": None})
    elif action == "set_minutes" and minutes is not None and not t.get("ends_at") and t.get("remaining") is None:
        t["minutes"] = minutes
    return t


def stopwatch_elapsed(sw: dict) -> float:
    extra = time.time() - sw["started_at"] if sw.get("started_at") else 0
    return sw.get("elapsed", 0) + extra


def stopwatch_action(state: dict, action: str) -> dict:
    """start | pause | toggle | reset. Mutates state."""
    sw = state["stopwatch"]
    running = bool(sw.get("started_at"))
    if action == "toggle":
        action = "pause" if running else "start"
    if action == "start" and not running:
        sw["started_at"] = time.time()
    elif action == "pause" and running:
        sw["elapsed"] = stopwatch_elapsed(sw)
        sw["started_at"] = None
    elif action == "reset":
        sw.update({"started_at": None, "elapsed": 0})
    return sw


@contextmanager
def _lock(timeout: float = 5.0):
    deadline = time.monotonic() + timeout
    while True:
        try:
            fd = os.open(LOCK_PATH, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, str(os.getpid()).encode())
            os.close(fd)
            break
        except FileExistsError:
            try:
                if time.time() - LOCK_PATH.stat().st_mtime > STALE_LOCK_SECONDS:
                    LOCK_PATH.unlink(missing_ok=True)
                    continue
            except FileNotFoundError:
                continue
            if time.monotonic() > deadline:
                raise TimeoutError(f"Could not lock {LOCK_PATH}")
            time.sleep(0.02)
    try:
        yield
    finally:
        try:
            LOCK_PATH.unlink(missing_ok=True)
        except OSError:
            pass


def _read() -> dict:
    try:
        with open(STATE_PATH, "r", encoding="utf-8") as f:
            state = json.load(f)
    except FileNotFoundError:
        return empty_state()
    except json.JSONDecodeError:
        # Keep the broken file for inspection rather than silently losing tasks.
        STATE_PATH.replace(STATE_PATH.with_suffix(f".corrupt-{int(time.time())}.json"))
        return empty_state()
    base = empty_state()
    base.update(state)
    return base


def _write(state: dict) -> None:
    tmp = STATE_PATH.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2)
    for attempt in range(20):
        try:
            os.replace(tmp, STATE_PATH)
            return
        except PermissionError:
            time.sleep(0.05 * (attempt + 1))
    os.replace(tmp, STATE_PATH)


def load() -> dict:
    with _lock():
        return _read()


@contextmanager
def transaction():
    """Read-modify-write the state under the lock. Mutate the yielded dict."""
    with _lock():
        state = _read()
        yield state
        _write(state)


def mtime() -> float:
    try:
        return STATE_PATH.stat().st_mtime
    except FileNotFoundError:
        return 0.0


# ---------------------------------------------------------------- task helpers

def make_task(title: str, notes: str = "", google: dict | None = None) -> dict:
    return {
        "id": new_id(),
        "title": title.strip(),
        "notes": notes,
        "done": False,
        "created_at": now_iso(),
        "completed_at": None,
        # {"list_id": ..., "task_id": ..., "list_title": ...} when linked
        "google": google,
        # "ok" | "pending" (local change not yet pushed) | "error"
        "sync": "ok",
        "sync_error": None,
    }


def find_task(state: dict, task_id: str) -> dict | None:
    for t in state["tasks"]:
        if t["id"] == task_id:
            return t
    return None


def set_done(task: dict, done: bool) -> None:
    """Change completion locally and queue a push to Google if linked."""
    if task["done"] == done:
        return
    task["done"] = done
    task["completed_at"] = now_iso() if done else None
    if task.get("google"):
        task["sync"] = "pending"
        task["sync_error"] = None
