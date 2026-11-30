"""MCP server for the study dashboard.

Lets an AI assistant manage the tasks shown on the wallpaper and link them to
real Google Tasks. When a linked task is checked off on the dashboard, the
dashboard marks the Google task completed (and vice versa).

Run over stdio:  python mcp_server.py
"""

from __future__ import annotations

import time

from mcp.server.fastmcp import FastMCP

import gtasks
import store

mcp = FastMCP(
    "study-dashboard",
    instructions=(
        "Manages the user's distraction-free study dashboard (a desktop wallpaper). "
        "Keep the dashboard short: a handful of concrete tasks for the current study "
        "session, not a whole backlog. Prefer linking a dashboard task to an existing "
        "Google Task (google_list_tasks -> add_task with google_task_id, or "
        "import_google_tasks) so that checking it off on the dashboard completes the "
        "real Google Task. Use create_in_google=True when the task should also exist "
        "in Google Tasks but doesn't yet."
    ),
)


def _public(t: dict) -> dict:
    g = t.get("google")
    return {
        "id": t["id"],
        "title": t["title"],
        "notes": t.get("notes", ""),
        "done": t["done"],
        "linked_google_task": (
            {"list_id": g["list_id"], "task_id": g["task_id"], "list_title": g.get("list_title")}
            if g else None
        ),
        "sync": t.get("sync", "ok") if g else None,
        "sync_error": t.get("sync_error") if g else None,
        "scheduled": t.get("source"),  # calendar study block it came from, if any
        "due": t.get("due"),
    }


def _try_push() -> str | None:
    try:
        gtasks.push_pending()
        return None
    except gtasks.NotAuthorized as e:
        return str(e)
    except Exception as e:
        return f"Google sync failed, the dashboard will retry: {e}"


def _list_title(list_id: str) -> str | None:
    try:
        return gtasks.tasklist_title(list_id)
    except Exception:
        return None


# ------------------------------------------------------------- dashboard tasks

@mcp.tool()
def list_tasks(include_done: bool = True) -> list[dict]:
    """List the tasks currently on the study dashboard."""
    tasks = store.load()["tasks"]
    return [_public(t) for t in tasks if include_done or not t["done"]]


@mcp.tool()
def add_task(
    title: str,
    notes: str = "",
    google_task_id: str | None = None,
    google_list_id: str = "@default",
    create_in_google: bool = False,
) -> dict:
    """Add a task to the dashboard.

    - google_task_id: link to an existing Google Task (find ids with google_list_tasks).
    - create_in_google: also create a new Google Task in google_list_id and link it.
    Linked tasks are checked off in Google when completed on the dashboard.
    """
    google = None
    if google_task_id and create_in_google:
        raise ValueError("Pass either google_task_id or create_in_google, not both.")
    if create_in_google:
        created = gtasks.create_task(google_list_id, title, notes)
        google_task_id = created["id"]
    if google_task_id:
        remote = gtasks.get_task(google_list_id, google_task_id)
        google = {
            "list_id": google_list_id,
            "task_id": google_task_id,
            "list_title": _list_title(google_list_id),
        }
        if not title:
            title = remote.get("title", "")
    if not title.strip():
        raise ValueError("title is required")

    with store.transaction() as st:
        if google:
            for t in st["tasks"]:
                if t.get("google") and t["google"]["task_id"] == google["task_id"]:
                    return {"already_on_dashboard": True, "task": _public(t)}
        task = store.make_task(title, notes, google)
        if google and remote.get("status") == "completed":
            task["done"] = True
            task["completed_at"] = remote.get("completed")
        st["tasks"].append(task)
    return _public(task)


@mcp.tool()
def link_task(task_id: str, google_task_id: str, google_list_id: str = "@default") -> dict:
    """Link an existing dashboard task to an existing Google Task."""
    remote = gtasks.get_task(google_list_id, google_task_id)
    list_title = _list_title(google_list_id)
    with store.transaction() as st:
        t = store.find_task(st, task_id)
        if t is None:
            raise ValueError(f"No dashboard task with id {task_id}")
        t["google"] = {"list_id": google_list_id, "task_id": google_task_id, "list_title": list_title}
        remote_done = remote.get("status") == "completed"
        if t["done"] != remote_done:
            # Local state wins at link time; push it to Google.
            t["sync"] = "pending"
        else:
            t["sync"] = "ok"
        t["sync_error"] = None
        result = _public(t)
    warn = _try_push() if result["sync"] == "pending" else None
    if warn:
        result["warning"] = warn
    return result


@mcp.tool()
def unlink_task(task_id: str) -> dict:
    """Remove the Google Tasks link from a dashboard task (the Google task is untouched)."""
    with store.transaction() as st:
        t = store.find_task(st, task_id)
        if t is None:
            raise ValueError(f"No dashboard task with id {task_id}")
        t["google"] = None
        t["sync"] = "ok"
        t["sync_error"] = None
        return _public(t)


@mcp.tool()
def complete_task(task_id: str, done: bool = True) -> dict:
    """Check off (or un-check) a dashboard task. Linked Google Tasks are updated too."""
    with store.transaction() as st:
        t = store.find_task(st, task_id)
        if t is None:
            raise ValueError(f"No dashboard task with id {task_id}")
        store.set_done(t, done)
        linked = bool(t.get("google"))
    if linked:
        warn = _try_push()
    else:
        warn = None
    t = store.find_task(store.load(), task_id)
    result = _public(t)
    if warn:
        result["warning"] = warn
    return result


@mcp.tool()
def set_current_task(task_id: str | None = None) -> dict:
    """Pin the task shown as "Current task" under the dashboard clock.

    Pass None to unpin (the first open task is then shown). When the pinned task
    is completed, the dashboard moves on to the next open task automatically.
    """
    with store.transaction() as st:
        if task_id and store.find_task(st, task_id) is None:
            raise ValueError(f"No dashboard task with id {task_id}")
        st["current_task_id"] = task_id
        cur = store.current_task(st)
        return {"current_task": _public(cur) if cur else None}


@mcp.tool()
def get_today_schedule() -> dict:
    """Today's Google Calendar events, as shown in the dashboard's day view."""
    return {"events": gtasks.calendar_day()}


@mcp.tool()
def rename_task(task_id: str, title: str) -> dict:
    """Change a dashboard task's title (does not rename the Google task)."""
    with store.transaction() as st:
        t = store.find_task(st, task_id)
        if t is None:
            raise ValueError(f"No dashboard task with id {task_id}")
        t["title"] = title.strip()
        return _public(t)


@mcp.tool()
def remove_task(task_id: str) -> str:
    """Remove a task from the dashboard. A linked Google Task is NOT deleted."""
    with store.transaction() as st:
        before = len(st["tasks"])
        store.remove_tasks(st, lambda t: t["id"] == task_id)
        if len(st["tasks"]) == before:
            raise ValueError(f"No dashboard task with id {task_id}")
    return "removed"


@mcp.tool()
def clear_completed() -> str:
    """Remove all completed tasks from the dashboard (Google Tasks are untouched)."""
    with store.transaction() as st:
        before = len(st["tasks"])
        store.remove_tasks(st, lambda t: t["done"])
        n = before - len(st["tasks"])
    return f"cleared {n} task(s)"


@mcp.tool()
def reorder_tasks(task_ids: list[str]) -> list[dict]:
    """Reorder dashboard tasks. Ids not listed keep their relative order after the listed ones."""
    with store.transaction() as st:
        by_id = {t["id"]: t for t in st["tasks"]}
        ordered = [by_id[i] for i in task_ids if i in by_id]
        rest = [t for t in st["tasks"] if t["id"] not in set(task_ids)]
        st["tasks"] = ordered + rest
        return [_public(t) for t in st["tasks"]]


# ---------------------------------------------------------------- google tasks

@mcp.tool()
def google_status() -> dict:
    """Check whether Google Tasks is connected."""
    if not gtasks.is_configured():
        return {"connected": False, "how_to_fix": "Run `python setup_google.py` in the study-dashboard folder."}
    try:
        lists = gtasks.list_tasklists()
        return {"connected": True, "tasklists": len(lists)}
    except Exception as e:
        return {"connected": False, "error": str(e)}


@mcp.tool()
def google_list_tasklists() -> list[dict]:
    """List the user's Google Tasks lists (id + title). '@default' is the main list."""
    return gtasks.list_tasklists()


@mcp.tool()
def google_list_tasks(list_id: str = "@default", show_completed: bool = False) -> list[dict]:
    """List tasks in a Google Tasks list, with ids usable for linking."""
    return [gtasks.summarize(t) for t in gtasks.list_tasks(list_id, show_completed)]


@mcp.tool()
def import_google_tasks(list_id: str = "@default", task_ids: list[str] | None = None, limit: int = 10) -> list[dict]:
    """Put open Google Tasks onto the dashboard as linked tasks.

    task_ids: specific Google task ids to import; if omitted, imports up to `limit`
    open tasks from the list (skipping ones already on the dashboard).
    """
    remote = [t for t in gtasks.list_tasks(list_id) if t.get("status") != "completed"]
    if task_ids:
        wanted = set(task_ids)
        remote = [t for t in remote if t["id"] in wanted]
    list_title = _list_title(list_id)
    added = []
    with store.transaction() as st:
        linked = {t["google"]["task_id"] for t in st["tasks"] if t.get("google")}
        for r in remote:
            if len(added) >= limit and not task_ids:
                break
            if r["id"] in linked or not r.get("title"):
                continue
            task = store.make_task(
                r["title"], r.get("notes", ""),
                {"list_id": list_id, "task_id": r["id"], "list_title": list_title},
            )
            st["tasks"].append(task)
            added.append(_public(task))
    return added


@mcp.tool()
def sync_now() -> dict:
    """Push pending dashboard changes to Google and pull changes made in Google."""
    gtasks.retry_errors()
    pushed = gtasks.push_pending()
    pulled = gtasks.pull_remote()
    return {"pushed": pushed, "pulled_changes": pulled}


@mcp.tool()
def refresh_today() -> dict:
    """Re-fill the dashboard with today's work now (the dashboard also does this every 5 min).

    Adds today's "Study: ..." calendar blocks (in time order) and open Google Tasks due
    today/tomorrow/overdue. A block matching a Google task (same course code + shared
    keyword) is linked to it, so checking it off completes the Google task. Items the
    user removed are not re-added. Call this after creating new Study blocks.
    """
    added = gtasks.autofill_today()
    return {"added": added, "tasks": [_public(t) for t in store.load()["tasks"]]}


# --------------------------------------------------------------- focus / timer

@mcp.tool()
def set_focus(text: str) -> str:
    """Set the one-line focus note shown under the clock (empty string clears it)."""
    with store.transaction() as st:
        st["focus"] = text.strip()
    return "ok"


@mcp.tool()
def start_timer(minutes: int = 25, label: str = "") -> dict:
    """Start a focus countdown on the dashboard (e.g. a 25-minute pomodoro)."""
    with store.transaction() as st:
        return dict(store.timer_action(st, "start", minutes, label))


@mcp.tool()
def stop_timer() -> str:
    """Stop and reset the dashboard focus timer."""
    with store.transaction() as st:
        store.timer_action(st, "reset")
    return "stopped"


@mcp.tool()
def stopwatch(action: str) -> dict:
    """Control the dashboard stopwatch (counts total study time). action: start | pause | reset."""
    if action not in ("start", "pause", "reset"):
        raise ValueError("action must be start, pause or reset")
    with store.transaction() as st:
        sw = store.stopwatch_action(st, action)
        return {"running": bool(sw["started_at"]), "minutes": int(store.stopwatch_elapsed(sw) // 60)}


@mcp.tool()
def get_dashboard_state() -> dict:
    """Everything currently shown on the dashboard: focus note, timer, stopwatch, tasks."""
    st = store.load()
    timer = dict(st["timer"])
    if timer.get("ends_at"):
        timer["seconds_left"] = max(0, int(timer["ends_at"] - time.time()))
    sw = st["stopwatch"]
    cur = store.current_task(st)
    return {
        "focus": st["focus"],
        "current_task": _public(cur) if cur else None,
        "timer": timer,
        "stopwatch": {"running": bool(sw.get("started_at")), "minutes": int(store.stopwatch_elapsed(sw) // 60)},
        "tasks": [_public(t) for t in st["tasks"]],
    }


if __name__ == "__main__":
    mcp.run()
