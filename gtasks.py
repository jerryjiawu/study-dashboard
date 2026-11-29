"""Google Tasks access + two-way sync with the dashboard state.

Authentication: run `python setup_google.py` once. It reads an OAuth client
file (credentials.json) and saves a refreshable token next to the dashboard
state (see store.data_dir()). After that, both the dashboard and the MCP
server use the token silently.
"""

from __future__ import annotations

import threading
from pathlib import Path

import store

SCOPES = ["https://www.googleapis.com/auth/tasks"]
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
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials

    if not TOKEN_PATH.exists():
        raise NotAuthorized("Google Tasks is not connected yet. Run: python setup_google.py")
    creds = Credentials.from_authorized_user_file(str(TOKEN_PATH), SCOPES)
    if not creds.valid:
        if creds.expired and creds.refresh_token:
            creds.refresh(Request())
            TOKEN_PATH.write_text(creds.to_json(), encoding="utf-8")
        else:
            raise NotAuthorized("Google token is invalid. Run: python setup_google.py")
    return creds


def authorize_interactive() -> None:
    """Open a browser for the one-time Google consent screen."""
    from google_auth_oauthlib.flow import InstalledAppFlow

    cf = credentials_file()
    if cf is None:
        raise FileNotFoundError(
            "credentials.json not found. Put it in the project folder or in "
            f"{store.data_dir()} (see README.md)."
        )
    flow = InstalledAppFlow.from_client_secrets_file(str(cf), SCOPES)
    creds = flow.run_local_server(port=0, prompt="consent")
    TOKEN_PATH.write_text(creds.to_json(), encoding="utf-8")


# googleapiclient service objects are not thread-safe: one per thread.
_local = threading.local()


def service():
    from googleapiclient.discovery import build

    creds = _load_creds()
    svc = getattr(_local, "svc", None)
    if svc is None or getattr(_local, "creds_token", None) != creds.token:
        svc = build("tasks", "v1", credentials=creds, cache_discovery=False)
        _local.svc = svc
        _local.creds_token = creds.token
    return svc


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
            if r.get("title") and r["title"] != t["title"]:
                t["title"] = r["title"]
                changed += 1
    return changed
