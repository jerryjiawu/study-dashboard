# Study Dashboard

A calm study page that runs in your browser. It has the adaptive Minecraft
scenery (day, sunset, night and passing rain, with ambient sound), a clock, a
task list, a "current task" card, today's Google Calendar, a focus timer and a
stopwatch, all on translucent acrylic panels.

An MCP server lets your AI assistant manage the tasks and **link them to real
Google Tasks**. Checking off a linked task on the dashboard completes it in
Google Tasks right away. Completing it in Google (on your phone, in Gmail or in
Calendar) checks it off on the dashboard within about 45 seconds.

```
server.py        local web server (http://127.0.0.1:8765) + Google sync
tools/           make_sounds.py builds sounds/smooth, the evened-out copies that play
web/             the UI (index.html, style.css, app.js)
mcp_server.py    MCP server your AI talks to (stdio)
gtasks.py        Google Tasks + Calendar APIs, two-way task sync
lofi.py          live lofi radio (yt-dlp + ffmpeg)
store.py         shared state used by the site and the MCP server
setup_google.py  one-time Google sign-in
legacy/          the original pygame wallpaper
```

## Portable app (Windows)

`Study Dashboard Portable.exe` is the whole thing in one file: no Python or
anything else to install. A short guide sets up your location, Google and
sounds the first time. Your data goes in `Study Dashboard Data` next to the exe;
if you connect Google, your sign-in is in there too, so don't share that folder.
To get an exam checklist, put a `*checklist*.html` file in it.

`python desktop/build_portable.py` builds the exe. Download it from
[Releases](https://github.com/jerryjiawu/study-dashboard/releases).

## 1. Install

```
pip install -r requirements.txt
```

## 2. Run

```
python server.py        (or double-click start.bat)
```

This opens <http://127.0.0.1:8765>. Press **F** for fullscreen. Sound starts
after your first click, because browsers block audio that plays on its own.
The server only accepts connections from this computer.

**Desktop app.** Open **Study Dashboard** from the Start menu. It
uses the running server, or starts one. To pin it, right-click its taskbar icon
and choose **Pin to taskbar**. `python desktop/build.py` rebuilds it (needed only
if `desktop/` changes or this folder moves).

| Key | Action |
| --- | --- |
| N | add a task |
| click | check or un-check a task (hover to pin it as current or remove it) |
| Space / R | start or pause the focus timer / reset it |
| S | start or pause the stopwatch (shows hours and minutes) |
| H | hide or show the task panel |
| C | hide or show the calendar |
| E | show or hide the exam checklist |
| D | dim the background (3 levels) |
| L | play or stop lofi radio |
| V | sound volumes and Force rain (saved) |
| M | mute or unmute |
| F | fullscreen |
| ? | show shortcuts |

Click below the date to type what you're studying. The dock and the cursor
fade after a few seconds without mouse movement.

**Today's tasks fill in automatically.** At startup, every 5 minutes and at
midnight, the panel adds:
- today's calendar events titled `Study: ...`, in time order;
- open Google Tasks due today or tomorrow, plus overdue ones, from all lists.

A study block that matches a Google task (same course code and a shared
keyword, e.g. "Study: PHYS: reading quiz" and "PHYS 157 - Reading Quiz") becomes
a single item linked to it, so checking it off completes the Google task.
Anything you remove stays removed. Finished items clear the next day; unfinished
ones carry over. Your AI can trigger a refill with `refresh_today`.

**Real weather.** The scenery follows the actual weather and sun where you are,
using Open-Meteo (free, no account; only the coordinates are sent). Rain
starts and stops with real rain or drizzle. The sunset clip plays around the
real sunrise and sunset, and night begins 30 minutes after sunset. Weather is
checked every 10 minutes. Offline, it falls back to random showers and fixed
hours. Choose your city with the settings button in the dock, or set
`STUDY_DASHBOARD_LAT`, `STUDY_DASHBOARD_LON` and `STUDY_DASHBOARD_PLACE`.

**Daily quote.** An encouraging quote sits under the clock. It comes from
ZenQuotes' quote of the day (free, no account) and changes once a day. The
server fetches it at most once per day and caches it in `quote.json`. Offline,
it shows one of a few built-in quotes.

**Lofi radio.** Press **L** (or play in the dock) to stream Lofi Girl's live radio,
audio only. Choose a station and its volume in
the sound panel (**V**). It uses yt-dlp and needs ffmpeg
(`winget install Gyan.FFmpeg`). If YouTube changes and it stops connecting, run
`pip install -U "yt-dlp[default]"` and restart the dashboard.

**Who's studying.** Under the weather is how many people have the dashboard open.
While it's open it sends a random id, and nothing else, to a small server every
10 seconds. Set `STUDY_DASHBOARD_PRESENCE_URL` to `off` to turn it off, or to
another server's address.

**Exam checklist.** Press **E** (or the checklist button in the dock) to swap
the panels for your exam checklist, over the same live scenery with the dock
still there; **E** or **Esc** goes back, and **H** hides finished items. It
remembers whether it was open. <http://127.0.0.1:8765/checklist> shows it as a
page on its own. It reads
any `*checklist*.html` file in this folder (the newest one) and shows:
- a card per exam with a countdown and how much you've done;
- each course's items with its study links;
- dated deadlines, which turn amber when they're close and red when they're
  overdue.

Ticks are saved in `state.json`, so they stay put across browsers and windows.
PDFs and pages under Documents open in a new tab (`#page=` links jump to the
page); Word files and folders open with Windows. Edit or replace the HTML file
and the window picks up the change within 15 seconds.

**Current task.** The card under the clock shows the task you pinned (hover a
task, then click the target icon). Otherwise it shows the study block happening
now, or failing that, the first unchecked task. Check it off
there and the next task takes its place. Linked tasks are completed in Google
too.

**Calendar.** The right panel shows today's events from every calendar that is
visible in Google Calendar (declined events are skipped). It includes a "now"
line, a bar showing how far through the day you are, how many events are done,
and what's happening now or next. It refreshes every minute.

## 3. Connect Google (one time)

**Reuse the UBC MCP's Google client.** It's already imported. To import it
again, run:

```
python setup_google.py --from "C:\Users\itsro\OneDrive\Documents\UBC MCP"
python setup_google.py            # sign in once to allow Tasks + Calendar
python setup_google.py --status   # check what's connected
```

That client's Google Cloud project must also have the **Google Calendar API**
enabled.

**Or create your own client:**

1. Open <https://console.cloud.google.com/>, create a project.
2. **APIs & Services → Library**: enable **Google Tasks API** and
   **Google Calendar API**.
3. **OAuth consent screen**: choose *External*, fill in the app name, and add
   your own Google account under **Test users**.
4. **Credentials → Create credentials → OAuth client ID → Desktop app**.
   Download the JSON and save it as `credentials.json` in this folder.
5. Run `python setup_google.py` and approve access in the browser. The
   dashboard asks for Tasks (read and write) and Calendar (read-only).

If you connected before the calendar was added, run `setup_google.py` once more
to grant calendar access. Tasks keep working in the meantime.

The token is stored in `%LOCALAPPDATA%\StudyDashboard\token.json`, outside
OneDrive.

> While the consent screen is in *Testing* mode, Google expires the token
> after 7 days. When the task panel says **Sign in again**, click it and
> approve access in the browser.

A small link icon marks tasks linked to Google. Grey means synced, amber means
waiting to sync, red means an error (hover for details). Failed syncs are
retried every minute.

## Autostart (MCP Mommy)

`UBC MCP\mcp_manager.py` (MCP Mommy) manages the dashboard as the
`study-dashboard` service. It runs `server.py --no-browser` with the UBC venv
when you log in. MCP Mommy's page at <http://127.0.0.1:5055> shows its logs
and lets you start, stop or restart it. Open the dashboard at
<http://127.0.0.1:8765>.

## 4. Hook up your AI

**Hermes** has `study-dashboard` registered in
`%LOCALAPPDATA%\hermes\config.yaml` under `mcp_servers`, using the UBC venv.

**Claude Code**: `.mcp.json` in this folder registers the server for sessions
started here. To make it available everywhere:

```
claude mcp add --scope user study-dashboard -- python "C:\Users\itsro\OneDrive\Documents\study-dashboard\mcp_server.py"
```

**Claude Desktop**: add this to `%APPDATA%\Claude\claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "study-dashboard": {
      "command": "python",
      "args": ["C:\\Users\\itsro\\OneDrive\\Documents\\study-dashboard\\mcp_server.py"]
    }
  }
}
```

Changes your AI makes appear on the open page within about 2 seconds. Try:

- "Put my open Google Tasks from the *School* list on my dashboard."
- "Add 'Finish problem set 3' to my dashboard and to Google Tasks."
- "Start a 50-minute timer for organic chem and set my focus to reaction mechanisms."
- "How long have I studied today?" (reads the stopwatch)

| Tool | What it does |
| --- | --- |
| `list_tasks`, `get_dashboard_state` | Read what's on the dashboard |
| `add_task` | Add a task; `google_task_id=` links one, `create_in_google=true` creates and links one |
| `link_task` / `unlink_task` | Attach or detach a Google task |
| `import_google_tasks` | Pull open Google tasks onto the dashboard, linked |
| `complete_task` | Check off (Google too, if linked) |
| `rename_task`, `remove_task`, `clear_completed`, `reorder_tasks` | Tidy up (never deletes Google tasks) |
| `google_status`, `google_list_tasklists`, `google_list_tasks` | Browse Google Tasks |
| `sync_now` | Force a push and pull |
| `set_current_task` | Pin the task shown under the clock |
| `get_today_schedule` | Today's calendar events |
| `set_focus`, `start_timer`, `stop_timer`, `stopwatch` | Focus note, timer, stopwatch |

## Where data lives

`%LOCALAPPDATA%\StudyDashboard\` holds `state.json` (tasks, focus, timer,
stopwatch) and `token.json`. Set `STUDY_DASHBOARD_HOME` to use another folder.
