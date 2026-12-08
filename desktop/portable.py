"""Study Dashboard as one portable .exe: server and window together.

Built by build_portable.py, which also appends a zip to the end of the exe with
the clips, sounds and ffmpeg. Clips and sounds are played straight from there.
All data goes in "Study Dashboard Data", next to the exe.

    "Study Dashboard Portable.exe"          the dashboard
    "Study Dashboard Portable.exe" --mcp    MCP server for AI assistants (stdio)
"""

import ctypes
import hashlib
import mimetypes
import os
import socket
import sys
import threading
import time
import zipfile
from pathlib import Path

TITLE = "Study Dashboard Portable"
EXE = Path(sys.executable).resolve()
PORTS = range(8790, 8800)  # the first one free; a steady port keeps saved volumes
CHUNK = 256 * 1024


def alert(text: str) -> None:
    ctypes.windll.user32.MessageBoxW(None, text, "Study Dashboard", 0x30)


def data_folder() -> Path:
    for p in (EXE.parent / "Study Dashboard Data", Path(os.environ["LOCALAPPDATA"]) / "Study Dashboard Portable"):
        try:
            p.mkdir(parents=True, exist_ok=True)
            test = p / f".write-test-{os.getpid()}"
            test.write_text("")
            test.unlink()
            return p
        except OSError:
            continue  # e.g. a read-only drive
    raise SystemExit("No writable folder for data.")


def documents() -> str:
    buf = ctypes.create_unicode_buffer(260)
    ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, buf)
    return buf.value or str(Path.home())


class Payload:
    """The zip at the end of the exe. Clips and sounds are stored uncompressed in it."""

    def __init__(self):
        self.where = {}
        with zipfile.ZipFile(EXE) as z, open(EXE, "rb") as f:
            for i in z.infolist():
                f.seek(i.header_offset)
                h = f.read(30)
                start = i.header_offset + 30 + int.from_bytes(h[26:28], "little") + int.from_bytes(h[28:30], "little")
                self.where[i.filename] = (start, i.file_size, i.compress_type == zipfile.ZIP_STORED)

    def respond(self, name: str):
        from flask import Response, abort, request

        start, size, stored = self.where.get(name, (0, 0, False))
        if not stored:
            abort(404)
        a, b, status = 0, size, 200
        r = request.range
        if r and r.units == "bytes" and len(r.ranges) == 1:
            got = r.range_for_length(size)
            if got is None:
                return Response(status=416, headers={"Content-Range": f"bytes */{size}"})
            (a, b), status = got, 206

        def read():
            with open(EXE, "rb") as f:
                f.seek(start + a)
                left = b - a
                while left > 0:
                    data = f.read(min(CHUNK, left))
                    if not data:
                        return
                    left -= len(data)
                    yield data

        headers = {"Content-Length": str(b - a), "Accept-Ranges": "bytes", "Cache-Control": "public, max-age=86400"}
        if status == 206:
            headers["Content-Range"] = f"bytes {a}-{b - 1}/{size}"
        kind = mimetypes.guess_type(name)[0] or "application/octet-stream"
        return Response(read(), status=status, headers=headers, mimetype=kind)

    def unpack_ffmpeg(self, data: Path) -> None:
        out = data / "ffmpeg.exe"
        size = self.where["ffmpeg.exe"][1]
        if not out.exists() or out.stat().st_size != size:
            tmp = out.with_suffix(".tmp")
            with zipfile.ZipFile(EXE) as z, z.open("ffmpeg.exe") as src, open(tmp, "wb") as dst:
                while block := src.read(1 << 20):
                    dst.write(block)
            os.replace(tmp, out)


def in_use(port: int) -> bool:
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


def start_server(data: Path) -> str:
    import server

    payload = Payload()
    server.media_source = payload.respond
    threading.Thread(target=payload.unpack_ffmpeg, args=(data,), daemon=True).start()
    port = next((p for p in PORTS if not in_use(p)), None)
    if port is None:
        raise OSError("no free port")
    server.ALLOWED_HOSTS.update({f"127.0.0.1:{port}", f"localhost:{port}"})
    threading.Thread(target=server.sync_loop, daemon=True).start()
    threading.Thread(target=server.app.run, daemon=True,
                     kwargs={"host": "127.0.0.1", "port": port, "threaded": True, "use_reloader": False}).start()
    for _ in range(100):
        if in_use(port):
            return f"http://127.0.0.1:{port}/"
        time.sleep(0.1)
    raise OSError("the server didn't start")


def dark_titlebar() -> None:
    hwnd = ctypes.windll.user32.FindWindowW(None, TITLE)
    on = ctypes.c_int(1)
    ctypes.windll.dwmapi.DwmSetWindowAttribute(ctypes.c_void_p(hwnd), 20, ctypes.byref(on), 4)


def webview2_installed() -> bool:
    import winreg

    key = r"Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
    places = ((winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node"), (winreg.HKEY_LOCAL_MACHINE, "SOFTWARE"),
              (winreg.HKEY_CURRENT_USER, "Software"))
    for root, base in places:
        try:
            with winreg.OpenKey(root, rf"{base}\{key}") as k:
                if winreg.QueryValueEx(k, "pv")[0] not in ("", "0.0.0.0"):
                    return True
        except OSError:
            pass
    return False


class Api:
    """What the page can call (window.pywebview.api)."""

    def toggle_fullscreen(self):
        import webview

        webview.windows[0].toggle_fullscreen()


def run_window(data: Path) -> None:
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    name = "StudyDashboardPortable-" + hashlib.sha1(str(data).lower().encode()).hexdigest()[:12]
    mutex = k32.CreateMutexW(None, False, name)  # noqa: F841 - held until exit
    if ctypes.get_last_error() == 183:  # already open: bring it forward
        user32 = ctypes.windll.user32
        hwnd = user32.FindWindowW(None, TITLE)
        if hwnd:
            if user32.IsIconic(hwnd):
                user32.ShowWindow(hwnd, 9)
            user32.SetForegroundWindow(hwnd)
        return

    sys.stdout = sys.stderr = open(data / "app.log", "w", encoding="utf-8", errors="replace", buffering=1)
    import logging

    logging.getLogger("werkzeug").setLevel(logging.WARNING)  # don't log every request
    if not webview2_installed():
        alert("Study Dashboard needs Microsoft Edge WebView2, which isn't on this computer.\n\n"
              "Get it free from Microsoft, then open Study Dashboard again:\nhttps://go.microsoft.com/fwlink/p/?LinkId=2124703")
        return
    try:
        url = start_server(data)
    except Exception:
        import traceback

        traceback.print_exc()
        alert(f"Study Dashboard couldn't start.\n\nDetails are in:\n{data / 'app.log'}")
        return

    import webview

    window = webview.create_window(TITLE, url, js_api=Api(), width=1400, height=860, min_size=(480, 600),
                                   maximized=True, background_color="#0b0d12", text_select=True)
    window.events.shown += dark_titlebar
    webview.start(gui="edgechromium", private_mode=False, storage_path=str(data / "webview"))


def main() -> None:
    data = data_folder()
    os.environ["STUDY_DASHBOARD_HOME"] = str(data)
    os.environ["STUDY_DASHBOARD_FFMPEG"] = str(data / "ffmpeg.exe")
    os.environ.setdefault("STUDY_DASHBOARD_FILES", documents())
    if "--mcp" in sys.argv:
        import mcp_server

        mcp_server.mcp.run()
    else:
        run_window(data)


if __name__ == "__main__":
    main()
