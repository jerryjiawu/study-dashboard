"""Live audio from Lofi Girl's YouTube streams, via yt-dlp and ffmpeg.

yt-dlp finds which stations are live and their audio-only address; ffmpeg turns
that into one continuous AAC stream the browser can play. No video is fetched.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import threading
import time

CHANNEL = "https://www.youtube.com/@LofiGirl/streams"
STATIONS_TTL = 3600
URL_TTL = 1800
MAX_STREAMS = 4
CHUNK = 4096

_lock = threading.Lock()
_stations: dict = {"at": float("-inf"), "list": []}
_urls: dict[str, tuple[float, str]] = {}
_slots = threading.BoundedSemaphore(MAX_STREAMS)


class Unavailable(RuntimeError):
    pass


def _extract(url: str, **opts) -> dict:
    try:
        import yt_dlp
    except ImportError as e:
        raise Unavailable("yt-dlp isn't installed. Run: pip install -r requirements.txt") from e
    base = {"quiet": True, "no_warnings": True, "noprogress": True, "skip_download": True,
            "socket_timeout": 15, "js_runtimes": {"deno": {}, "node": {}}}
    try:
        with yt_dlp.YoutubeDL({**base, **opts}) as y:
            return y.extract_info(url, download=False) or {}
    except Exception as e:
        raise Unavailable(f"YouTube lookup failed: {e}") from e


def _rank(title: str) -> int:
    t = title.lower()
    return 0 if "hip hop" in t and "study" in t else 1  # the classic station first


def stations() -> list[dict]:
    """Live stations, the classic "beats to relax/study to" first."""
    with _lock:
        if _stations["list"] and time.monotonic() - _stations["at"] < STATIONS_TTL:
            return _stations["list"]
        try:
            info = _extract(CHANNEL, extract_flat=True, playlistend=30)
            found = [{"id": e["id"], "title": " ".join((e.get("title") or "").split())}
                     for e in info.get("entries") or [] if e and e.get("live_status") == "is_live"]
            if not found:
                raise Unavailable("No Lofi Girl stations are live right now.")
            _stations.update(at=time.monotonic(), list=sorted(found, key=lambda s: _rank(s["title"])))
        except Unavailable:
            if not _stations["list"]:
                raise
        return _stations["list"]


def _audio_url(station: str) -> str:
    hit = _urls.get(station)
    if hit and time.monotonic() - hit[0] < URL_TTL:
        return hit[1]
    info = _extract(f"https://www.youtube.com/watch?v={station}", format="234/bestaudio/233/91/worst")
    url = info.get("url")
    if not url:
        raise Unavailable("That station has no audio right now.")
    _urls[station] = (time.monotonic(), url)
    return url


def _ffmpeg() -> str:
    found = os.environ.get("STUDY_DASHBOARD_FFMPEG")  # set by the portable exe
    if not found or not os.path.exists(found):
        found = shutil.which("ffmpeg")
    if not found:
        p = os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\WinGet\Links\ffmpeg.exe")
        found = p if os.path.exists(p) else None
    if not found:
        raise Unavailable("ffmpeg isn't installed. Run: winget install Gyan.FFmpeg")
    return found


def open_stream(station: str):
    """Generator of AAC bytes. Raises Unavailable if it can't start."""
    live = stations()
    if station not in {s["id"] for s in live}:
        station = live[0]["id"]
    exe, url = _ffmpeg(), _audio_url(station)
    if not _slots.acquire(blocking=False):
        raise Unavailable("Too many streams open.")
    proc = None
    try:
        proc = subprocess.Popen(
            [exe, "-nostdin", "-loglevel", "error", "-rw_timeout", "15000000", "-i", url, "-vn", "-c:a", "copy", "-f", "adts", "pipe:1"],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        first = proc.stdout.read1(CHUNK)
        if not first:
            raise Unavailable("The stream didn't start.")
    except Exception:
        _urls.pop(station, None)
        if proc:
            proc.kill()
        _slots.release()
        raise
    return _Stream(proc, first, station)


class _Stream:
    """Iterator with close(), which the web server calls when the listener leaves."""

    def __init__(self, proc, first, station):
        self.proc, self.first, self.station = proc, first, station
        self.closed = False

    def __iter__(self):
        return self

    def __next__(self) -> bytes:
        data, self.first = self.first or self.proc.stdout.read1(CHUNK), b""
        if not data:
            _urls.pop(self.station, None)  # the address expired or the stream ended
            raise StopIteration
        return data

    def close(self):
        if self.closed:
            return
        self.closed = True
        try:
            self.proc.kill()
            self.proc.wait(timeout=5)
            self.proc.stdout.close()
        finally:
            _slots.release()

    __del__ = close  # in case the server drops the stream without closing it
