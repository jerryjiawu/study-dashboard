"""Builds "Study Dashboard Portable.exe": one file with everything in it.

    pip install -r requirements.txt pywebview pyinstaller pillow pywin32 imageio-ffmpeg
    python desktop/build_portable.py [output folder]     (ffmpeg must be on PATH)

The output folder defaults to your Downloads folder. None of your own settings,
tasks or Google sign-ins go in: only the files listed here.
"""

import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import imageio_ffmpeg

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
NAME = "Study Dashboard Portable"
OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else Path.home() / "Downloads"
WORK = Path(os.environ["LOCALAPPDATA"]) / "StudyDashboard" / "build-portable"
CLIPS = WORK / "clips"
CLIPS.mkdir(parents=True, exist_ok=True)

# 1. Smaller copies of the biggest clips.
for src in sorted((ROOT / "wallpapers").glob("*.mp4")):
    dst = CLIPS / src.name
    if dst.exists() and dst.stat().st_mtime >= src.stat().st_mtime:
        continue
    if src.stat().st_size < 16_000_000:
        shutil.copy2(src, dst)
        continue
    print("shrinking", src.name, flush=True)
    tmp = CLIPS / f"{src.stem}.tmp"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(src), "-an", "-c:v", "libx264", "-preset", "medium", "-crf", "23",
                    "-maxrate", "7M", "-bufsize", "14M", "-pix_fmt", "yuv420p", "-movflags", "+faststart", "-f", "mp4", str(tmp)], check=True)
    os.replace(tmp, dst)

# 2. The program.
subprocess.run([sys.executable, str(HERE / "make_icon.py")], check=True)
spec = WORK / "portable.spec"
spec.write_text(f"""
from PyInstaller.utils.hooks import collect_all
datas, binaries, hidden = [({str(ROOT / 'web')!r}, 'web'), ({str(ROOT / 'icon.png')!r}, '.')], [], ['server', 'mcp_server']
for pkg in ('yt_dlp', 'yt_dlp_ejs'):
    d, b, h = collect_all(pkg)
    datas += d; binaries += b; hidden += h
a = Analysis([{str(HERE / 'portable.py')!r}], pathex=[{str(ROOT)!r}], datas=datas, binaries=binaries, hiddenimports=hidden,
             excludes=['tkinter', 'numpy', 'PIL', 'imageio_ffmpeg', 'IPython', 'pytest'])
# googleapiclient ships ~90 MB describing every Google service; we use two.
a.datas = [d for d in a.datas if 'discovery_cache' not in d[0] or not d[0].endswith('.json')
           or d[0].endswith(('tasks.v1.json', 'calendar.v3.json'))]
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, a.binaries, a.datas, name={NAME!r}, console=False, upx=False, icon={str(HERE / 'icon.ico')!r})
""", encoding="utf-8")
subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--distpath", str(WORK / "dist"),
                "--workpath", str(WORK / "work"), str(spec)], check=True)

# 3. Clips, sounds and ffmpeg, as a zip on the end of the exe.
exe = WORK / "dist" / f"{NAME}.exe"
with zipfile.ZipFile(exe, "a") as z:
    for f in sorted(CLIPS.glob("*.mp4")):
        z.write(f, f"wallpapers/{f.name}", zipfile.ZIP_STORED)
    for name in ("rain", "rainforest", "wind"):
        z.write(ROOT / f"sounds/smooth/{name}.ogg", f"sounds/smooth/{name}.ogg", zipfile.ZIP_STORED)
    z.write(imageio_ffmpeg.get_ffmpeg_exe(), "ffmpeg.exe", zipfile.ZIP_DEFLATED)

OUT.mkdir(parents=True, exist_ok=True)
final = OUT / exe.name
shutil.copyfile(exe, final)
print(final, final.stat().st_size // 1_000_000, "MB")
