"""tasks.completed_at: when a one-shot task was marked done."""

import sqlite3

from todo.db import init_db
from todo.tasks import create_task, get_task, mark_done, mark_undone


def _conn():
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    init_db(c)
    return c


def test_mark_done_sets_completed_at_and_undone_clears_it():
    c = _conn()
    create_task(c, title="T")
    assert get_task(c, 1).completed_at is None
    mark_done(c, 1)
    done = get_task(c, 1).completed_at
    assert done is not None and done[:4] == "20" + done[2:4]
    mark_undone(c, 1)
    assert get_task(c, 1).completed_at is None


def test_migration_backfills_done_tasks_from_updated_at():
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    c.executescript("""
        CREATE TABLE tasks (
            id INTEGER PRIMARY KEY AUTOINCREMENT, project_id INTEGER, parent_id INTEGER,
            title TEXT NOT NULL, notes TEXT, status TEXT NOT NULL DEFAULT 'pending',
            priority INTEGER DEFAULT 2, due_date TEXT, recur_pattern TEXT,
            recur_anchor_id INTEGER, period_start TEXT, period_end TEXT, gcal_event_id TEXT,
            created_at TEXT NOT NULL DEFAULT (datetime('now')),
            updated_at TEXT NOT NULL DEFAULT (datetime('now')));
        INSERT INTO tasks (title, status, updated_at) VALUES ('old done', 'done', '2026-05-01 09:00:00');
        INSERT INTO tasks (title, status, updated_at) VALUES ('open', 'pending', '2026-05-02 09:00:00');
    """)
    init_db(c)
    assert get_task(c, 1).completed_at == "2026-05-01 09:00:00"
    assert get_task(c, 2).completed_at is None
    # idempotent: a later init_db must not overwrite real completion times
    c.execute("UPDATE tasks SET completed_at = '2026-06-01 10:00:00', updated_at = '2026-07-01 00:00:00' WHERE id = 1")
    init_db(c)
    assert get_task(c, 1).completed_at == "2026-06-01 10:00:00"
