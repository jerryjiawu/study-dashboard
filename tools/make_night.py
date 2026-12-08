"""Makes the moonlit night clips from the daytime ones (needs ffmpeg).

    python tools/make_night.py

The recorded night clips were almost black and too compressed to brighten. After
rerunning this, raise CLIPS in web/app.js and web/checklist.js (browsers cache clips).
"""
import os
import subprocess
from pathlib import Path

W = Path(__file__).resolve().parent.parent / "wallpapers"
GRADE = ("colorchannelmixer=rr=.22:rg=.16:rb=.07:gr=.09:gg=.32:gb=.12:br=.10:bg=.26:bb=.42,"
         "eq=eval=frame:contrast='1.08+0.22*{r}':brightness='0.02+0.05*{r}':gamma='1+0.45*{r}':saturation='1+0.1*{r}',"
         "noise=c0s=2:c0f=t,format=yuv420p")
# Rain fog swallows the scenery, so rain gets extra brightness: r is 1 in rain, 0 when clear.
for src, dst, r in [("day", "night", "0"), ("day_rain", "night_rain", "1"),
                    ("day_to_rain", "night_to_rain", "min(t/10,1)"), ("rain_to_day", "rain_to_night", "max(1-t/8,0)")]:
    tmp = W / f"{dst}.tmp.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(W / f"{src}.mp4"), "-an", "-vf", GRADE.replace("{r}", r), "-c:v", "libx264", "-preset", "medium",
                    "-crf", "21", "-maxrate", "8M", "-bufsize", "16M", "-x264-params", "aq-mode=3", "-movflags", "+faststart", str(tmp)], check=True)
    os.replace(tmp, W / f"{dst}.mp4")
    print(dst, (W / f"{dst}.mp4").stat().st_size // 1_000_000, "MB", flush=True)
