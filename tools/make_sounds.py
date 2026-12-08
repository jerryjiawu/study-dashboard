"""Makes the smooth versions of the sounds that the dashboard plays (sounds/smooth).

    pip install numpy      (ffmpeg must be on PATH)
    python tools/make_sounds.py

The originals in sounds/ are left alone.
- Ambient loops: built-in fades cut off, volume evened out, end blended into the start.
- Music: silence trimmed, loud and quiet parts brought closer, all songs equally loud.
"""

import subprocess
from pathlib import Path

import numpy as np

SRC = Path(__file__).resolve().parent.parent / "sounds"
OUT = SRC / "smooth"
SR = 48000
HOP = SR // 20  # 50 ms


def read(path):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-map", "0:a:0", "-f", "f32le", "-ac", "2", "-ar", str(SR), "-"],
                         check=True, capture_output=True).stdout
    return np.frombuffer(raw, np.float32).reshape(-1, 2).astype(np.float64)


def write(name, x, kbps):
    x = x.copy()
    peak = np.abs(x).max()
    if peak > 0.95:
        x *= 0.95 / peak
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ac", "2", "-ar", str(SR), "-i", "-", "-c:a", "libopus", "-b:a", f"{kbps}k", str(OUT / name)],
                   check=True, input=x.astype(np.float32).tobytes())


def levels(x, seconds, wrap=False):
    """Volume over time in dB, one value per HOP, smoothed over about `seconds`."""
    n = len(x) // HOP
    power = (x[:n * HOP] ** 2).reshape(n, -1).mean(axis=1)
    sigma = max(seconds * 20 / 2.5, 0.5)
    r = int(3 * sigma)
    k = np.exp(-0.5 * (np.arange(-r, r + 1) / sigma) ** 2)
    pad = np.pad(power, r, mode="wrap" if wrap else "reflect")
    return 10 * np.log10(np.convolve(pad, k / k.sum(), "valid") + 1e-10)


def apply_db(x, db):
    t = (np.arange(len(db)) + 0.5) * HOP
    return x * (10 ** (np.interp(np.arange(len(x)), t, db) / 20))[:, None]


def even(x, seconds, strength, up, down, wrap=False):
    lv = levels(x, seconds, wrap)
    return apply_db(x, np.clip(strength * (np.median(lv) - lv), -down, up))


def tame_peaks(x, over):
    """Soft-limit short peaks more than `over` dB above the usual level."""
    lv = levels(x, 0.15)
    excess = np.maximum(0, lv - (np.median(lv) + over))
    return apply_db(x, -0.85 * excess)


def set_level(x, target):
    return x * 10 ** ((target - 10 * np.log10((x ** 2).mean())) / 20)


def loop(name, start, end, fade, target):
    x = read(SRC / name)
    x = x[int(start * SR):len(x) - int(end * SR)]
    for seconds in (4, 1.5):
        x = even(x, seconds, 0.85, 12, 18)
    x = tame_peaks(x, 5)
    n = int(fade * SR)
    a = np.linspace(0, np.pi / 2, n)[:, None]
    body, tail = x[:-n], x[-n:]
    body = body.copy()
    body[:n] = body[:n] * np.sin(a) + tail * np.cos(a)  # equal power: no dip at the seam
    write(Path(name).stem + ".ogg", set_level(body, target), 96)


def song(name, target=-20.0):
    x = read(SRC / name)
    lv = levels(x, 0.4)
    loud = np.flatnonzero(lv > lv.max() - 38)
    x = x[max(0, loud[0] * HOP - SR // 4):(loud[-1] + 1) * HOP]
    x = even(x, 10, 0.8, 14, 14)
    x = even(x, 3, 0.5, 6, 8)
    x = set_level(x, target)
    # soft knee on what still sticks out
    k = 0.5
    m = np.abs(x)
    x = np.where(m > k, np.sign(x) * (k + (0.95 - k) * np.tanh((m - k) / (0.95 - k))), x)
    write(Path(name).stem + ".ogg", x, 112)


OUT.mkdir(exist_ok=True)
loop("rainforest.mp3", 3.5, 4, 6, -33)
loop("wind.mp3", 3.5, 4, 6, -29)
loop("rain.wav", 4, 0, 5, -28)
for i in range(1, 8):
    song(f"track{i}.mp3")
