"""Google Tasks (read/write) + Google Calendar (read-only) access, and
two-way task sync with the dashboard state.

Authentication: run `python setup_google.py` once. It reads an OAuth client
file (credentials.json) and saves a refreshable token next to the dashboard
state (see store.data_dir()). After that, both the dashboard and the MCP
server use the token silently.
"""

from __future__ import annotations

import threading
from pathlib import Path

import store

TASKS_SCOPE = "https://www.googleapis.com/auth/tasks"
CALENDAR_SCOPE = "https://www.googleapis.com/auth/calendar.readonly"
SCOPES = [TASKS_SCOPE, CALENDAR_SCOPE]
PROJECT_DIR = Path(__file__).resolve().parent
TOKEN_PATH = store.data_dir() / "token.json"


class NotAuthorized(RuntimeError):
    pass


def credentials_file() -> Path | None:
    for p in (store.data_dir() / "credentials.json", PROJECT_DIR / "credentials.json"):
        if p.exists():
            return p
    return None


def is_configured() -> bool:
    return TOKEN_PATH.exists()


def _load_creds():
    from google.auth.exceptions import RefreshError
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials

    if not TOKEN_PATH.exists():
        raise NotAuthorized("Google Tasks is not connected yet. Run: python setup_google.py")
    # No scopes argument: keep whatever the token was actually granted, so an
    # older Tasks-only token keeps working for Tasks.
    creds = Credentials.from_authorized_user_file(str(TOKEN_PATH))
    if not creds.valid:
        if creds.expired and creds.refresh_token:
            try:
                creds.refresh(Request())
            except RefreshError as e:
                if "invalid_grant" in str(e):  # expired or revoked: only signing in again helps
                    raise NotAuthorized("Google sign-in expired. Run: python setup_google.py") from e
                raise
            TOKEN_PATH.write_text(creds.to_json(), encoding="utf-8")
        else:
            raise NotAuthorized("Google token is invalid. Run: python setup_google.py")
    return creds


def authorize_interactive(timeout: int | None = None) -> None:
    """Open a browser for the one-time Google consent screen."""
    from google_auth_oauthlib.flow import InstalledAppFlow

    cf = credentials_file()
    if cf is None:
        raise FileNotFoundError(
            "credentials.json not found. Put it in the project folder or in "
            f"{store.data_dir()} (see README.md)."
        )
    flow = InstalledAppFlow.from_client_secrets_file(str(cf), SCOPES)
    creds = flow.run_local_server(port=0, prompt="consent", timeout_seconds=timeout)
    TOKEN_PATH.write_text(creds.to_json(), encoding="utf-8")


# googleapiclient service objects are not thread-safe: one per thread.
_local = threading.local()


def has_scope(scope: str) -> bool:
    import json

    try:
        return scope in json.loads(TOKEN_PATH.read_text(encoding="utf-8")).get("scopes", [])
    except (OSError, ValueError):
        return False


def service(api: str = "tasks", version: str = "v1"):
    from googleapiclient.discovery import build

    creds = _load_creds()
    cache = getattr(_local, "services", None)
    if cache is None or getattr(_local, "creds_token", None) != creds.token:
        cache = _local.services = {}
        _local.creds_token = creds.token
    if api not in cache:
        cache[api] = build(api, version, credentials=creds, cache_discovery=False)
    return cache[api]


# ------------------------------------------------------------------- calendar

def calendar_day(day=None) -> list[dict]:
    """Today's events (local time) across every calendar shown in Google Calendar."""
    from datetime import datetime, time as dtime, timedelta

    if not has_scope(CALENDAR_SCOPE):
        raise NotAuthorized("Calendar access not granted. Run: python setup_google.py")
    tz = datetime.now().astimezone().tzinfo
    day = day or datetime.now(tz).date()
    start = datetime.combine(day, dtime.min, tz)
    end = start + timedelta(days=1)

    cal = service("calendar", "v3")
    calendars, token = [], None
    while True:
        resp = cal.calendarList().list(pageToken=token, minAccessRole="reader").execute()
        calendars += [c for c in resp.get("items", []) if c.get("selected") and not c.get("hidden")]
        token = resp.get("nextPageToken")
        if not token:
            break

    events = []
    for c in calendars:
        resp = cal.events().list(
            calendarId=c["id"], timeMin=start.isoformat(), timeMax=end.isoformat(),
            singleEvents=True, orderBy="startTime", maxResults=100,
        ).execute()
        for e in resp.get("items", []):
            if e.get("status") == "cancelled":
                continue
            me = next((a for a in e.get("attendees", []) if a.get("self")), None)
            if me and me.get("responseStatus") == "declined":
                continue
            all_day = "date" in e.get("start", {})
            events.append({
                "id": e["id"],
                "title": e.get("summary") or "(No title)",
                "start": e["start"].get("dateTime") or e["start"].get("date"),
                "end": e["end"].get("dateTime") or e["end"].get("date"),
                "all_day": all_day,
                "location": e.get("location", ""),
                "calendar": c.get("summaryOverride") or c.get("summary", ""),
                "color": c.get("backgroundColor", "#8ab4f8"),
            })
    events.sort(key=lambda e: (not e["all_day"], e["start"]))
    return events


# ------------------------------------------------------------------ API calls

def list_tasklists() -> list[dict]:
    out, token = [], None
    while True:
        resp = service().tasklists().list(maxResults=100, pageToken=token).execute()
        out += [{"id": l["id"], "title": l["title"]} for l in resp.get("items", [])]
        token = resp.get("nextPageToken")
        if not token:
            return out


def tasklist_title(list_id: str) -> str:
    return service().tasklists().get(tasklist=list_id).execute()["title"]


def list_tasks(list_id: str = "@default", show_completed: bool = False) -> list[dict]:
    out, token = [], None
    while True:
        resp = service().tasks().list(
            tasklist=list_id,
            maxResults=100,
            showCompleted=show_completed,
            showHidden=show_completed,
            pageToken=token,
        ).execute()
        out += resp.get("items", [])
        token = resp.get("nextPageToken")
        if not token:
            return out


def get_task(list_id: str, task_id: str) -> dict:
    return service().tasks().get(tasklist=list_id, task=task_id).execute()


def create_task(list_id: str, title: str, notes: str = "", due: str | None = None) -> dict:
    body = {"title": title}
    if notes:
        body["notes"] = notes
    if due:
        body["due"] = due
    return service().tasks().insert(tasklist=list_id, body=body).execute()


def set_completed(list_id: str, task_id: str, done: bool) -> dict:
    body = {"status": "completed"} if done else {"status": "needsAction", "completed": None}
    return service().tasks().patch(tasklist=list_id, task=task_id, body=body).execute()


def summarize(t: dict) -> dict:
    return {
        "id": t["id"],
        "title": t.get("title", ""),
        "status": t.get("status"),
        "due": t.get("due"),
        "notes": t.get("notes", ""),
        "parent": t.get("parent"),
    }


# ----------------------------------------------------------------------- sync

def _is_not_found(err: Exception) -> bool:
    status = getattr(getattr(err, "resp", None), "status", None)
    return status in (404, 410)


def push_pending() -> int:
    """Send local completion changes to Google. Returns number pushed."""
    state = store.load()
    pending = [
        (t["id"], t["google"]["list_id"], t["google"]["task_id"], t["done"])
        for t in state["tasks"]
        if t.get("google") and t.get("sync") == "pending"
    ]
    results = []
    for local_id, list_id, task_id, done in pending:
        try:
            set_completed(list_id, task_id, done)
            results.append((local_id, done, None))
        except NotAuthorized as e:
            results.append((local_id, done, str(e)))
        except Exception as e:  # network / API error
            msg = "Linked Google task no longer exists" if _is_not_found(e) else str(e)[:200]
            results.append((local_id, done, msg))

    if results:
        with store.transaction() as st:
            for local_id, pushed_done, error in results:
                t = store.find_task(st, local_id)
                # Skip if the user toggled it again while we were pushing.
                if t is None or t["done"] != pushed_done or t.get("sync") != "pending":
                    continue
                if error:
                    t["sync"] = "error"
                    t["sync_error"] = error
                else:
                    t["sync"] = "ok"
                    t["sync_error"] = None
    return sum(1 for r in results if r[2] is None)


def retry_errors() -> None:
    """Move failed pushes back to pending so the next push retries them."""
    with store.transaction() as st:
        for t in st["tasks"]:
            if t.get("google") and t.get("sync") == "error":
                t["sync"] = "pending"


def pull_remote() -> int:
    """Pull status/title changes made in Google (phone, Gmail, etc.)."""
    state = store.load()
    by_list: dict[str, list[str]] = {}
    for t in state["tasks"]:
        g = t.get("google")
        if g and t.get("sync") == "ok":
            by_list.setdefault(g["list_id"], []).append(g["task_id"])
    if not by_list:
        return 0

    remote: dict[str, dict | None] = {}
    for list_id, ids in by_list.items():
        items = {t["id"]: t for t in list_tasks(list_id, show_completed=True)}
        for task_id in ids:
            if task_id in items:
                remote[task_id] = items[task_id]
            else:
                try:
                    remote[task_id] = get_task(list_id, task_id)
                except Exception as e:
                    if _is_not_found(e):
                        remote[task_id] = None
                    else:
                        raise

    changed = 0
    with store.transaction() as st:
        for t in st["tasks"]:
            g = t.get("google")
            if not g or t.get("sync") != "ok" or g["task_id"] not in remote:
                continue
            r = remote[g["task_id"]]
            if r is None or r.get("deleted"):
                t["sync"] = "error"
                t["sync_error"] = "Linked Google task was deleted"
                changed += 1
                continue
            remote_done = r.get("status") == "completed"
            if remote_done != t["done"]:
                t["done"] = remote_done
                t["completed_at"] = r.get("completed") if remote_done else None
                changed += 1
            # Tasks that came from a calendar study block keep the block's wording.
            if r.get("title") and r["title"] != t["title"] and not t.get("source"):
                t["title"] = r["title"]
                changed += 1
    return changed


# -------------------------------------------------------------- today autofill
#
# Fills the dashboard with today's work:
#   * calendar events titled "Study: ..." today, in time order
#   * open Google Tasks due today, tomorrow, or overdue (all lists)
# A study block that matches a Google task (same course code + a shared keyword)
# becomes ONE item linked to that task, so checking it off completes it in Google.

import re as _re

STUDY_PREFIX = _re.compile(r"^\s*study\s*[:\-–]\s*", _re.I)
_SUBJECT = _re.compile(r"(?<![A-Za-z])([A-Z]{4})(?=[_\s:\-)]|$)")
_STOP = {
    "the", "and", "for", "with", "due", "week", "submission", "assignment", "class",
    "studio", "pre", "post", "zoom", "todo", "task", "work", "missing", "timed",
}


def _subjects(text: str) -> set[str]:
    return set(_SUBJECT.findall(text))


def _words(text: str) -> set[str]:
    return {
        w for w in _re.findall(r"[a-z]+", text.lower())
        if len(w) >= 3 and w not in _STOP
    }


def match_score(block_title: str, task_title: str) -> int:
    """>0 when a study block and a Google task look like the same piece of work."""
    if not (_subjects(block_title) & _subjects(task_title)):
        return 0
    return len(_words(block_title) & _words(task_title))


def _local_dates():
    from datetime import datetime, timedelta

    today = datetime.now().astimezone().date()
    return today, today + timedelta(days=1)


def plan_today(events: list[dict], open_tasks: list[tuple[dict, dict]]) -> list[dict]:
    """Pure planning step (no I/O), so it can be tested.

    events: calendar_day() output. open_tasks: [(tasklist, google_task)].
    Returns desired items: {"key", "title", "google"|None, "source"|None, "due"}.
    """
    today, tomorrow = _local_dates()
    blocks = [
        e for e in events
        if not e["all_day"] and STUDY_PREFIX.match(e["title"])
    ]
    blocks.sort(key=lambda e: e["start"])

    due_soon = []
    for tl, t in open_tasks:
        due = (t.get("due") or "")[:10]
        if due and due <= tomorrow.isoformat() and t.get("title"):
            due_soon.append((tl, t, due))
    due_soon.sort(key=lambda x: x[2])

    items, used = [], set()
    for b in blocks:
        title = STUDY_PREFIX.sub("", b["title"]).strip() or b["title"]
        best, best_score = None, 0
        for tl, t, due in due_soon:
            if t["id"] in used:
                continue
            s = match_score(title, t["title"])
            if s > best_score:
                best, best_score = (tl, t, due), s
        google = None
        if best:
            tl, t, _ = best
            used.add(t["id"])
            google = {"list_id": tl["id"], "task_id": t["id"], "list_title": tl["title"]}
        items.append({
            "key": f"cal:{b['id']}:{today.isoformat()}",
            "title": title,
            "google": google,
            "source": {"kind": "calendar", "start": b["start"], "end": b["end"]},
            "due": None,
        })

    for tl, t, due in due_soon:
        if t["id"] in used:
            continue
        items.append({
            "key": f"gt:{t['id']}",
            "title": t["title"],
            "google": {"list_id": tl["id"], "task_id": t["id"], "list_title": tl["title"]},
            "source": None,
            "due": due,
        })
    return items


def apply_plan(state: dict, items: list[dict]) -> int:
    """Add planned items that aren't on the dashboard yet. Mutates state."""
    from datetime import timedelta

    today_d = _local_dates()[0]
    today = today_d.isoformat()
    dismissed = state.setdefault("dismissed", {})
    # forget dismissals after a few days so the dict doesn't grow forever
    cutoff = (today_d - timedelta(days=3)).isoformat()
    for k, d in list(dismissed.items()):
        if d < cutoff:
            del dismissed[k]
    # yesterday's finished auto items go away; unfinished ones stay as leftovers
    state["tasks"] = [
        t for t in state["tasks"]
        if not (t.get("auto_key") and t["done"] and (t.get("auto_date") or today) < today)
    ]

    keys = {t.get("auto_key") for t in state["tasks"]}
    linked = {t["google"]["task_id"] for t in state["tasks"] if t.get("google")}
    added = 0
    for it in items:
        if it["key"] in keys or it["key"] in dismissed:
            continue
        if it["google"] and it["google"]["task_id"] in linked:
            continue
        task = store.make_task(it["title"], google=it["google"])
        task["auto_key"] = it["key"]
        task["auto_date"] = today
        if it["source"]:
            task["source"] = it["source"]
        if it["due"]:
            task["due"] = it["due"]
        state["tasks"].append(task)
        keys.add(it["key"])
        if it["google"]:
            linked.add(it["google"]["task_id"])
        added += 1
    return added


def autofill_today() -> int:
    """Fetch calendar + Google Tasks and add today's items. Returns number added."""
    events = calendar_day() if has_scope(CALENDAR_SCOPE) else []
    open_tasks = [(tl, t) for tl in list_tasklists() for t in list_tasks(tl["id"])]
    items = plan_today(events, open_tasks)
    with store.transaction() as st:
        return apply_plan(st, items)
