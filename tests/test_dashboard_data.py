"""Tests for data-fetching helpers used by the dashboard TUI."""

import sqlite3

import pytest

from todo.db import init_db
from todo.tasks import create_task, toggle_focus
from todo.time_tracking import start_timer
from todo.study.models import Subject, Topic
from todo.study.progress import get_or_create_progress, update_status


@pytest.fixture
def conn() -> sqlite3.Connection:
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    init_db(c)
    yield c
    c.close()


# --- get_focused_tasks --------------------------------------------------------

def test_focused_tasks(conn):
    from todo.dashboard import get_focused_tasks
    create_task(conn, title="Plain")
    f = create_task(conn, title="Starred")
    toggle_focus(conn, f.id)
    rows = get_focused_tasks(conn)
    assert [r.title for r in rows] == ["Starred"]


def test_focused_tasks_excludes_done(conn):
    from todo.dashboard import get_focused_tasks
    from todo.tasks import mark_done
    f = create_task(conn, title="Did it")
    toggle_focus(conn, f.id)
    mark_done(conn, f.id)
    assert get_focused_tasks(conn) == []


# --- get_active_timer ---------------------------------------------------------

def test_active_timer_none(conn):
    from todo.dashboard import get_active_timer
    assert get_active_timer(conn) is None


def test_active_timer_returns_task(conn):
    from todo.dashboard import get_active_timer
    t = create_task(conn, title="Working on it")
    start_timer(conn, t.id)
    info = get_active_timer(conn)
    assert info is not None
    assert info.task_title == "Working on it"
    assert info.duration_s >= 0


# --- study summaries ----------------------------------------------------------

def _sample_subject() -> Subject:
    return Subject(
        id="demo", title="Demo Subject", description="d",
        topics=[
            Topic(id="demo.a", title="A", estimated_days=2),
            Topic(id="demo.b", title="B", estimated_days=4),
        ],
    )


def test_in_progress_topics_empty(conn):
    from todo.dashboard import get_in_progress_topics
    assert get_in_progress_topics(conn, [_sample_subject()]) == []


def test_in_progress_topics_returns_started(conn):
    from todo.dashboard import get_in_progress_topics
    subj = _sample_subject()
    get_or_create_progress(conn, "demo.a", subj.id)
    update_status(conn, "demo.a", "in_progress")
    rows = get_in_progress_topics(conn, [subj])
    assert len(rows) == 1
    r = rows[0]
    assert r.subject_title == "Demo Subject"
    assert r.topic_title == "A"
    assert r.estimated_days == 2
    assert r.current_session_days >= 0.0


def test_in_progress_topics_skips_done(conn):
    from todo.dashboard import get_in_progress_topics
    subj = _sample_subject()
    get_or_create_progress(conn, "demo.a", subj.id)
    update_status(conn, "demo.a", "in_progress")
    update_status(conn, "demo.a", "done")
    assert get_in_progress_topics(conn, [subj]) == []


def test_subject_summaries_zero_progress(conn):
    from todo.dashboard import get_subject_summaries
    rows = get_subject_summaries(conn, [_sample_subject()])
    assert len(rows) == 1
    s = rows[0]
    assert s.title == "Demo Subject"
    assert s.done == 0
    assert s.total == 2  # 2 leaf topics
    assert s.percent == 0


def test_subject_summaries_with_progress(conn):
    from todo.dashboard import get_subject_summaries
    subj = _sample_subject()
    get_or_create_progress(conn, "demo.a", subj.id)
    update_status(conn, "demo.a", "in_progress")
    update_status(conn, "demo.a", "done")
    rows = get_subject_summaries(conn, [subj])
    assert rows[0].done == 1
    assert rows[0].percent == 50
