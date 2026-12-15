"""What was completed in a day / week / month / year (local time)."""

import sqlite3
import time
from datetime import date

import pytest

from todo.db import init_db
from todo.history import get_history, period_bounds, shift_ref
from todo.tasks import create_project, create_task


@pytest.fixture
def tz(monkeypatch):
    def set_tz(name: str):
        monkeypatch.setenv("TZ", name)
        time.tzset()
    set_tz("UTC")
    yield set_tz
    monkeypatch.undo()
    time.tzset()


def _conn():
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    init_db(c)
    return c


def _done(c, title, completed_at, **kw):
    t = create_task(c, title=title, **kw)
    c.execute("UPDATE tasks SET status='done', completed_at=? WHERE id=?", (completed_at, t.id))
    c.commit()
    return t


def _recur_done(c, title, completed_at, project_id=None, time_s=0):
    c.execute("""INSERT INTO recur_completions
                 (anchor_id, project_id, title, recur_pattern, period_start, period_end, completed_at, time_s)
                 VALUES (1, ?, ?, 'daily', '2026-11-01', '2026-11-01', ?, ?)""",
              (project_id, title, completed_at, time_s))
    c.commit()


# --- periods ------------------------------------------------------------------

@pytest.mark.parametrize("period,ref,start,end", [
    ("day", date(2026, 11, 25), date(2026, 11, 25), date(2026, 11, 26)),
    ("week", date(2026, 11, 25), date(2026, 11, 23), date(2026, 11, 30)),   # Mon..Sun
    ("week", date(2026, 11, 23), date(2026, 11, 23), date(2026, 11, 30)),
    ("month", date(2026, 12, 9), date(2026, 12, 1), date(2027, 1, 1)),
    ("year", date(2026, 5, 5), date(2026, 1, 1), date(2027, 1, 1)),
])
def test_period_bounds(period, ref, start, end):
    assert period_bounds(period, ref) == (start, end)


def test_period_bounds_rejects_unknown():
    with pytest.raises(ValueError):
        period_bounds("decade", date(2026, 1, 1))


@pytest.mark.parametrize("period,n,expected", [
    ("day", -1, date(2026, 3, 30)),
    ("week", -1, date(2026, 3, 24)),
    ("month", -1, date(2026, 2, 28)),   # clamps to month length
    ("month", 1, date(2026, 4, 30)),
    ("year", -1, date(2025, 3, 31)),
])
def test_shift_ref(period, n, expected):
    assert shift_ref(period, date(2026, 3, 31), n) == expected


# --- completions --------------------------------------------------------------

def test_history_lists_one_shot_and_recurrent_in_range(tz):
    c = _conn()
    p = create_project(c, "AI")
    _done(c, "In week", "2026-11-24 10:00:00", project_id=p.id)
    _done(c, "Before week", "2026-11-22 23:59:59")
    _done(c, "After week", "2026-11-30 00:00:00")
    _recur_done(c, "Daily read", "2026-11-25 07:00:00", project_id=p.id)
    create_task(c, title="Still pending")
    h = get_history(c, "week", date(2026, 11, 25))
    assert [i.title for i in h.items] == ["In week", "Daily read"]
    assert h.items[0].project == "AI" and h.items[0].kind == "task"
    assert h.items[1].kind == "recurrent"
    assert h.label == "Week of Mon 23 Nov 2026"


def test_history_uses_local_day_boundaries(tz):
    tz("Europe/London")  # BST (UTC+1) in summer
    c = _conn()
    _done(c, "Late night", "2026-07-14 23:30:00")  # 00:30 on the 15th, London time
    assert [i.title for i in get_history(c, "day", date(2026, 7, 15)).items] == ["Late night"]
    assert get_history(c, "day", date(2026, 7, 14)).items == []
    assert get_history(c, "day", date(2026, 7, 15)).items[0].when.hour == 0


def test_history_includes_parent_title_and_project_filter(tz):
    c = _conn()
    a, b = create_project(c, "A"), create_project(c, "B")
    sec = create_task(c, title="Section", project_id=a.id)
    _done(c, "Item", "2026-11-25 09:00:00", project_id=a.id, parent_id=sec.id)
    _done(c, "Other", "2026-11-25 09:00:00", project_id=b.id)
    _recur_done(c, "B habit", "2026-11-25 08:00:00", project_id=b.id)
    h = get_history(c, "day", date(2026, 11, 25), project_id=a.id)
    assert [i.title for i in h.items] == ["Item"]
    assert h.items[0].parent_title == "Section"


def test_history_tracked_time_and_previous_count(tz):
    c = _conn()
    t = _done(c, "Worked", "2026-11-25 12:00:00")
    c.execute("INSERT INTO time_entries (task_id, started_at, stopped_at, duration_s) VALUES (?, ?, ?, ?)",
              (t.id, "2026-11-25T09:00:00", "2026-11-25T10:00:00", 3600))
    c.execute("INSERT INTO time_entries (task_id, started_at, stopped_at, duration_s) VALUES (?, ?, ?, ?)",
              (t.id, "2026-11-20T09:00:00", "2026-11-20T09:30:00", 1800))  # other day
    _recur_done(c, "Habit", "2026-11-25 07:00:00", time_s=600)
    _done(c, "Yesterday", "2026-11-24 12:00:00")
    c.commit()
    h = get_history(c, "day", date(2026, 11, 25))
    assert h.tracked_s == 3600 + 600
    assert h.items[1].time_s == 5400  # the task's total logged time
    assert h.previous_count == 1


def test_history_by_day_counts(tz):
    c = _conn()
    _done(c, "a", "2026-11-23 09:00:00")
    _done(c, "b", "2026-11-23 10:00:00")
    _done(c, "c", "2026-11-25 10:00:00")
    h = get_history(c, "week", date(2026, 11, 25))
    assert h.by_day[date(2026, 11, 23)] == 2 and h.by_day[date(2026, 11, 25)] == 1
