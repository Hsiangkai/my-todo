"""Tests for study_* tables added to the shared my-todo database."""

import sqlite3

from todo.db import init_db


def _make_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    init_db(conn)
    return conn


def test_study_progress_table_exists():
    conn = _make_conn()
    cols = {row[1] for row in conn.execute("PRAGMA table_info(study_progress)")}
    assert {
        "topic_id", "subject_id", "status",
        "last_studied_at", "session_started_at",
        "times_studied", "notes", "created_at", "updated_at",
    }.issubset(cols)


def test_study_progress_topic_id_is_primary_key():
    conn = _make_conn()
    conn.execute(
        "INSERT INTO study_progress (topic_id, subject_id) VALUES ('cpp.basics', 'cpp')"
    )
    with pytest_raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO study_progress (topic_id, subject_id) VALUES ('cpp.basics', 'cpp')"
        )


def test_study_progress_status_check_constraint():
    conn = _make_conn()
    with pytest_raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO study_progress (topic_id, subject_id, status) "
            "VALUES ('cpp.x', 'cpp', 'bogus')"
        )


def test_study_progress_default_status_pending():
    conn = _make_conn()
    conn.execute(
        "INSERT INTO study_progress (topic_id, subject_id) VALUES ('cpp.x', 'cpp')"
    )
    row = conn.execute(
        "SELECT status, times_studied FROM study_progress WHERE topic_id = 'cpp.x'"
    ).fetchone()
    assert row["status"] == "pending"
    assert row["times_studied"] == 0


def test_study_history_table_exists():
    conn = _make_conn()
    cols = {row[1] for row in conn.execute("PRAGMA table_info(study_history)")}
    assert {
        "id", "topic_id", "round_num",
        "started_at", "finished_at", "days_spent", "notes_snapshot",
    }.issubset(cols)


def test_study_init_idempotent():
    conn = _make_conn()
    init_db(conn)  # second call must not raise
    init_db(conn)


def test_study_tables_isolated_from_tasks():
    """The study schema must not interfere with the existing tasks pipeline."""
    conn = _make_conn()
    conn.execute("INSERT INTO tasks (title) VALUES ('regular task')")
    conn.commit()
    n = conn.execute("SELECT COUNT(*) FROM tasks").fetchone()[0]
    assert n == 1


# --- helper to keep pytest import minimal ------------------------------------

import pytest

pytest_raises = pytest.raises
