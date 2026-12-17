# CLAUDE.md — my-todo

## Project Overview

Python CLI TODO manager with SQLite storage, time tracking, recurrent tasks, and Google Calendar integration.

- **Binary:** `.venv/bin/todo` (always use full path in this project)
- **Database:** `~/.local/share/my-todo/todo.db` (XDG path, outside the repo; `TODO_DB` overrides)
- **Settings:** `~/.config/my-todo/config.env` (git-ignored, outside the repo; `todo/config.py`)
- **Python:** 3.10+
- **Install:** `pip install -e '.[dev]'` inside `.venv`

Machine-specific instructions (deployment targets, paths) belong in `CLAUDE.local.md`, which is git-ignored.

## Module Layout

```
todo/
  db.py             # get_connection(), init_db(), SCHEMA_SQL
  models.py         # Task, Project, TimeEntry, ActiveSession dataclasses
  recurrence.py     # parse_pattern(), next_period(), advance_to_current(), pattern_to_rrule()
  tasks.py          # Project + Task CRUD, mark_done() recurrence lifecycle
  time_tracking.py  # start_timer(), stop_timer(), get_log(), format_duration()
  timelog.py        # notify_start()/notify_stop(): optional best-effort sync to an external time tracker
  stats.py          # get_overall_stats(), get_project_stats(), get_streak_stats(), get_achievement_stats()
  agenda.py         # agenda_between(): pending tasks scheduled per day (web calendar)
  plan.py           # build_context(), run_claude(), generate_plan(), resolve_items(): daily plan via the claude CLI
  history.py        # period_bounds(), get_history(): completions per day/week/month/year (local time)
  reports.py        # build/generate_month_report(), list/get_report(): frozen monthly snapshots in `reports`
  formatting.py     # All print_*() display functions (stdlib only, no rich/colorama)
  cli.py            # All click commands — thin wrappers over the above modules
  dashboard.py      # Data helpers for the unified todo+study dashboard
  dashboard_tui.py  # Read-only dashboard Textual screen ('todo dashboard')
  calendar_sync.py  # Google Calendar OAuth + event creation (credentials in ~/.config/my-todo/credentials)
  config.py         # load ~/.config/my-todo/config.env into the environment (real env wins)
  importer.py       # parse_import() JSON/CSV/lines; apply_import() validate-all-then-upsert by external_id
  web/__init__.py   # Flask web UI under /todo ('todo web'); templates/, static/
  web/api.py        # JSON API under /todo/api (bearer token, TODO_WEB_API_TOKEN)
  web/markdown.py   # render_markdown() for notes (markdown-it, HTML disabled)
  study/
    models.py       # Subject, Topic, Progress, StudyHistory, TopicStats, TopicWithProgress
    loader.py       # load_subject(), load_all_subjects(), default_plans_dir()
    progress.py     # get_or_create_progress(), update_status(), get_topic_stats(), …
    todo_link.py    # push_topic() — direct call into todo.tasks.create_task
    migrate.py      # Import from legacy study_tracking SQLite DB
    tui.py          # Four-screen Textual TUI: Subject → Topic → Subtopic → Detail
    plans/*.yaml    # Bundled curricula (cpp, mlir_compiler, mlir_tutor)
```

## Database Schema

```sql
projects         (id, name, desc, position)   -- position: web UI group order, NULL = by name after ordered
tasks            (id, project_id, parent_id, title, notes, status, priority,
                  due_date, recur_pattern, recur_anchor_id, period_start,
                  period_end, gcal_event_id, focused, url, task_type, est_minutes,
                  external_id, completed_at, created_at, updated_at)
time_entries     (id, task_id, started_at, stopped_at, duration_s)
active_session   (id CHECK=1, task_id, started_at)   -- single-row enforced
recur_completions(id, anchor_id, title, recur_pattern, period_start, period_end, completed_at)
study_progress  (topic_id PK, subject_id, status, last_studied_at, session_started_at,
                 times_studied, notes, created_at, updated_at)
study_history   (id, topic_id, round_num, started_at, finished_at, days_spent, notes_snapshot)
reports         (id, kind, period, data, markdown, generated_at)  -- UNIQUE(kind, period); data = JSON snapshot
day_plans       (day PK, data, generated_at)  -- Claude's suggested tasks for a day (JSON)
```

Key constraints:
- `tasks.status` — `'pending'` | `'done'`
- `tasks.priority` — `1` (high) | `2` (normal) | `3` (low)
- `tasks.external_id` — optional stable key for imports/agent sync; partial UNIQUE index (NULLs allowed)
- `tasks.completed_at` — UTC time `mark_done()` set a one-shot task done (cleared by `mark_undone()`); rows done before the column existed were backfilled from `updated_at` (approximate). Recurrent completions use `recur_completions.completed_at`
- `tasks.task_type` — free text (read, video, code, paper, podcast, ...); `est_minutes` INTEGER
- `tasks.recur_anchor_id` — plain INTEGER, **no FK** (task rows are deleted on done; anchor survives as a logical chain key)
- `active_session.id CHECK(id=1)` — enforces at most one running timer
- `tasks.parent_id` CASCADE DELETE — deleting a task deletes all descendants
- `time_entries.task_id` CASCADE DELETE — deleting a task deletes its time entries

## Key Design Decisions

### Recurrent Task Lifecycle
Recurrent tasks have `period_start`/`period_end` defining their time window. On `todo done`:
1. A row is inserted into `recur_completions` (streak history)
2. A new task row is created for the next period
3. The completed instance is deleted (CASCADE removes its `time_entries`)

If a period is overdue (`period_end < today`), `advance_to_current()` fast-forwards past missed periods to the first window covering today.

`todo list` never auto-rolls over — reads are side-effect-free. Overdue recurrent tasks show `[OVERDUE]`.

### recur_anchor_id — Stable Chain Key
`recur_anchor_id` is NOT a FK reference. It stores the ID of the first task in a recurrence chain and is propagated to all future instances. This allows `recur_completions` to group all completions from the same chain for streak calculation, even though individual task rows are deleted.

### Time Tracking
- `todo start <id>` inserts an open `time_entries` row immediately (crash-safe), then upserts `active_session`
- `todo stop` computes `duration_s`, closes the open entry, deletes `active_session`
- Auto-stop: `start_timer()` always calls `_stop_session()` on any existing session first
- `todo log <id>` uses a recursive CTE to collect the full subtask tree, then sums `duration_s`
- `timelog.py` (optional, off unless `TODO_TIMELOG_URL` and `TODO_TIMELOG_TOKEN_FILE` are set) reports each start (`start_timer`) and stop (`stop_timer`, recurrent `mark_done` auto-stop) to an external time tracker. Best effort: 2s timeout, never raises/prints (TUIs). `tests/conftest.py` isolates tests from the user's config and services; keep it

### Streak Calculation (`stats.py`)
Streaks are computed from `recur_completions` ordered by `period_start`. A streak increments when consecutive completions have no gap (`curr.period_start == prev.period_end + 1 day`). Current streak resets to 0 if `today - last_completed_period_end > pattern_delta`.

## CLI Commands

```
todo project add <name> [--desc TEXT]
todo project list
todo project rm <name> [--force]

todo add <title> [--project NAME] [--parent ID] [--recur daily|weekly|<N>d]
                 [--priority 1|2|3] [--due YYYY-MM-DD] [--notes TEXT]
todo list [--project NAME] [--tree] [--all] [--status pending|done|all]
todo show <id>
todo done <id>
todo undone <id>          # revert a done task back to pending
todo delete <id>          # prompts; use --yes in scripts
todo edit <id> [--title TEXT] [--notes TEXT] [--due TEXT] [--priority 1|2|3] [--project NAME]

todo start <id>
todo stop
todo log <id>
todo stats [--project NAME]
todo import FILE [--project NAME]   # JSON / CSV / indented lines, upsert by external_id
todo query <words> [--project NAME] [--status pending|done|all] [--type T] [--priority N] [-n N]
todo report generate [--month YYYY-MM] [--all] [--force]   # default: last month
todo report list
todo report show [YYYY-MM]
todo plan generate [--date YYYY-MM-DD] [--force]   # ask the claude CLI what to finish today
todo history [day|week|month|year] [--date D] [--ago N] [--project NAME] [--list|--summary]

todo remind <id> "YYYY-MM-DD HH:MM" [--recur]

todo study tui                 # launch four-screen study TUI
todo study subjects            # list curricula with done/total counts
todo study reset <topic_id>    # reset a topic to pending
todo study import [--from PATH]  # import legacy study_tracking DB

todo dashboard                    # unified read-only overview (tasks + study)
todo web [--host H] [--port 8000] [--allowed-email E] [--api-token-file F]   # web UI at /todo/, API at /todo/api
```

## Google Calendar Setup

1. Create a project in Google Cloud Console, enable Calendar API
2. Create OAuth 2.0 Desktop credentials, download as `oauth_client.json`
3. Place at `~/.config/my-todo/credentials/oauth_client.json` (or `$TODO_GCAL_CREDENTIALS_DIR`)
4. First `todo remind` run opens browser for OAuth; writes `token.json` next to it (mode 600)

Scopes: `https://www.googleapis.com/auth/calendar`

## Web UI / Deployment

- `todo web` serves the Flask app under `/todo` (default 127.0.0.1:8000); see README "Deploying behind Cloudflare Access" and `deploy/*.example`
- Machine-specific deployment (URLs, service labels, ports, emails) belongs in git-ignored `CLAUDE.local.md`, never here
- `clear_task_fields()` in `tasks.py` NULLs nullable fields (`update_task()` ignores None)

## No personal data in the repository

- Personal or deployment-specific values (names, emails, domains, home paths, service labels, ports, tokens) go only in git-ignored files: `~/.config/my-todo/config.env`, `CLAUDE.local.md`
- Tests, fixtures, examples, screenshots and docs use placeholders (`example.com`, `you@example.com`) and demo data (`examples/sample-tasks.json`), never the real database
- Never read or print token files
- Before publishing, run `scripts/check_personal.sh` (patterns live in the git-ignored `.personal-patterns`)

## Development Notes

- All display logic lives in `formatting.py` — no print statements in other modules except CLI error output
- `db.py:init_db()` is idempotent (`CREATE TABLE IF NOT EXISTS`) — safe to call on every startup
- New columns are added by the `ALTER TABLE` migrations in `init_db()`; anything more invasive requires wiping `~/.local/share/my-todo/todo.db`
- `update_task()` in `tasks.py` uses an allowlist of field names — add new columns there when extending the schema
- Recurrence patterns: `daily`, `weekly`, `<N>d` (e.g. `3d`) — validated by `recurrence.parse_pattern()`
- Commit to git for every meaningful change — keep commits atomic, one logical change per commit, and separate refactors from feature/bug-fix work
