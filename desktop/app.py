"""Study Dashboard desktop app: a native window (WebView2) around the local site.

Uses the server that's already running (normally started by MCP Mommy), or
starts one. Built into an .exe by build.py.
"""

import ctypes
import json
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

import webview

TITLE = "Study Dashboard"
HERE = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
try:
    CONFIG = json.loads((HERE / "app_config.json").read_text(encoding="utf-8"))
except FileNotFoundError:  # running from source
    CONFIG = {"project": str(Path(__file__).resolve().parent.parent), "python": sys.executable,
              "data": str(Path.home() / "AppData/Local/StudyDashboard")}
URL = "http://127.0.0.1:8765/"

PAGE = """<body style="margin:0;height:100vh;display:grid;place-items:center;background:#0b0d12;
color:#c9ccd3;font:16px 'Segoe UI',sans-serif;text-align:center"><div>%s</div></body>"""


def server_up() -> bool:
    try:
        with urllib.request.urlopen(URL + "api/state", timeout=2) as r:
            return "stopwatch" in json.load(r)
    except (OSError, ValueError):
        return False


def start_server() -> None:
    # Left running after the window closes, so Google sync and the browser keep working.
    flags = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
    log = open(Path(CONFIG["data"]) / "server.log", "w", encoding="utf-8")
    subprocess.Popen(
        [CONFIG["python"], "-u", str(Path(CONFIG["project"]) / "server.py"), "--no-browser"],
        cwd=CONFIG["project"], stdin=subprocess.DEVNULL, stdout=log, stderr=log, creationflags=flags,
    )


def connect(window) -> None:
    try:
        if not server_up():
            start_server()
            deadline = time.time() + 45
            while not server_up():
                if time.time() > deadline:
                    raise TimeoutError
                time.sleep(0.5)
        window.load_url(URL)
    except Exception:
        window.load_html(PAGE % ("Couldn't start the dashboard server.<br><br>Details are in<br>"
                                 + str(Path(CONFIG["data"]) / "server.log")))


def dark_titlebar() -> None:
    hwnd = ctypes.windll.user32.FindWindowW(None, TITLE)
    on = ctypes.c_int(1)
    ctypes.windll.dwmapi.DwmSetWindowAttribute(ctypes.c_void_p(hwnd), 20, ctypes.byref(on), 4)


class Api:
    """What the page can call (window.pywebview.api)."""

    def toggle_fullscreen(self):
        webview.windows[0].toggle_fullscreen()


def main() -> None:
    # One window only: a second launch brings the first one forward.
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    mutex = k32.CreateMutexW(None, False, "StudyDashboardDesktop")  # noqa: F841 - held until exit
    if ctypes.get_last_error() == 183:
        user32 = ctypes.windll.user32
        hwnd = user32.FindWindowW(None, TITLE)
        if hwnd:
            if user32.IsIconic(hwnd):
                user32.ShowWindow(hwnd, 9)
            user32.SetForegroundWindow(hwnd)
        return

    window = webview.create_window(
        TITLE, html=PAGE % "Opening your dashboard…", js_api=Api(), width=1400, height=860,
        min_size=(480, 600), maximized=True, background_color="#0b0d12", text_select=True,
    )
    window.events.shown += dark_titlebar
    webview.start(lambda: threading.Thread(target=connect, args=(window,), daemon=True).start(),
                  gui="edgechromium", private_mode=False, storage_path=str(Path(CONFIG["data"]) / "webview"))


if __name__ == "__main__":
    main()
