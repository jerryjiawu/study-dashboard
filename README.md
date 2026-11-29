# Study Dashboard

A calm study page that runs in your browser. It has the adaptive Minecraft
scenery (day, sunset, night and passing rain, with ambient sound), a clock, a
task list, a focus timer and a stopwatch, all on translucent acrylic panels.

An MCP server lets your AI assistant manage the tasks and **link them to real
Google Tasks**. Checking off a linked task on the dashboard completes it in
Google Tasks right away. Completing it in Google (on your phone, in Gmail or in
Calendar) checks it off on the dashboard within about 45 seconds.

```
server.py        local web server (http://127.0.0.1:8765) + Google sync
web/             the UI (index.html, style.css, app.js)
mcp_server.py    MCP server your AI talks to (stdio)
gtasks.py        Google Tasks API + two-way sync
store.py         shared state used by the site and the MCP server
setup_google.py  one-time Google sign-in
legacy/          the original pygame wallpaper
```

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

For a window without browser bars, use Edge's app mode:
`msedge --app=http://127.0.0.1:8765`

| Key | Action |
| --- | --- |
| N | add a task |
| click | check or un-check a task (hover to remove it) |
| Space / R | start or pause the focus timer / reset it |
| S | start or pause the stopwatch (shows hours and minutes) |
| H | hide or show the task panel |
| D | dim the background (3 levels) |
| M | mute or unmute |
| F | fullscreen |
| ? | show shortcuts |

Click below the date to type what you're studying. The dock and the cursor
fade after a few seconds without mouse movement.

## 3. Connect Google Tasks (one time)

1. Open <https://console.cloud.google.com/>, create a project.
2. **APIs & Services → Library**: enable **Google Tasks API**.
3. **OAuth consent screen**: choose *External*, fill in the app name, and add
   your own Google account under **Test users**.
4. **Credentials → Create credentials → OAuth client ID → Desktop app**.
   Download the JSON and save it as `credentials.json` in this folder.
5. Run `python setup_google.py` and approve access in the browser.

The token is stored in `%LOCALAPPDATA%\StudyDashboard\token.json`, outside
OneDrive.

> While the consent screen is in *Testing* mode, Google expires the token
> after 7 days. When the task panel says **Google: sign in again**, rerun
> `setup_google.py`.

A small link icon marks tasks linked to Google. Grey means synced, amber means
waiting to sync, red means an error (hover for details). Failed syncs are
retried every minute.

## 4. Hook up your AI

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
| `set_focus`, `start_timer`, `stop_timer`, `stopwatch` | Focus note, timer, stopwatch |

## Where data lives

`%LOCALAPPDATA%\StudyDashboard\` holds `state.json` (tasks, focus, timer,
stopwatch) and `token.json`. Set `STUDY_DASHBOARD_HOME` to use another folder.
