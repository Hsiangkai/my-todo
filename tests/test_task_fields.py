"""url / task_type / est_minutes / external_id columns on tasks."""

import sqlite3

import pytest

from todo.db import init_db
from todo.tasks import (
    clear_task_fields, create_task, get_task, get_task_by_external_id, update_task,
)


def _conn() -> sqlite3.Connection:
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    init_db(c)
    return c


def test_create_task_with_new_fields():
    c = _conn()
    t = create_task(c, title="Read paper", url="https://example.com/p.pdf",
                    task_type="paper", est_minutes=25, external_id="3.2-attention")
    assert (t.url, t.task_type, t.est_minutes, t.external_id) == (
        "https://example.com/p.pdf", "paper", 25, "3.2-attention")


def test_new_fields_default_to_none():
    c = _conn()
    t = create_task(c, title="Plain")
    assert (t.url, t.task_type, t.est_minutes, t.external_id) == (None, None, None, None)


def test_update_and_clear_new_fields():
    c = _conn()
    create_task(c, title="T")
    update_task(c, 1, url="https://a.example", task_type="video", est_minutes=10,
                external_id="x-1")
    t = get_task(c, 1)
    assert (t.url, t.task_type, t.est_minutes, t.external_id) == (
        "https://a.example", "video", 10, "x-1")
    clear_task_fields(c, 1, ["url", "task_type", "est_minutes"])
    t = get_task(c, 1)
    assert (t.url, t.task_type, t.est_minutes) == (None, None, None)
    assert t.external_id == "x-1"


def test_external_id_is_unique():
    c = _conn()
    create_task(c, title="A", external_id="dup")
    with pytest.raises(sqlite3.IntegrityError):
        create_task(c, title="B", external_id="dup")


def test_many_tasks_without_external_id_allowed():
    c = _conn()
    create_task(c, title="A")
    create_task(c, title="B")
    assert get_task(c, 2).external_id is None


def test_get_task_by_external_id():
    c = _conn()
    create_task(c, title="A", external_id="sec-1")
    assert get_task_by_external_id(c, "sec-1").title == "A"
    assert get_task_by_external_id(c, "nope") is None


def test_migration_adds_columns_to_old_db():
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    # Old schema: tasks table without the new columns.
    c.executescript("""
        CREATE TABLE projects (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL UNIQUE, desc TEXT);
        CREATE TABLE tasks (
            id INTEGER PRIMARY KEY AUTOINCREMENT, project_id INTEGER, parent_id INTEGER,
            title TEXT NOT NULL, notes TEXT, status TEXT NOT NULL DEFAULT 'pending',
            priority INTEGER DEFAULT 2, due_date TEXT, recur_pattern TEXT,
            recur_anchor_id INTEGER, period_start TEXT, period_end TEXT, gcal_event_id TEXT,
            created_at TEXT NOT NULL DEFAULT (datetime('now')),
            updated_at TEXT NOT NULL DEFAULT (datetime('now')));
        INSERT INTO tasks (title) VALUES ('legacy');
    """)
    init_db(c)
    init_db(c)  # idempotent
    t = get_task(c, 1)
    assert t.title == "legacy" and t.url is None and t.external_id is None
