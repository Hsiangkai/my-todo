# my-todo

A personal CLI task manager with time tracking, recurrent tasks, a terminal UI, and optional Google Calendar integration.

- SQLite storage at `~/.local/share/my-todo/todo.db`
- One-shot and recurrent tasks (daily / weekly / every N days)
- Sub-tasks with unlimited nesting
- Start/stop timer per task; parent tasks aggregate sub-task time
- Statistics with per-project breakdown and recurrent streak tracking
- Interactive TUI (`todo tui`) built with Textual
- Google Calendar reminders (optional)
- Study tracker (`todo study tui`) for working through structured curricula
- Unified read-only dashboard (`todo dashboard`) showing today's tasks, focus list, in-progress study topics, and subject progress side by side
- Web UI (`todo web`) served under `/todo/`, usable from a phone; designed to sit behind Cloudflare Access

---

## Installation

```bash
git clone <repo>
cd my-todo
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
```

After install the `todo` binary is available inside the venv. Use the full path `.venv/bin/todo` or activate the venv first.

**Python 3.10+ required.**

---

## Configuration

Personal settings never go in the repository. Put them in
`~/.config/my-todo/config.env` (or point `TODO_CONFIG` at another file), one
`KEY=value` per line; real environment variables take precedence. Start from
[`config.env.example`](config.env.example) and `chmod 600` the file.

| Setting | Purpose |
|---|---|
| `TODO_DB` | database path (default `~/.local/share/my-todo/todo.db`) |
| `TODO_WEB_ALLOWED_EMAIL` | require this Cloudflare Access email on every web request |
| `TODO_WEB_API_TOKEN_FILE` | file holding the JSON API bearer token (enables `/todo/api`) |
| `TODO_TIMELOG_URL`, `TODO_TIMELOG_TOKEN_FILE` | optional external time tracker |
| `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` | `todo focus-send` |
| `TODO_GCAL_CREDENTIALS_DIR` | Google OAuth files (default `~/.config/my-todo/credentials`) |
| `TODO_PLAN_CLAUDE`, `TODO_PLAN_MODEL` | `claude` executable and optional model for `todo plan generate` |

Your tasks, history and reports live only in the database.

## Quick start

```bash
# Create a project
todo project add Work --desc "Work tasks"

# Add tasks
todo add "Reply to Alice" --project Work --priority 1 --due 2026-03-27
todo add "Research pricing" --parent 1          # sub-task under task 1
todo add "Daily standup notes" --recur daily --project Work

# List pending tasks
todo list
todo list --tree                                # show sub-task hierarchy
todo list --project Work

# Mark done
todo done 1
# Recurrent tasks automatically roll over to the next period on done.

# Edit a task
todo edit 1 --title "Reply to Alice (urgent)" --priority 1

# Delete a task
todo delete 2
```

---

## Commands

### Projects

```
todo project add <name> [--desc TEXT]
todo project list
todo project rm <name> [--force]
```

`--force` removes the project even when tasks are still assigned to it (tasks lose their project, they are not deleted).

### Tasks

```
todo add <title> [--project NAME] [--parent ID] [--recur daily|weekly|<N>d]
                 [--priority 1|2|3] [--due YYYY-MM-DD] [--notes TEXT]

todo list [--project NAME] [--tree] [--all] [--status pending|done|all]
todo show <id>
todo done <id>
todo undone <id>             # revert a done task back to pending
todo edit <id> [--title TEXT] [--notes TEXT] [--due YYYY-MM-DD]
               [--priority 1|2|3] [--project NAME]
todo delete <id> [--yes]
```

Priority levels: `1` = high, `2` = normal (default), `3` = low.

To remove a task's project: `--project none`.

### Time tracking

```
todo start <id>    # start timer; auto-stops any running session
todo stop          # stop the running timer
todo log <id>      # show time log (aggregates sub-task time recursively)
```

**External time tracker (optional).** my-todo can report every timer start and
stop (CLI, TUIs, web UI and API, plus completing a recurrent task whose timer is
running) to another app over HTTP, so both record the same sessions:
`POST {url}/api/timer/start {"title", "project", "start": epoch ms}` and
`POST {url}/api/timer/stop {"end": epoch ms}` with `Authorization: Bearer <token>`.
It is off unless both settings below are set (in the environment or
`config.env`). Calls are best effort: 2-second timeout, never an error or output.

| Setting | Meaning |
|---|---|
| `TODO_TIMELOG_URL` | base URL, e.g. `http://127.0.0.1:9000/timelog` |
| `TODO_TIMELOG_TOKEN_FILE` | file holding the bearer token |

### Finding tasks

```
todo query attention                    # title, notes, link, external id or project name
todo query torch compile                # every word must match (any field)
todo query '"torch compile"'            # exact phrase
todo query guards --status pending --type code -p PyTorch -n 10
```

Case-insensitive; results include done tasks unless `--status` says otherwise,
pending first, with project, parent section, due date and type. The web UI has a
search box on the Tasks page, opened with the magnifier button or `/` (same rules;
combine it with the other filters; it stays open while a search is active),
and the API takes `GET /todo/api/tasks?q=...`.

### History: what got done

```
todo history                       # today
todo history week                  # this week (Mon-Sun)
todo history month --ago 1         # last month
todo history week --date 2026-10-14
todo history year                  # month-by-month summary (add --list for every item)
todo history week -p PyTorch       # one project
```

Shows the count (vs the previous period), time tracked in the period, a
per-project breakdown, and each completed item by day with its time, project
and parent section. Repeating-task completions are included. Periods use local
time. The web UI has the same view at `/todo/history` (Day/Week/Month/Year tabs,
previous/next, a per-day bar chart; click a bar to drill in).

Completion times come from `tasks.completed_at`. Tasks finished before that
column existed use their last-modified time as an estimate.

### Monthly reports

```
todo report generate                 # archive last month (default)
todo report generate --month 2026-04 # a specific month
todo report generate --all           # backfill every past month with activity
todo report generate --month 2026-04 --force   # rebuild from current data
todo report list                     # archived reports, newest first
todo report show [2026-04]           # print one as Markdown (default: latest)
```

A report is a frozen snapshot of one calendar month, covering:

- completed (vs the previous month), time tracked, active days, best day and longest streak
- per-project completions and time, completions by type and per day
- on-time rate, created vs completed, high-priority items and the tasks with most time
- every completed item

It is stored in the `reports` table as JSON plus Markdown, so editing tasks later
doesn't change it. Schedule `todo report generate` for the 1st of each month to archive the
previous month automatically (see [`deploy/`](deploy/)).

On the web, **Reports** (`/todo/reports`) lists the archive with a per-day sparkline
for each month. Each report page has charts and a **Download .md** button. There is
also a "This month so far" preview and a form to generate any missing month. The
API serves them at `GET /todo/api/reports` and `/todo/api/reports/<YYYY-MM>`.

### Daily plan (Claude)

```
todo plan generate                   # ask Claude which tasks to finish today
todo plan generate --date 2026-12-18 # plan another day
todo plan generate --force           # ask again, replacing the stored plan
```

Sends a compact JSON snapshot of your pending tasks (titles, projects, priorities,
due dates, recurrence windows, focus, type, minutes, sub-task counts, notes cut to
120 characters) and the last two weeks of completions to the local
[Claude Code](https://claude.com/claude-code) CLI (`claude -p`, all tools disabled, run
from an empty temporary directory), so it uses the account `claude` is signed in
with. Claude returns 3 to 8 tasks in the order to do them, each with a short reason,
plus a one-line summary of the day. Only ids of pending tasks are kept. The result is
stored in the `day_plans` table. It is a suggestion only: no task is changed.

The web UI shows it as a **Today's plan** card above Focus on the task list
(unfiltered pending view), with done items ticked, and on the Calendar page for any
day that has a plan. Schedule `todo plan generate` every morning to have it ready
when you start; see [`deploy/launchd-plan.plist.example`](deploy/launchd-plan.plist.example).

### Statistics

```
todo stats                   # overall + per-project + recurrent streaks
todo stats --project NAME    # filter to one project
```

Output sections:

- **Overall** — total tasks, pending/done counts, overdue count, total time logged
- **By Project** — pending, done, overdue, time tracked per project
- **Recurrent Streaks** — current streak, best streak, total completions, last completed date per recurrent task chain

A streak increments for each consecutive period completed with no gap. It resets to 0 if more than one full period elapses since the last completion.

`todo stats` (and the web Stats page) leads with achievement metrics, in local
time:

| Section | Metrics |
|---|---|
| Achievements | done today / this week / month / year / all time, trend vs last week and month, daily average (7 and 30 days), last-30-days sparkline and active days |
| Streak | current and longest run of days with at least one completion, best day, most productive weekday and hour |
| Quality | completion rate of one-off tasks, on-time rate (done by the due date), median days from created to done, created vs completed in the last 30 days, high-priority items done |
| Backlog | pending, overdue, oldest open task |
| Time | tracked today / week / month, average per day, sessions (count, average, longest), actual vs estimated time, tasks with the most time |

The web page shows them visually: headline tiles, a 26-week activity heatmap,
column charts of completions per week (last 12), by weekday and by hour,
horizontal bars with share % for completions by project, time by project and
completions by type, and meters for completion rate, on-time rate and active
days. Every mark has a hover/focus tooltip. `--project` limits the CLI metrics
to one project.

### Google Calendar

```
todo remind <id> "YYYY-MM-DD HH:MM"           # one-time reminder
todo remind <id> "YYYY-MM-DD HH:MM" --recur   # recurring event
```

See [Google Calendar setup](#google-calendar-setup) below.

---

## Recurrent tasks

Recurrent tasks have a period window (e.g. `daily` = today only). When you run `todo done`:

1. The completion is recorded for streak tracking.
2. A new task is created for the next period.
3. The completed instance is deleted.

If a period is missed, `todo done` fast-forwards to the next window that covers today (missed periods are skipped, not retroactively completed).

Overdue recurrent tasks are shown with `[OVERDUE]` in `todo list`. Reading the list never auto-rolls over — reads are side-effect-free.

Recurrence patterns:

| Pattern | Meaning |
|---------|---------|
| `daily` | Resets each day |
| `weekly` | Resets each week (7 days) |
| `3d` | Resets every 3 days |

---

## Terminal UI

```bash
todo tui
```

```
┌─ Header (title + live timer) ─────────────────────────────┐
├─ Projects (22 cols) ─┬─ Task table ───────────────────────┤
│  ★ All projects      │  ID  PRI  STATUS  DUE  PROJECT  ... │
│  Work                │  ...                                │
│  Personal            │                                     │
├──────────────────────┴─────────────────────────────────────┤
│ Detail panel (selected task)                               │
├────────────────────────────────────────────────────────────┤
│ Footer (key bindings)                                      │
└────────────────────────────────────────────────────────────┘
```

### Key bindings

| Key | Action |
|-----|--------|
| `n` | New task |
| `d` | Mark done |
| `u` | Un-done — revert selected done task back to pending |
| `e` | Edit task |
| `s` | Start timer |
| `t` | Stop timer |
| `x` | Delete task |
| `a` | Toggle all / pending only |
| `S` | Open statistics screen |
| `r` | Refresh |
| `Tab` | Move focus between project list and task table |
| `q` | Quit |

Click or navigate the project list on the left to filter tasks. When a project is selected, pressing `n` pre-fills the new task's project with that selection. The header shows a live elapsed timer when a session is running.

---

## Output colors

Colors are applied when output is a TTY and suppressed automatically when piped.

| Color | Meaning |
|-------|---------|
| Bold red | High priority |
| Dim | Low priority / no value |
| Green | Done status |
| Bright white | Due date |
| Bold bright red | Overdue |
| Cyan | Project name |
| Magenta | Recurrence tag |
| Bold green / yellow | Streak (≥7 / 1–6) |

---

## Dashboard

```bash
todo dashboard
```

A live overview that combines tasks and study progress in one view.
F1/F2/F3 jump between the three TUIs without dropping back to the
shell — `F1`=dashboard, `F2`=tasks, `F3`=study. The same bindings
work from `todo tui` and `todo study tui` too.


Two columns:

- **Left** — `FOCUSED`: every pending task with the focus star.
  Pending tasks that are overdue or due today/tomorrow are auto-promoted
  to focus on every dashboard mount and refresh (and on each web page load), so this panel is the single source of truth for
  "what needs my attention". The DUE column highlights overdue rows
  in red and today's rows in yellow.
- **Right** — `STUDY — IN PROGRESS` (topics whose status is
  `in_progress`, with elapsed-vs-estimate days; over-budget topics
  render in red) and `SUBJECTS` (per-curriculum progress bars).

A timer bar across the top shows any running timer with live elapsed
time (ticks every second while the timer is running).

Actions are context-sensitive based on which panel has focus
(`Tab` / `Shift+Tab` cycles FOCUSED → STUDY → SUBJECTS):

| Key | Action |
|-----|--------|
| `j` / `k` | Move cursor down / up |
| `Enter` | On SUBJECTS: drill into the subject's topics — uses the same screens as `todo study tui`, so you can navigate topics → subtopics → detail and mark progress (`m`) without leaving the dashboard |
| `d` | Mark done — task in FOCUSED, or close the current study round in STUDY |
| `s` | Start the timer on the selected task |
| `S` | Stop the running timer (any panel) |
| `f` | Toggle the focus star on the selected task |
| `p` | Push the selected study topic into the my-todo task list |
| `r` | Refresh now (also re-runs the due-by-tomorrow→focus sweep) |
| `q` | Quit |

---

## Web UI

```bash
todo web                                   # http://127.0.0.1:8000/todo/
todo web --port 9000
```

Settings such as the allowed email and API token belong in
`~/.config/my-todo/config.env` (see [Configuration](#configuration)).

A Flask app mounted under `/todo`, so the same paths work behind a reverse proxy
that does not strip the prefix. It reads and writes the same
database as the CLI and TUI:

- Sidebar (a drawer behind the menu button on phones): Tasks, Today and Focus with
  pending counts (overdue in red, e.g. `1 | 13`), History/Reports/Stats, projects with
  colour bars and counts, and a mini month calendar linking to each day
- Task rows show the due date on the right as Today / Tomorrow / weekday / `3 days ago`
  (overdue tasks in red) and a star for Focus; row actions appear on hover (always
  shown on touch screens)
- Task list grouped by project, with sub-tasks nested, a Focus section
  (tasks due by tomorrow are added to it automatically),
  pending/done/all and project filters, plus a High priority toggle that lists
  every high-priority task (sub-tasks included); project groups start folded
  (Focus open); click a header to toggle, remembered per browser
- Reorder project groups by dragging the grip (≡) on their header (mouse or touch),
  or focus the grip and press ↑/↓; the order is saved server-side for every device
- Add tasks on their own page (`/todo/add`, the "+ Add task" button or the + in the
  sidebar/top bar) with every field shown: project (pre-selected from the project you are
  viewing, or the open task's project), priority, due date, daily/weekly repeat, type, minutes, link, notes.
  "Add and new" keeps the form open for the next one. Projects are added on the task list
- Done/undone, focus toggle, start/stop timer (a live timer bar on every page)
- Set priority (high/normal/low) right from each task row or the task page
- Parents show sub-task progress ("4/12 done") on their row, with a progress bar on
  the task page, so a section with linked sub-items works as a checklist
- Optional link per task, shown as a clickable `host ↗` on the row and task page
- Type (read, video, code, paper, podcast, or anything) and estimated minutes per task;
  filter by type and by length (≤ 10/20/30/60 min). Attribute filters (type, length,
  High priority) list matching tasks at any depth, each labelled "in ‹parent›"
- Task page: notes rendered as Markdown (headings, lists, `- [ ]` checklists,
  tables, links; bare URLs become links; raw HTML is shown as text), sub-tasks,
  edit, delete, time logged and sessions
- Calendar (`/todo/calendar`): a month grid with a count of what's scheduled on each
  day (red when something is overdue); pick a day to see its tasks and what you
  completed then. Tasks sit on their due date; repeating tasks on every day of their
  current and future periods; overdue tasks are also listed today. Project filter
- History: what was completed per day/week/month/year, with a bar chart
- Reports: archived monthly reports with charts and Markdown download
- Stats: achievements, streaks, quality, backlog and time metrics, a 26-week
  activity heatmap, per-project breakdown, recurrent streaks

### Install on your phone

The site is an installable web app (manifest, icons, theme colour), so it opens
full screen with its own icon: on iPhone, Safari → Share → **Add to Home
Screen**; on Android, Chrome → ⋮ → **Install app** / **Add to Home screen**.
Icons are generated by `python3 scripts/make_icons.py` into `todo/web/static/`.
Behind Cloudflare Access, raise the Access app's session duration so the
home-screen app doesn't ask you to log in every day. If the phone shows a
generic icon, add an Access **Bypass** policy for `/todo/static/*` and
`/todo/manifest.webmanifest` (they contain no task data).

### Importing tasks

From the command line:

```
todo import examples/sample-tasks.json      # demo data (safe to run twice)
todo import plan.csv --project Reading      # CSV, JSON or indented lines; '-' reads stdin
```

On the web, `/todo/import` (the **Import tasks** link at the bottom of the Tasks
page) takes the same formats as pasted text, auto-detected. Every row is validated first; if any row is invalid nothing is
written and the errors are listed by row.

**Fields** (JSON keys or CSV headers, case-insensitive):

| Field | Meaning |
|---|---|
| `title` | required |
| `project` | project name; created if missing |
| `priority` | `1`/`2`/`3` or `high`/`normal`/`low` (default normal) |
| `due` | `YYYY-MM-DD` |
| `notes` | Markdown |
| `url` | `http(s)://` link |
| `type` | free text, e.g. `read`, `video`, `code`, `paper`, `podcast` |
| `minutes` | estimated minutes, 1-1440 |
| `external_id` | your stable key, e.g. `3.2-illustrated-transformer` |
| `parent` | parent's `external_id` (same file or already imported), or `#<task id>` |
| `status` / `done` | `pending`/`done`, or `done: true/false` |

**Upsert:** a row whose `external_id` already exists updates that task, changing
only the fields the row gives (empty values are ignored, not cleared). Rows that
change nothing are reported as unchanged and keep their `updated_at`, so
re-importing the same file is safe. Sub-tasks without a project inherit the
parent's. Parents may appear after their children.

JSON (a list, or `{"tasks": [...]}`):

```json
[
  {"title": "Section 3: Attention", "project": "AI", "external_id": "s3",
   "notes": "## Reflect\n- Why scale by sqrt(d)?"},
  {"title": "Illustrated Transformer", "parent": "s3", "type": "read",
   "minutes": 20, "url": "https://jalammar.github.io/illustrated-transformer/",
   "external_id": "s3-illustrated"}
]
```

CSV (header row must include `title`):

```csv
title,project,type,minutes,url,external_id,parent
Section 3: Attention,AI,,,,s3,
Illustrated Transformer,,read,20,https://jalammar.github.io/illustrated-transformer/,s3-illustrated,s3
```

Plain lines: one title per line; indent to make sub-tasks; `-`/`*`/`- [ ]`
bullets and `#` comment lines are ignored; the form's "Default project" applies.

```
Section 3: Attention
  Illustrated Transformer
  Attention Is All You Need
```

### JSON API (for agents)

Enabled when the server has a token (`TODO_WEB_API_TOKEN_FILE`, or `--api-token-file`).
Every request needs `Authorization: Bearer <token>`; the browser's Access email
header does not unlock the API, and the token does not unlock the HTML pages.
Behind Cloudflare Access, an agent also sends a service token
(`CF-Access-Client-Id` / `CF-Access-Client-Secret`). Timestamps are UTC.

| Method & path | Does |
|---|---|
| `GET /todo/api/tasks` | all tasks (any depth); filters `q` (search), `status`, `project`, `external_id`, `parent_id`, `updated_since` |
| `GET /todo/api/tasks/<id>` or `/tasks/ext/<external_id>` | one task |
| `POST /todo/api/tasks` | create one (import fields); upserts if `external_id` exists → 201 / 200 |
| `PATCH /todo/api/tasks/<id>` or `/tasks/ext/<external_id>` | update; `null` clears `notes`, `due`, `url`, `type`, `minutes`, `project`, `parent`, `external_id`; `status`/`done`, `focused` |
| `DELETE /todo/api/tasks/<id>` or `/tasks/ext/<external_id>` | delete (with sub-tasks) → 204 |
| `POST /todo/api/import[?project=NAME]` | bulk upsert: JSON body, or CSV / lines as text → `{created, updated, unchanged, items}` |
| `GET /todo/api/projects` | projects |
| `GET /todo/api/reports`, `/todo/api/reports/<YYYY-MM>` | archived monthly reports (summary list / full snapshot + Markdown) |

Task JSON: `id, external_id, title, notes, status, priority, due, url, type,
minutes, project, project_id, parent_id, parent_external_id, focused, recur,
period_start, period_end, subtasks {done, total}, created_at, updated_at`.
Validation failures return `400 {"error", "errors": [{"row", "error"}]}`.

```bash
curl -H "Authorization: Bearer $TOKEN" \
     -H "CF-Access-Client-Id: $CF_ID" -H "CF-Access-Client-Secret: $CF_SECRET" \
     -X PATCH -H 'Content-Type: application/json' -d '{"status": "done"}' \
     https://todo.example.com/todo/api/tasks/ext/s3-illustrated
```

To keep another tracker in sync: push with `POST /import` (idempotent), pull
ticks with `GET /tasks?updated_since=<last sync>`. Deletions are not reported by
`updated_since`; compare the `external_id` sets if you need them.

**Authentication.** The app has no login of its own. It is meant to run on
`127.0.0.1`, or behind an authenticating reverse proxy:

- With `TODO_WEB_ALLOWED_EMAIL` set, every page request must carry the
  `Cf-Access-Authenticated-User-Email` header with that address (as injected by
  Cloudflare Access), or it gets `403`.
- `todo web` refuses to listen on a non-local `--host` unless
  `TODO_WEB_ALLOWED_EMAIL` is set.
- POSTs with an `Origin` header from another host are rejected.
- The JSON API needs its own bearer token (`TODO_WEB_API_TOKEN_FILE`); see
  [SECURITY.md](SECURITY.md).

### Deploying behind Cloudflare Access

Example for `https://todo.example.com/todo/`; templates are in [`deploy/`](deploy/).

1. **Cloudflare Access** (Zero Trust dashboard): create a self-hosted application
   for your hostname with path `/todo/*` and `/todo`, and an Allow policy for your
   email. For API clients, add a **Service Auth** policy with a service token. Do
   this *before* routing traffic: without Access in front, anyone could send the
   email header themselves.
2. **Settings** in `~/.config/my-todo/config.env` (mode 600):
   `TODO_WEB_ALLOWED_EMAIL=you@example.com` and, for the API,
   `TODO_WEB_API_TOKEN_FILE=~/.config/my-todo/api-token`.
3. **Run the server** as a service: [`deploy/launchd-web.plist.example`](deploy/launchd-web.plist.example)
   (macOS) or [`deploy/my-todo-web.service.example`](deploy/my-todo-web.service.example) (systemd).
4. **Route the path** with cloudflared: [`deploy/cloudflared-ingress.yml.example`](deploy/cloudflared-ingress.yml.example).
5. **Monthly reports** on the 1st: [`deploy/launchd-report.plist.example`](deploy/launchd-report.plist.example)
   or a cron line `5 6 1 * * todo report generate`.

---

## Study tracking

`todo study` tracks progress through structured curricula loaded from
YAML files bundled at `todo/study/plans/`. Each subject is a tree of
topics → subtopics with a stable `id`, an `estimated_days` budget, and
optional bullet-point notes about what to study.

```bash
todo study subjects                      # list all curricula with done/total
todo study tui                           # launch the four-screen TUI
todo study reset cpp.basics.types        # reset a topic back to pending
todo study import                        # one-shot import from the legacy
                                         # study_tracking SQLite database
```

The TUI screens are: Subject list → Topic list → Subtopic list →
Detail. Inside, `j`/`k` move the cursor, `Enter`/`l` drills in,
`h`/`b`/`Esc` goes back, `m` cycles the status (`pending` → `in_progress`
→ `done` → `pending`), and `t` pushes the current topic into the
my-todo task list as `Study: <title>` with a due date of
`today + estimated_days`. Create the receiving project once with:

```bash
todo project add study
```

Progress lives in the same SQLite database as the rest of my-todo
(`~/.local/share/my-todo/todo.db`) under the `study_progress` and
`study_history` tables. The `Detail` screen shows per-round history,
average days per round, and an efficiency ratio against the estimate.

To add a new subject, drop a YAML file into `todo/study/plans/`:

```yaml
subject: "My Subject"
id: mysubject
description: "..."
topics:
  - id: mysubject.topic1
    title: "First Topic"
    estimated_days: 5
    subtopics:
      - id: mysubject.topic1.part1
        title: "Part One"
        estimated_days: 2
        description:
          - "Bullet describing what to study"
```

Renaming `title` is safe; changing `id` resets that item's progress.

---

## Google Calendar setup

1. Go to [Google Cloud Console](https://console.cloud.google.com/), create a project, and enable the **Google Calendar API**.
2. Create **OAuth 2.0 Desktop** credentials and download the JSON file.
3. Save it as `~/.config/my-todo/credentials/oauth_client.json` (or set `TODO_GCAL_CREDENTIALS_DIR`).
4. Run `todo remind <id> "..."` — a browser window opens for OAuth on first use. The token is saved next to it as `token.json` (mode 600).

---

## Project layout

```
todo/
  cli.py            # click commands
  db.py             # SQLite connection and schema
  models.py         # Task, Project, TimeEntry dataclasses
  tasks.py          # CRUD and recurrence lifecycle
  recurrence.py     # Pattern parsing and period math
  time_tracking.py  # start/stop/log
  stats.py          # aggregate statistics and streak calculation
  agenda.py         # pending tasks scheduled per day (web calendar)
  plan.py           # daily plan: ask the claude CLI what to do today
  formatting.py     # ANSI-colored table/tree output (stdlib only)
  tui.py            # Textual TUI
  dashboard.py      # Data-fetch helpers for the unified dashboard
  dashboard_tui.py  # Read-only dashboard Textual screen
  calendar_sync.py  # Google Calendar OAuth and event creation
  web/              # Flask web UI ('todo web'): __init__.py, templates/, static/
  study/
    loader.py       # YAML curriculum loader
    models.py       # Subject, Topic, Progress dataclasses
    progress.py     # study_progress / study_history persistence
    tui.py          # Study tracker Textual TUI
    todo_link.py    # Push a topic into the my-todo task list
    migrate.py      # Import from legacy study_tracking SQLite DB
    plans/*.yaml    # Bundled curricula
```

Database: `~/.local/share/my-todo/todo.db`

---

## Dependencies

| Package | Purpose |
|---------|---------|
| `click>=8.1` | CLI framework |
| `Flask>=3.0` | Web UI |
| `markdown-it-py`, `mdit-py-plugins`, `linkify-it-py` | Markdown notes in the web UI |
| `textual>=0.47.0` | Terminal UI |
| `google-api-python-client>=2.120` | Google Calendar API |
| `google-auth-oauthlib>=1.2` | OAuth 2.0 flow |
| `pyyaml>=6.0` | Load study curricula from YAML |
