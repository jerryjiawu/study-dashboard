"""One-time Google Tasks connection. Run:  python setup_google.py"""

import sys

import gtasks
import store


def main() -> int:
    cf = gtasks.credentials_file()
    if cf is None:
        print("credentials.json not found.\n")
        print("1. Go to https://console.cloud.google.com/ and create (or pick) a project.")
        print("2. APIs & Services > Library > enable 'Google Tasks API'.")
        print("3. APIs & Services > OAuth consent screen: External, add yourself as a test user.")
        print("4. Credentials > Create credentials > OAuth client ID > 'Desktop app'.")
        print("5. Download the JSON, rename it credentials.json, and put it in:")
        print(f"     {gtasks.PROJECT_DIR}")
        print(f"   or {store.data_dir()}")
        print("\nThen run this script again.")
        return 1

    print(f"Using {cf}")
    print("A browser window will open. Sign in and allow access to Google Tasks.")
    gtasks.authorize_interactive()
    lists = gtasks.list_tasklists()
    print(f"\nConnected. Token saved to {gtasks.TOKEN_PATH}")
    print("Your task lists:")
    for l in lists:
        print(f"  - {l['title']}  ({l['id']})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
