import sqlite3

import pytest

from todo.db import init_db
from todo.study.models import Progress, StudyHistory, TopicStats
from todo.study.progress import (
    count_done,
    get_or_create_progress,
    get_subject_progress,
    get_topic_history,
    get_topic_stats,
    update_status,
)


@pytest.fixture
def conn() -> sqlite3.Connection:
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys = ON")
    init_db(c)
    yield c
    c.close()


def test_get_or_create_creates_pending(conn):
    p = get_or_create_progress(conn, "test.alpha", "test")
    assert isinstance(p, Progress)
    assert p.status == "pending"
    assert p.times_studied == 0


def test_get_or_create_idempotent(conn):
    get_or_create_progress(conn, "test.alpha", "test")
    get_or_create_progress(conn, "test.alpha", "test")
    n = conn.execute(
        "SELECT COUNT(*) FROM study_progress WHERE topic_id = ?", ("test.alpha",)
    ).fetchone()[0]
    assert n == 1


def test_in_progress_sets_session_started_at(conn):
    get_or_create_progress(conn, "test.alpha", "test")
    p = update_status(conn, "test.alpha", "in_progress")
    assert p.status == "in_progress"
    assert p.session_started_at is not None
    assert p.times_studied == 0


def test_done_clears_session_and_increments(conn):
    get_or_create_progress(conn, "test.alpha", "test")
    update_status(conn, "test.alpha", "in_progress")
    p = update_status(conn, "test.alpha", "done")
    assert p.status == "done"
    assert p.session_started_at is None
    assert p.times_studied == 1


def test_done_writes_history_row(conn):
    get_or_create_progress(conn, "test.alpha", "test")
    update_status(conn, "test.alpha", "in_progress")
    update_status(conn, "test.alpha", "done")
    history = get_topic_history(conn, "test.alpha")
    assert len(history) == 1
    h = history[0]
    assert isinstance(h, StudyHistory)
    assert h.round_num == 1
    assert h.days_spent >= 0.0


def test_done_twice_writes_two_history_rows(conn):
    get_or_create_progress(conn, "test.alpha", "test")
    update_status(conn, "test.alpha", "in_progress")
    update_status(conn, "test.alpha", "done")
    update_status(conn, "test.alpha", "pending")
    update_status(conn, "test.alpha", "in_progress")
    update_status(conn, "test.alpha", "done")
    history = get_topic_history(conn, "test.alpha")
    assert [h.round_num for h in history] == [1, 2]


def test_pending_after_done_does_not_log(conn):
    get_or_create_progress(conn, "test.alpha", "test")
    update_status(conn, "test.alpha", "in_progress")
    update_status(conn, "test.alpha", "done")
    update_status(conn, "test.alpha", "pending")
    assert len(get_topic_history(conn, "test.alpha")) == 1


def test_abandoned_round_no_history(conn):
    get_or_create_progress(conn, "test.alpha", "test")
    update_status(conn, "test.alpha", "in_progress")
    update_status(conn, "test.alpha", "pending")
    assert get_topic_history(conn, "test.alpha") == []


def test_subject_scoped_progress(conn):
    get_or_create_progress(conn, "test.alpha", "test")
    get_or_create_progress(conn, "test.beta", "test")
    get_or_create_progress(conn, "other.x", "other")
    prog = get_subject_progress(conn, "test")
    assert set(prog) == {"test.alpha", "test.beta"}


def test_count_done(conn):
    for tid in ["a", "b", "c"]:
        get_or_create_progress(conn, f"test.{tid}", "test")
    update_status(conn, "test.a", "in_progress")
    update_status(conn, "test.a", "done")
    update_status(conn, "test.b", "in_progress")
    update_status(conn, "test.b", "done")
    assert count_done(conn, "test") == (2, 3)


def test_topic_stats_no_history(conn):
    get_or_create_progress(conn, "test.alpha", "test")
    s = get_topic_stats(conn, "test.alpha", estimated_days=5)
    assert isinstance(s, TopicStats)
    assert s.rounds_completed == 0
    assert s.efficiency_ratio is None


def test_topic_stats_in_progress(conn):
    get_or_create_progress(conn, "test.alpha", "test")
    update_status(conn, "test.alpha", "in_progress")
    s = get_topic_stats(conn, "test.alpha", estimated_days=3)
    assert s.status == "in_progress"
    assert s.last_started_at is not None
    assert s.current_session_days >= 0.0


def test_topic_stats_after_completion(conn):
    get_or_create_progress(conn, "test.alpha", "test")
    update_status(conn, "test.alpha", "in_progress")
    update_status(conn, "test.alpha", "done")
    s = get_topic_stats(conn, "test.alpha", estimated_days=3)
    assert s.rounds_completed == 1
    assert s.last_finished_at is not None
