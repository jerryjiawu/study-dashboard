"""One-time Google connection (Tasks + read-only Calendar).

    python setup_google.py                      # sign in (opens a browser)
    python setup_google.py --from "<folder>"    # reuse another project's OAuth client
                                                # (GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET
                                                # in its .env) and its google_token.json

Secrets are written to the dashboard's data folder (store.data_dir()), which is
outside OneDrive. Nothing secret is printed.
"""

import argparse
import json
import shutil
import sys
from pathlib import Path

import gtasks
import store


def read_env(path: Path) -> dict:
    out = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        out[k.strip()] = v.strip().strip('"').strip("'")
    return out


def import_from(folder: Path) -> int:
    env_path = folder / ".env"
    if not env_path.exists():
        print(f"No .env found in {folder}")
        return 1
    env = read_env(env_path)
    cid, secret = env.get("GOOGLE_CLIENT_ID"), env.get("GOOGLE_CLIENT_SECRET")
    if not cid or not secret:
        print(f"{env_path} has no GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET")
        return 1

    creds_path = store.data_dir() / "credentials.json"
    creds_path.write_text(json.dumps({"installed": {
        "client_id": cid,
        "client_secret": secret,
        "auth_uri": "https://accounts.google.com/o/oauth2/auth",
        "token_uri": "https://oauth2.googleapis.com/token",
        "redirect_uris": ["http://localhost"],
    }}, indent=2), encoding="utf-8")
    print(f"OAuth client imported -> {creds_path}")

    src_token = folder / "google_token.json"
    if gtasks.TOKEN_PATH.exists():
        print(f"Kept the existing dashboard token at {gtasks.TOKEN_PATH}")
    elif src_token.exists():
        tok = json.loads(src_token.read_text(encoding="utf-8"))
        if tok.get("client_id") == cid and gtasks.TASKS_SCOPE in tok.get("scopes", []):
            shutil.copyfile(src_token, gtasks.TOKEN_PATH)  # a copy, so the two apps never fight over one file
            print(f"Google Tasks token copied -> {gtasks.TOKEN_PATH}")
        else:
            print("Found google_token.json but it is for another client or lacks Tasks access; not copied.")

    report()
    return 0


def report() -> None:
    if not gtasks.is_configured():
        print("\nNot signed in yet. Run:  python setup_google.py")
        return
    try:
        lists = gtasks.list_tasklists()
        print(f"\nGoogle Tasks: connected ({len(lists)} list(s): {', '.join(l['title'] for l in lists)})")
    except Exception as e:
        print(f"\nGoogle Tasks: not working yet ({e})")
    if gtasks.has_scope(gtasks.CALENDAR_SCOPE):
        print("Google Calendar: connected")
    else:
        print("Google Calendar: not granted yet. Run  python setup_google.py  once to allow it.")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--from", dest="src", type=Path, help="folder whose .env/google_token.json to reuse")
    ap.add_argument("--status", action="store_true", help="just show what's connected")
    args = ap.parse_args()

    if args.src:
        return import_from(args.src)
    if args.status:
        report()
        return 0

    cf = gtasks.credentials_file()
    if cf is None:
        print("credentials.json not found.\n")
        print("Reuse another project's Google client:  python setup_google.py --from \"<folder>\"\n")
        print("Or make one:")
        print("1. Go to https://console.cloud.google.com/ and create (or pick) a project.")
        print("2. APIs & Services > Library > enable 'Google Tasks API' and 'Google Calendar API'.")
        print("3. APIs & Services > OAuth consent screen: External, add yourself as a test user.")
        print("4. Credentials > Create credentials > OAuth client ID > 'Desktop app'.")
        print("5. Download the JSON, rename it credentials.json, and put it in:")
        print(f"     {gtasks.PROJECT_DIR}")
        print(f"   or {store.data_dir()}")
        return 1

    print(f"Using {cf}")
    print("A browser window will open. Sign in and allow access to Google Tasks and Calendar (read-only).")
    gtasks.authorize_interactive()
    print(f"Token saved to {gtasks.TOKEN_PATH}")
    report()
    return 0


if __name__ == "__main__":
    sys.exit(main())
