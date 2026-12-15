"""Round-trip tests for migrate(): copies legacy study_tracking schema
into my-todo's study_progress / study_history tables."""

import sqlite3
from pathlib import Path

import pytest

from todo.db import init_db
from todo.study.migrate import migrate


LEGACY_SCHEMA = """
CREATE TABLE progress (
    topic_id TEXT PRIMARY KEY,
    subject_id TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    last_studied_at TEXT,
    session_started_at TEXT,
    times_studied INTEGER NOT NULL DEFAULT 0,
    notes TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE study_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    topic_id TEXT NOT NULL,
    round_num INTEGER NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT NOT NULL,
    days_spent REAL NOT NULL,
    notes_snapshot TEXT
);
"""


def _make_legacy(tmp_path: Path) -> Path:
    p = tmp_path / "old_study.db"
    conn = sqlite3.connect(str(p))
    conn.executescript(LEGACY_SCHEMA)
    conn.execute(
        "INSERT INTO progress (topic_id, subject_id, status, times_studied) "
        "VALUES ('cpp.a', 'cpp', 'done', 2)"
    )
    conn.execute(
        "INSERT INTO progress (topic_id, subject_id, status) "
        "VALUES ('cpp.b', 'cpp', 'in_progress')"
    )
    conn.execute(
        "INSERT INTO study_history "
        "(topic_id, round_num, started_at, finished_at, days_spent) "
        "VALUES ('cpp.a', 1, '2025-01-01', '2025-01-03', 2.0)"
    )
    conn.execute(
        "INSERT INTO study_history "
        "(topic_id, round_num, started_at, finished_at, days_spent) "
        "VALUES ('cpp.a', 2, '2025-01-10', '2025-01-12', 2.0)"
    )
    conn.commit()
    conn.close()
    return p


def _new_target() -> sqlite3.Connection:
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    init_db(c)
    return c


def test_migrate_copies_rows(tmp_path):
    legacy = _make_legacy(tmp_path)
    target = _new_target()
    p, h = migrate(legacy, target)
    assert p == 2
    assert h == 2
    rows = target.execute("SELECT topic_id, status FROM study_progress").fetchall()
    assert {(r["topic_id"], r["status"]) for r in rows} == {
        ("cpp.a", "done"),
        ("cpp.b", "in_progress"),
    }
    n_hist = target.execute("SELECT COUNT(*) FROM study_history").fetchone()[0]
    assert n_hist == 2


def test_migrate_idempotent(tmp_path):
    legacy = _make_legacy(tmp_path)
    target = _new_target()
    migrate(legacy, target)
    p2, h2 = migrate(legacy, target)
    assert p2 == 0
    assert h2 == 0


def test_migrate_missing_db_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        migrate(tmp_path / "nope.db", _new_target())
