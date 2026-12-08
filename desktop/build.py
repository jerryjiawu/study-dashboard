"""Builds and installs the desktop app, with a Start menu shortcut.

    pip install pywebview pyinstaller pillow pywin32
    python desktop/build.py

Installs to %LOCALAPPDATA%\\StudyDashboard\\app (outside OneDrive). Close the app
first. Only needed again if desktop/ changes or this project folder moves.
"""

import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import win32com.client

HERE = Path(__file__).resolve().parent
DATA = Path(os.environ["LOCALAPPDATA"]) / "StudyDashboard"
WORK = DATA / "build"
WORK.mkdir(parents=True, exist_ok=True)
EXE = DATA / "app" / "Study Dashboard" / "Study Dashboard.exe"

# The server runs on the normal Python install, not on a build-only venv.
python = os.environ.get("STUDY_DASHBOARD_PYTHON") or os.path.join(sys.base_prefix, "python.exe")
config = WORK / "app_config.json"
config.write_text(json.dumps({"project": str(HERE.parent), "python": python, "data": str(DATA)}), encoding="utf-8")

subprocess.run([sys.executable, str(HERE / "make_icon.py")], check=True)
subprocess.run([
    sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--windowed", "--onedir", "--name", "Study Dashboard",
    "--icon", str(HERE / "icon.ico"), "--add-data", f"{config}{os.pathsep}.",
    "--distpath", str(DATA / "app"), "--workpath", str(WORK), "--specpath", str(WORK), str(HERE / "app.py"),
], check=True)

# Windows caches icons by path, so name the file after its contents.
digest = hashlib.sha1((HERE / "icon.ico").read_bytes()).hexdigest()[:8]
icon = DATA / "app" / f"icon-{digest}.ico"
shutil.copyfile(HERE / "icon.ico", icon)

shell = win32com.client.Dispatch("WScript.Shell")
start = Path(shell.SpecialFolders("Programs")) / "Study Dashboard.lnk"
others = [Path(shell.SpecialFolders("Desktop")) / "Study Dashboard.lnk"]
others += (Path(os.environ["APPDATA"]) / "Microsoft/Internet Explorer/Quick Launch/User Pinned/TaskBar").glob("*.lnk")
for path in [start, *others]:
    if path != start and not path.exists():
        continue  # the user removed it
    lnk = shell.CreateShortcut(str(path))
    if path != start and Path(lnk.TargetPath) != EXE:
        continue
    lnk.TargetPath = str(EXE)
    lnk.WorkingDirectory = str(EXE.parent)
    lnk.IconLocation = f"{icon},0"
    lnk.Description = "Study Dashboard"
    lnk.Save()
    print("shortcut:", lnk.FullName)
