import os
import sqlite3
from pathlib import Path

DB_PATH = Path.home() / ".local" / "share" / "my-todo" / "todo.db"

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS projects (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    name     TEXT NOT NULL UNIQUE,
    desc     TEXT,
    position INTEGER          -- user-defined display order; NULL = after ordered ones, by name
);

CREATE TABLE IF NOT EXISTS tasks (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id      INTEGER REFERENCES projects(id) ON DELETE SET NULL,
    parent_id       INTEGER REFERENCES tasks(id) ON DELETE CASCADE,
    title           TEXT NOT NULL,
    notes           TEXT,
    status          TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending', 'done')),
    priority        INTEGER DEFAULT 2 CHECK(priority IN (1, 2, 3)),
    due_date        TEXT,
    recur_pattern   TEXT,
    recur_anchor_id INTEGER,  -- logical chain ID; no FK (task rows are deleted on done)
    period_start    TEXT,
    period_end      TEXT,
    gcal_event_id   TEXT,
    focused         INTEGER NOT NULL DEFAULT 0,
    url             TEXT,
    task_type       TEXT,     -- free-form kind: read, video, code, paper, podcast, ...
    est_minutes     INTEGER,
    external_id     TEXT,     -- stable key for imports/sync; unique when set
    completed_at    TEXT,     -- UTC time a one-shot task was marked done; NULL while pending
    created_at      TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at      TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_tasks_project ON tasks(project_id);
CREATE INDEX IF NOT EXISTS idx_tasks_parent  ON tasks(parent_id);
CREATE INDEX IF NOT EXISTS idx_tasks_status  ON tasks(status);
CREATE INDEX IF NOT EXISTS idx_tasks_anchor  ON tasks(recur_anchor_id);

CREATE TABLE IF NOT EXISTS time_entries (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id     INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
    started_at  TEXT NOT NULL,
    stopped_at  TEXT,
    duration_s  INTEGER
);

CREATE INDEX IF NOT EXISTS idx_time_entries_task ON time_entries(task_id);

CREATE TABLE IF NOT EXISTS active_session (
    id         INTEGER PRIMARY KEY CHECK(id = 1),
    task_id    INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
    started_at TEXT NOT NULL
);

-- Records each completed recurrent period (instances are deleted on done, so history lives here)
CREATE TABLE IF NOT EXISTS recur_completions (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    anchor_id    INTEGER NOT NULL,
    project_id   INTEGER,
    title        TEXT NOT NULL,
    recur_pattern TEXT NOT NULL,
    period_start TEXT NOT NULL,
    period_end   TEXT NOT NULL,
    completed_at TEXT NOT NULL DEFAULT (datetime('now')),
    time_s       INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_recur_completions_anchor ON recur_completions(anchor_id);

-- Study tracking: per-topic progress rows, keyed by stable YAML topic id.
CREATE TABLE IF NOT EXISTS study_progress (
    topic_id            TEXT PRIMARY KEY,
    subject_id          TEXT NOT NULL,
    status              TEXT NOT NULL DEFAULT 'pending'
                        CHECK(status IN ('pending', 'in_progress', 'done')),
    last_studied_at     TEXT,
    session_started_at  TEXT,
    times_studied       INTEGER NOT NULL DEFAULT 0,
    notes               TEXT,
    created_at          TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at          TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_study_progress_subject ON study_progress(subject_id);
CREATE INDEX IF NOT EXISTS idx_study_progress_status  ON study_progress(status);

-- One row per completed study round (topic moved to status='done').
CREATE TABLE IF NOT EXISTS study_history (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    topic_id        TEXT NOT NULL,
    round_num       INTEGER NOT NULL,
    started_at      TEXT NOT NULL,
    finished_at     TEXT NOT NULL,
    days_spent      REAL NOT NULL,
    notes_snapshot  TEXT
);

CREATE INDEX IF NOT EXISTS idx_study_history_topic ON study_history(topic_id);

-- Archived reports: a frozen snapshot (JSON) plus its Markdown rendering.
CREATE TABLE IF NOT EXISTS reports (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    kind         TEXT NOT NULL,              -- 'month'
    period       TEXT NOT NULL,              -- 'YYYY-MM'
    data         TEXT NOT NULL,
    markdown     TEXT NOT NULL,
    generated_at TEXT NOT NULL,
    UNIQUE(kind, period)
);

-- Daily plans: Claude's suggested tasks for a day (JSON), see plan.py.
CREATE TABLE IF NOT EXISTS day_plans (
    day          TEXT PRIMARY KEY,           -- 'YYYY-MM-DD' (local)
    data         TEXT NOT NULL,
    generated_at TEXT NOT NULL
);
"""


def db_path() -> Path:
    """TODO_DB if set (e.g. in the config file), else the default XDG location."""
    override = os.environ.get("TODO_DB")
    return Path(override).expanduser() if override else DB_PATH


def get_connection() -> sqlite3.Connection:
    path = db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    conn.execute("PRAGMA foreign_keys = ON")
    conn.row_factory = sqlite3.Row
    return conn


def init_db(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA_SQL)
    # Safe migrations: add new columns if they don't exist yet
    cols = {row[1] for row in conn.execute("PRAGMA table_info(recur_completions)")}
    if "time_s" not in cols:
        conn.execute("ALTER TABLE recur_completions ADD COLUMN time_s INTEGER NOT NULL DEFAULT 0")
    if "project_id" not in cols:
        conn.execute("ALTER TABLE recur_completions ADD COLUMN project_id INTEGER")
    project_cols = {row[1] for row in conn.execute("PRAGMA table_info(projects)")}
    if "position" not in project_cols:
        conn.execute("ALTER TABLE projects ADD COLUMN position INTEGER")
    task_cols = {row[1] for row in conn.execute("PRAGMA table_info(tasks)")}
    if "focused" not in task_cols:
        conn.execute("ALTER TABLE tasks ADD COLUMN focused INTEGER NOT NULL DEFAULT 0")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_tasks_focused ON tasks(focused)")
    for col, decl in (("url", "TEXT"), ("task_type", "TEXT"),
                      ("est_minutes", "INTEGER"), ("external_id", "TEXT")):
        if col not in task_cols:
            conn.execute(f"ALTER TABLE tasks ADD COLUMN {col} {decl}")
    if "completed_at" not in task_cols:
        conn.execute("ALTER TABLE tasks ADD COLUMN completed_at TEXT")
        # Best available estimate for tasks completed before the column existed.
        conn.execute("UPDATE tasks SET completed_at = updated_at WHERE status = 'done'")
    conn.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_tasks_external_id "
        "ON tasks(external_id) WHERE external_id IS NOT NULL"
    )
    conn.commit()
