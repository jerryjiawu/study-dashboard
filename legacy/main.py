"""Adaptive Minecraft wallpaper + quiet study dashboard.

Keys
  N        add a task (Enter to save, Esc to cancel)
  Click    check / un-check a task (linked Google Tasks update too)
  C        clear completed tasks from the dashboard
  Space    start / pause the focus timer      R  reset timer
  + / -    change timer length (when idle)
  H        hide / show the task panel         D  dim the background
  M        mute / unmute                      F1 show key hints
  Ctrl+Q   quit
"""

import os
import random
import sys
import threading
import time
from datetime import datetime

os.chdir(os.path.dirname(os.path.abspath(__file__)))

import cv2
import pygame
from pygame.locals import QUIT

import gtasks
import store

WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]

WHITE = (255, 255, 255)
SOFT = (225, 228, 235)
MUTED = (165, 170, 182)
FAINT = (120, 125, 138)
AMBER = (230, 190, 110)
ROSE = (225, 130, 130)
SAGE = (150, 200, 160)

pygame.init()
pygame.display.set_caption("Adaptive Minecraft Wallpaper")
pygame.display.set_icon(pygame.image.load("icon.png"))

info = pygame.display.Info()
width, height = info.current_w, info.current_h - 1
window = pygame.display.set_mode((width, height), pygame.NOFRAME)
clock = pygame.time.Clock()

pygame.font.init()
pygame.mixer.init()

# ------------------------------------------------------------------ fonts/text

_fonts = {}


def font(size, display=True, strike=False):
    key = (size, display, strike)
    if key not in _fonts:
        if display:
            f = pygame.font.Font("Azonix.otf", size)
        else:
            f = pygame.font.SysFont("segoeui,helveticaneue,arial", size)
        f.strikethrough = strike
        _fonts[key] = f
    return _fonts[key]


_text_cache = {}


def render(text, f, color):
    key = (id(f), text, color)
    surf = _text_cache.get(key)
    if surf is None:
        if len(_text_cache) > 600:
            _text_cache.clear()
        surf = f.render(text, True, color)
        _text_cache[key] = surf
    return surf


def blit_shadowed(surf_text, f, color, pos, center=False, alpha=255):
    fg = render(surf_text, f, color)
    sh = render(surf_text, f, (0, 0, 0))
    x, y = pos
    if center:
        x -= fg.get_width() / 2
    sh.set_alpha(int(alpha * 0.45))
    window.blit(sh, (x + 2, y + 2))
    fg.set_alpha(alpha)
    window.blit(fg, (x, y))
    return fg.get_width(), fg.get_height()


def ellipsize(text, f, max_w):
    if f.size(text)[0] <= max_w:
        return text
    while text and f.size(text + "…")[0] > max_w:
        text = text[:-1]
    return text.rstrip() + "…"


# ----------------------------------------------------------------------- audio

volume = 1.0  # 0 when muted
rain_level = 0.0

playlist = [f"sounds/track{i}.mp3" for i in range(1, 8)]
random.shuffle(playlist)
track_index = 0
MUSIC_END = pygame.USEREVENT + 1
pygame.mixer.music.set_endevent(MUSIC_END)

ambient = [pygame.mixer.Sound(p) for p in ("sounds/rainforest.mp3", "sounds/wind.mp3")]
for s in ambient:
    s.play(-1)

rain = pygame.mixer.Sound("sounds/rain.wav")


def apply_volume():
    for s in ambient:
        s.set_volume(0.3 * volume)
    rain.set_volume(rain_level * volume)
    pygame.mixer.music.set_volume(0.1 * volume)


def play_next_track():
    global track_index
    pygame.mixer.music.load(playlist[track_index])
    pygame.mixer.music.play()
    track_index = (track_index + 1) % len(playlist)


def set_rain(level):
    global rain_level
    rain_level = level
    rain.set_volume(level * volume)


# --------------------------------------------------------------------- weather


def time_of_day(hour):
    if 5 <= hour < 12:
        return "Morning", "sunset"
    if 12 <= hour < 17:
        return "Afternoon", "day"
    if 17 <= hour < 20:
        return "Evening", "sunset"
    return "Night", "night"


greeting, time_window = time_of_day(time.localtime().tm_hour)
weather = time_window
run = True


def weather_loop():
    global weather
    while run:
        weather = f"{time_window}_to_rain"
        set_rain(0)
        rain.play(-1)
        for i in range(20):
            set_rain(i / 40)
            time.sleep(0.25)
        time.sleep(8)

        weather = f"{time_window}_rain"
        time.sleep(random.randint(0, 60 * 5))

        weather = f"rain_to_{time_window}"
        for i in range(20):
            set_rain((20 - i) / 40)
            time.sleep(0.25)
        time.sleep(8)
        rain.stop()

        weather = time_window
        time.sleep(random.randint(0, 60 * 5))


# ------------------------------------------------------------------ sync state

state = store.load()
state_mtime = store.mtime()
sync_wake = threading.Event()
sync_status = "off"  # off | ok | syncing | offline | error


def reload_state(force=False):
    global state, state_mtime
    m = store.mtime()
    if force or m != state_mtime:
        state = store.load()
        state_mtime = m


def sync_loop():
    """Push dashboard check-offs to Google immediately; pull Google changes periodically."""
    global sync_status
    last_pull = 0.0
    last_retry = time.time()
    while run:
        sync_wake.wait(timeout=2)
        sync_wake.clear()
        if not gtasks.is_configured():
            sync_status = "off"
            continue
        try:
            now = time.time()
            if now - last_retry > 60:
                gtasks.retry_errors()
                last_retry = now
            if any(t.get("google") and t.get("sync") == "pending" for t in store.load()["tasks"]):
                sync_status = "syncing"
                gtasks.push_pending()
            if now - last_pull > 45:
                gtasks.pull_remote()
                last_pull = now
            sync_status = "ok"
        except gtasks.NotAuthorized:
            sync_status = "error"
        except Exception:
            sync_status = "offline"


def toggle_task(task_id):
    with store.transaction() as st:
        t = store.find_task(st, task_id)
        if t:
            store.set_done(t, not t["done"])
    reload_state(force=True)
    sync_wake.set()


def add_local_task(title):
    if title.strip():
        with store.transaction() as st:
            st["tasks"].append(store.make_task(title))
        reload_state(force=True)


def clear_done():
    with store.transaction() as st:
        st["tasks"] = [t for t in st["tasks"] if not t["done"]]
    reload_state(force=True)


# ----------------------------------------------------------------------- timer

timer_finished_at = None


def timer_seconds_left():
    t = state["timer"]
    if t.get("ends_at"):
        return max(0.0, t["ends_at"] - time.time())
    if t.get("remaining") is not None:
        return t["remaining"]
    return None


def timer_toggle():
    global timer_finished_at
    timer_finished_at = None
    with store.transaction() as st:
        t = st["timer"]
        if t.get("ends_at"):  # pause
            t["remaining"] = max(0.0, t["ends_at"] - time.time())
            t["ends_at"] = None
        elif t.get("remaining") is not None:  # resume
            t["ends_at"] = time.time() + t["remaining"]
            t["remaining"] = None
        else:  # start
            t["ends_at"] = time.time() + t.get("minutes", 25) * 60
    reload_state(force=True)


def timer_reset():
    global timer_finished_at
    timer_finished_at = None
    with store.transaction() as st:
        st["timer"].update({"ends_at": None, "remaining": None, "label": ""})
    reload_state(force=True)


def timer_adjust(delta):
    t = state["timer"]
    if t.get("ends_at") or t.get("remaining") is not None:
        return
    with store.transaction() as st:
        st["timer"]["minutes"] = max(5, min(180, st["timer"].get("minutes", 25) + delta))
    reload_state(force=True)


def timer_check_finished():
    global timer_finished_at
    t = state["timer"]
    if t.get("ends_at") and time.time() >= t["ends_at"]:
        with store.transaction() as st:
            st["timer"].update({"ends_at": None, "remaining": None})
        reload_state(force=True)
        timer_finished_at = time.time()


def fmt_secs(s):
    s = int(round(s))
    h, rem = divmod(s, 3600)
    m, sec = divmod(rem, 60)
    return f"{h}:{m:02d}:{sec:02d}" if h else f"{m:02d}:{sec:02d}"


# ------------------------------------------------------------------- UI pieces

show_panel = True
show_hints = True
hints_until = time.time() + 12
dim_levels = [0, 70, 130]
dim_index = 0
typing = False
draft = ""
hover_id = None
row_hits = []  # (rect, task_id)

_dim_surface = pygame.Surface((width, height))
_dim_surface.fill((0, 0, 0))
_panel_cache = {}


def panel_surface(w, h):
    key = (w, h)
    if key not in _panel_cache:
        s = pygame.Surface((w, h), pygame.SRCALPHA)
        pygame.draw.rect(s, (8, 10, 16, 120), s.get_rect(), border_radius=16)
        pygame.draw.rect(s, (255, 255, 255, 22), s.get_rect(), width=1, border_radius=16)
        _panel_cache.clear()
        _panel_cache[key] = s
    return _panel_cache[key]


def draw_checkbox(cx, cy, done, hovered):
    color = (*SOFT, 255) if hovered else (*MUTED, 255)
    if done:
        pygame.draw.circle(window, SAGE, (cx, cy), 9)
        pygame.draw.lines(window, (20, 30, 24), False, [(cx - 4, cy), (cx - 1, cy + 3), (cx + 4, cy - 3)], 2)
    else:
        pygame.draw.circle(window, color, (cx, cy), 9, width=2)


def sync_dot(task):
    if not task.get("google"):
        return None
    return {"pending": AMBER, "error": ROSE}.get(task.get("sync"), FAINT)


def draw_panel():
    global row_hits
    row_hits = []
    tasks = state["tasks"]
    open_tasks = [t for t in tasks if not t["done"]]
    done_tasks = [t for t in tasks if t["done"]]
    ordered = open_tasks + done_tasks

    pad, row_h, pw = 22, 38, min(400, int(width * 0.24))
    max_rows = max(3, (height - 260) // row_h)
    visible = ordered[:max_rows]
    hidden_count = len(ordered) - len(visible)

    rows = len(visible) + (1 if hidden_count else 0) + (1 if typing else 0)
    if not tasks and not typing:
        rows = 1
    ph = pad * 2 + 34 + rows * row_h + 26
    px, py = 44, 60
    window.blit(panel_surface(pw, ph), (px, py))

    # header
    title_f = font(15)
    window.blit(render("TASKS", title_f, SOFT), (px + pad, py + pad))
    if tasks:
        count = render(f"{len(done_tasks)}/{len(tasks)}", font(14, display=False), MUTED)
        window.blit(count, (px + pad + 80, py + pad - 1))
    status_text = {"ok": "google tasks", "syncing": "syncing…", "offline": "offline", "error": "google: sign in", "off": ""}[sync_status]
    if status_text:
        sc = {"ok": FAINT, "syncing": AMBER, "offline": ROSE, "error": ROSE}.get(sync_status, FAINT)
        s = render(status_text, font(13, display=False), sc)
        window.blit(s, (px + pw - pad - s.get_width(), py + pad))

    y = py + pad + 34
    body_f = font(17, display=False)
    done_f = font(17, display=False, strike=True)
    hover_task = None

    if not tasks and not typing:
        window.blit(render("Nothing here. Press N or ask your AI.", body_f, FAINT), (px + pad, y + 8))
        y += row_h

    for t in visible:
        rect = pygame.Rect(px + 8, y, pw - 16, row_h)
        hovered = t["id"] == hover_id
        if hovered:
            hover_task = t
            hl = pygame.Surface(rect.size, pygame.SRCALPHA)
            pygame.draw.rect(hl, (255, 255, 255, 14), hl.get_rect(), border_radius=10)
            window.blit(hl, rect.topleft)
        row_hits.append((rect, t["id"]))
        draw_checkbox(px + pad + 9, y + row_h // 2, t["done"], hovered)
        dot = sync_dot(t)
        text_x = px + pad + 30
        max_w = pw - (text_x - px) - pad - (16 if dot else 0)
        f, color = (done_f, FAINT) if t["done"] else (body_f, SOFT)
        label = render(ellipsize(t["title"], f, max_w), f, color)
        window.blit(label, (text_x, y + (row_h - label.get_height()) // 2))
        if dot:
            pygame.draw.circle(window, dot, (px + pw - pad - 4, y + row_h // 2), 3)
        y += row_h

    if hidden_count:
        window.blit(render(f"+{hidden_count} more", font(14, display=False), FAINT), (px + pad + 30, y + 10))
        y += row_h

    if typing:
        caret = "|" if int(time.time() * 2) % 2 == 0 else " "
        txt = draft + caret if draft else caret
        pygame.draw.circle(window, FAINT, (px + pad + 9, y + row_h // 2), 9, width=1)
        label = render(ellipsize(txt, body_f, pw - pad * 2 - 30) if draft else "New task" + caret, body_f, SOFT if draft else FAINT)
        window.blit(label, (px + pad + 30, y + (row_h - label.get_height()) // 2))
        y += row_h

    # footer: explain the dot under the cursor, otherwise a quiet legend
    foot_f = font(13, display=False)
    if hover_task and hover_task.get("google"):
        g = hover_task["google"]
        if hover_task.get("sync") == "error":
            msg, c = hover_task.get("sync_error") or "sync error", ROSE
        elif hover_task.get("sync") == "pending":
            msg, c = "waiting to sync with Google…", AMBER
        else:
            msg, c = f"linked to Google Tasks · {g.get('list_title') or 'list'}", MUTED
        window.blit(render(ellipsize(msg, foot_f, pw - pad * 2), foot_f, c), (px + pad, y + 8))
    elif any(t.get("google") for t in tasks):
        window.blit(render("•  linked to Google Tasks", foot_f, FAINT), (px + pad, y + 8))


def draw_center():
    local = time.localtime()
    cx, cy = width / 2, height / 2
    blit_shadowed(f"GOOD {greeting}!", font(25), WHITE, (cx, cy - 50), center=True)
    blit_shadowed(time.strftime("%H:%M:%S", local), font(64), WHITE, (cx, cy), center=True)
    blit_shadowed(WEEKDAYS[datetime.now().weekday()].upper(), font(36), WHITE, (cx, cy + 80), center=True)

    y = cy + 150
    if state.get("focus"):
        blit_shadowed(state["focus"], font(22, display=False), SOFT, (cx, y), center=True, alpha=230)
        y += 40

    left = timer_seconds_left()
    t = state["timer"]
    if left is not None:
        paused = not t.get("ends_at")
        label = (t.get("label") or "focus").upper()
        text = f"{label}  {fmt_secs(left)}" + ("  ·  PAUSED" if paused else "")
        blit_shadowed(text, font(18), AMBER if paused else SOFT, (cx, y), center=True, alpha=210)
        # thin progress line
        total = max(1, t.get("minutes", 25) * 60)
        frac = 1 - min(1, left / total)
        bw = 260
        bx, by = cx - bw / 2, y + 30
        pygame.draw.line(window, (255, 255, 255), (bx, by), (bx + bw, by), 1)
        pygame.draw.line(window, SAGE, (bx, by), (bx + bw * frac, by), 3)
    elif timer_finished_at and time.time() - timer_finished_at < 120:
        blit_shadowed("SESSION DONE · TAKE A BREAK", font(18), SAGE, (cx, y), center=True, alpha=220)
    elif show_hints and time.time() < hints_until:
        mins = t.get("minutes", 25)
        blit_shadowed(f"SPACE · {mins} MIN FOCUS", font(14), MUTED, (cx, y), center=True, alpha=150)


def draw_hints():
    if not (show_hints and time.time() < hints_until):
        return
    f = font(13, display=False)
    text = "N add task   ·   click to check off   ·   C clear done   ·   SPACE timer   ·   H hide   ·   D dim   ·   M mute   ·   Ctrl+Q quit"
    blit_shadowed(text, f, SOFT, (width / 2, height - 44), center=True, alpha=200)


# ------------------------------------------------------------------------ main

def main():
    global run, greeting, time_window, typing, draft, show_panel
    global dim_index, volume, hover_id, show_hints, hints_until

    threading.Thread(target=weather_loop, daemon=True).start()
    threading.Thread(target=sync_loop, daemon=True).start()
    apply_volume()
    play_next_track()

    old_weather = None
    video = None
    video_surf = None
    last_poll = 0.0

    while run:
        just_started_typing = False
        for event in pygame.event.get():
            if event.type == QUIT:
                run = False
            elif event.type == MUSIC_END:
                play_next_track()
            elif event.type == pygame.MOUSEMOTION:
                hover_id = next((tid for r, tid in row_hits if r.collidepoint(event.pos)), None)
            elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1 and show_panel:
                for r, tid in row_hits:
                    if r.collidepoint(event.pos):
                        toggle_task(tid)
                        break
            elif event.type == pygame.TEXTINPUT and typing:
                if just_started_typing and event.text.lower() == "n":
                    just_started_typing = False  # skip the "n" that opened the box
                else:
                    draft += event.text
            elif event.type == pygame.KEYDOWN:
                mods = pygame.key.get_mods()
                if event.key == pygame.K_q and mods & pygame.KMOD_CTRL:
                    run = False
                elif typing:
                    if event.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                        add_local_task(draft)
                        draft, typing = "", False
                        pygame.key.stop_text_input()
                    elif event.key == pygame.K_ESCAPE:
                        draft, typing = "", False
                        pygame.key.stop_text_input()
                    elif event.key == pygame.K_BACKSPACE:
                        draft = draft[:-1]
                elif event.key == pygame.K_n:
                    typing, draft, show_panel = True, "", True
                    just_started_typing = True
                    pygame.key.start_text_input()
                elif event.key == pygame.K_SPACE:
                    timer_toggle()
                elif event.key == pygame.K_r:
                    timer_reset()
                elif event.key in (pygame.K_PLUS, pygame.K_EQUALS, pygame.K_KP_PLUS):
                    timer_adjust(5)
                elif event.key in (pygame.K_MINUS, pygame.K_KP_MINUS):
                    timer_adjust(-5)
                elif event.key == pygame.K_c:
                    clear_done()
                elif event.key == pygame.K_h:
                    show_panel = not show_panel
                elif event.key == pygame.K_d:
                    dim_index = (dim_index + 1) % len(dim_levels)
                elif event.key == pygame.K_m:
                    volume = 0.0 if volume else 1.0
                    apply_volume()
                elif event.key == pygame.K_F1:
                    show_hints, hints_until = True, time.time() + 12

        if not run:
            break

        now = time.time()
        if now - last_poll > 0.5:
            reload_state()
            timer_check_finished()
            last_poll = now

        greeting, time_window = time_of_day(time.localtime().tm_hour)

        if weather != old_weather or video is None:
            if video is not None:
                video.release()
            video = cv2.VideoCapture(f"wallpapers/{weather}.mp4")
            old_weather = weather

        success, frame = video.read()
        if success:
            surf = pygame.image.frombuffer(frame.tobytes(), frame.shape[1::-1], "BGR")
            if surf.get_size() != (width, height):
                surf = pygame.transform.scale(surf, (width, height))
            video_surf = surf
        else:
            video.release()
            video = cv2.VideoCapture(f"wallpapers/{weather}.mp4")

        if video_surf is not None:
            window.blit(video_surf, (0, 0))
        else:
            window.fill((10, 12, 18))

        if dim_levels[dim_index]:
            _dim_surface.set_alpha(dim_levels[dim_index])
            window.blit(_dim_surface, (0, 0))

        draw_center()
        if show_panel:
            draw_panel()
        else:
            row_hits.clear()
        draw_hints()

        pygame.display.flip()
        clock.tick(30)

    if video is not None:
        video.release()
    pygame.quit()
    sys.exit()


if __name__ == "__main__":
    main()
