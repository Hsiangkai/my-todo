"""agenda.agenda_between(): what is scheduled on each day of a date range."""

import sqlite3
from datetime import date

import pytest

from todo.agenda import agenda_between
from todo.db import init_db
from todo.tasks import create_project, create_task, mark_done

TODAY = date(2026, 12, 16)


@pytest.fixture
def conn():
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys = ON")
    init_db(c)
    yield c
    c.close()


def _titles(agenda, day):
    return [e.task.title for e in agenda.get(day, [])]


def test_one_shot_task_on_due_date(conn):
    create_task(conn, "Dentist", due_date="2026-12-20")
    create_task(conn, "No date")
    a = agenda_between(conn, date(2026, 12, 1), date(2027, 1, 1), today=TODAY)
    assert _titles(a, date(2026, 12, 20)) == ["Dentist"]
    assert sum(len(v) for v in a.values()) == 1


def test_done_tasks_excluded(conn):
    t = create_task(conn, "Finished", due_date="2026-12-20")
    mark_done(conn, t.id)
    assert agenda_between(conn, date(2026, 12, 1), date(2027, 1, 1), today=TODAY) == {}


def test_range_end_is_exclusive(conn):
    create_task(conn, "Edge", due_date="2027-01-01")
    assert agenda_between(conn, date(2026, 12, 1), date(2027, 1, 1), today=TODAY) == {}


def test_overdue_task_also_listed_today(conn):
    create_task(conn, "Late", due_date="2026-12-10")
    a = agenda_between(conn, date(2026, 12, 1), date(2027, 1, 1), today=TODAY)
    assert [e.overdue for e in a[date(2026, 12, 10)]] == [True]
    assert _titles(a, TODAY) == ["Late"] and a[TODAY][0].overdue


def test_recurrent_window_projected_forward(conn):
    create_task(conn, "Review", recur_pattern="weekly",
                period_start="2026-12-14", period_end="2026-12-20")
    a = agenda_between(conn, date(2026, 12, 14), date(2026, 12, 28), today=TODAY)
    # Every day of this week's window and of next week's projected window.
    assert all(_titles(a, date(2026, 12, d)) == ["Review"] for d in range(14, 28))
    assert not any(e.overdue for v in a.values() for e in v)


def test_daily_recurrent_every_future_day(conn):
    create_task(conn, "Exercise", recur_pattern="daily",
                period_start="2026-12-16", period_end="2026-12-16")
    a = agenda_between(conn, date(2026, 12, 1), date(2027, 1, 1), today=TODAY)
    assert sorted(a) == [date(2026, 12, d) for d in range(16, 32)]


def test_overdue_recurrent_skips_missed_windows(conn):
    create_task(conn, "Water plants", recur_pattern="3d",
                period_start="2026-12-01", period_end="2026-12-03")
    a = agenda_between(conn, date(2026, 12, 1), date(2026, 12, 25), today=TODAY)
    # The stale instance is shown on its own window (overdue) ...
    assert all(a[date(2026, 12, d)][0].overdue for d in (1, 2, 3))
    # ... missed windows are skipped ...
    assert _titles(a, date(2026, 12, 8)) == []
    # ... today shows it once, as overdue; later windows continue from today's.
    assert len(a[TODAY]) == 1 and a[TODAY][0].overdue
    assert _titles(a, date(2026, 12, 20)) == ["Water plants"]
    assert not a[date(2026, 12, 20)][0].overdue


def test_project_filter(conn):
    p = create_project(conn, "Home")
    create_task(conn, "Home task", project_id=p.id, due_date="2026-12-20")
    create_task(conn, "Other", due_date="2026-12-20")
    a = agenda_between(conn, date(2026, 12, 1), date(2027, 1, 1), today=TODAY, project_id=p.id)
    assert _titles(a, date(2026, 12, 20)) == ["Home task"]


def test_sorted_by_priority(conn):
    create_task(conn, "Low", priority=3, due_date="2026-12-20")
    create_task(conn, "High", priority=1, due_date="2026-12-20")
    a = agenda_between(conn, date(2026, 12, 20), date(2026, 12, 21), today=TODAY)
    assert _titles(a, date(2026, 12, 20)) == ["High", "Low"]
