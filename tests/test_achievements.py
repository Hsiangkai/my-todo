"""Achievement / productivity metrics for `todo stats` and the web Stats page."""

import sqlite3
import time
from datetime import date

import pytest

from todo.db import init_db
from todo.stats import get_achievement_stats
from todo.tasks import create_project, create_task

TODAY = date(2026, 11, 25)  # a Wednesday


@pytest.fixture(autouse=True)
def utc(monkeypatch):
    monkeypatch.setenv("TZ", "UTC")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


def _conn():
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    init_db(c)
    return c


def _done(c, title, at, created="2026-11-01 09:00:00", **kw):
    t = create_task(c, title=title, **kw)
    c.execute("UPDATE tasks SET status='done', completed_at=?, created_at=? WHERE id=?",
              (at, created, t.id))
    c.commit()
    return t


def _session(c, task_id, start, secs):
    c.execute("INSERT INTO time_entries (task_id, started_at, stopped_at, duration_s) "
              "VALUES (?, ?, datetime(?, '+' || ? || ' seconds'), ?)", (task_id, start, start, secs, secs))
    c.commit()


def test_empty_database():
    s = get_achievement_stats(_conn(), today=TODAY)
    assert s["completed"]["today"] == 0
    assert s["streak"] == {"current": 0, "longest": 0, "longest_end": None}
    assert s["quality"]["completion_rate"] is None
    assert s["time"]["sessions"] == 0


def test_completed_counts_by_period_and_trend():
    c = _conn()
    _done(c, "today", "2026-11-25 08:00:00")
    _done(c, "mon", "2026-11-23 08:00:00")
    _done(c, "last week", "2026-11-18 08:00:00")
    _done(c, "last month", "2026-10-05 08:00:00")
    _done(c, "last year", "2025-12-31 08:00:00")
    c.execute("""INSERT INTO recur_completions (anchor_id, title, recur_pattern, period_start,
                 period_end, completed_at) VALUES (1, 'habit', 'daily', '2026-11-25', '2026-11-25',
                 '2026-11-25 07:00:00')""")
    c.commit()
    s = get_achievement_stats(c, today=TODAY)["completed"]
    assert (s["today"], s["week"], s["month"], s["year"], s["all_time"]) == (2, 3, 4, 5, 6)
    assert (s["last_week"], s["last_month"]) == (1, 1)
    assert s["avg_per_day_7"] == pytest.approx(3 / 7)  # Nov 19-25


def test_daily_streaks():
    c = _conn()
    for d in ("2026-11-01", "2026-11-02", "2026-11-03", "2026-11-04",   # 4-day run
              "2026-11-23", "2026-11-24"):                              # current run, nothing today yet
        _done(c, d, f"{d} 10:00:00")
    s = get_achievement_stats(c, today=TODAY)["streak"]
    assert s == {"current": 2, "longest": 4, "longest_end": date(2026, 11, 4)}


def test_streak_broken_when_yesterday_missed():
    c = _conn()
    _done(c, "x", "2026-11-23 10:00:00")
    assert get_achievement_stats(c, today=TODAY)["streak"]["current"] == 0


def test_patterns_best_day_weekday_hour_heatmap():
    c = _conn()
    for h in (9, 9, 14):
        _done(c, "a", f"2026-11-23 {h:02d}:30:00")   # Monday x3
    _done(c, "b", "2026-11-25 09:10:00")             # Wednesday
    p = get_achievement_stats(c, today=TODAY)["patterns"]
    assert p["best_day"] == (date(2026, 11, 23), 3)
    assert p["best_weekday"][0] == "Monday"
    assert p["peak_hour"] == 9
    assert p["active_days_30"] == 2
    assert p["heatmap"][date(2026, 11, 23)] == 3
    assert len(p["last_30"]) == 30 and p["last_30"][-1] == 1


def test_quality_metrics():
    c = _conn()
    _done(c, "on time", "2026-11-10 10:00:00", due_date="2026-11-10", created="2026-11-06 10:00:00")
    _done(c, "late", "2026-11-12 10:00:00", due_date="2026-11-11", created="2026-11-10 10:00:00")
    _done(c, "no due", "2026-11-20 10:00:00", created="2026-11-19 10:00:00", priority=1)
    create_task(c, title="open")
    c.execute("UPDATE tasks SET created_at='2026-11-20 00:00:00' WHERE title='open'")
    c.commit()
    q = get_achievement_stats(c, today=TODAY)["quality"]
    assert q["completion_rate"] == pytest.approx(3 / 4)
    assert (q["on_time"], q["with_due"]) == (1, 2)
    assert q["median_lead_days"] == pytest.approx(2.0)
    assert q["high_priority_done_30"] == 1
    assert (q["created_30"], q["completed_30"]) == (4, 3)


def test_backlog():
    c = _conn()
    create_task(c, title="ancient")
    create_task(c, title="late", due_date="2026-11-01")
    c.execute("UPDATE tasks SET created_at='2026-01-01 00:00:00' WHERE title='ancient'")
    c.commit()
    b = get_achievement_stats(c, today=TODAY)["backlog"]
    assert b["pending"] == 2 and b["overdue"] == 1
    assert b["oldest"][0] == "ancient" and b["oldest"][1] == (TODAY - date(2026, 1, 1)).days


def test_time_metrics_and_estimates():
    c = _conn()
    t = _done(c, "Paper", "2026-11-25 12:00:00", est_minutes=30)
    _session(c, t.id, "2026-11-25 09:00:00", 1800)
    _session(c, t.id, "2026-11-24 09:00:00", 1800)   # 60 min actual vs 30 estimate
    o = create_task(c, title="Other")
    _session(c, o.id, "2026-11-25 10:00:00", 600)
    tm = get_achievement_stats(c, today=TODAY)["time"]
    assert tm["today"] == 2400 and tm["week"] == 4200
    assert tm["sessions"] == 3 and tm["avg_session"] == 1400
    assert tm["longest_session"] == ("Paper", 1800)
    assert tm["top_tasks"][0] == ("Paper", 3600)
    assert tm["estimate_ratio"] == pytest.approx(2.0) and tm["estimate_n"] == 1


def test_project_filter():
    c = _conn()
    a, b = create_project(c, "A"), create_project(c, "B")
    _done(c, "a1", "2026-11-25 08:00:00", project_id=a.id)
    _done(c, "b1", "2026-11-25 08:00:00", project_id=b.id)
    create_task(c, title="b open", project_id=b.id)
    s = get_achievement_stats(c, today=TODAY, project_id=a.id)
    assert s["completed"]["today"] == 1
    assert s["backlog"]["pending"] == 0


def test_chart_breakdowns():
    c = _conn()
    a, b = create_project(c, "A"), create_project(c, "B")
    _done(c, "a1", "2026-11-23 09:10:00", project_id=a.id, task_type="read")   # Mon, this week
    _done(c, "a2", "2026-11-25 09:20:00", project_id=a.id, task_type="read")   # Wed, this week
    _done(c, "b1", "2026-11-17 14:00:00", project_id=b.id, task_type="video")  # Tue, last week
    _done(c, "none", "2026-08-03 22:00:00")                                    # >12 weeks ago
    t = create_task(c, title="timed", project_id=b.id)
    _session(c, t.id, "2026-11-24 10:00:00", 900)
    s = get_achievement_stats(c, today=TODAY)
    weekly = s["charts"]["weekly"]
    assert len(weekly) == 12 and weekly[-1] == (date(2026, 11, 23), 2) and weekly[-2] == (date(2026, 11, 16), 1)
    assert s["charts"]["by_weekday"] == [2, 1, 1, 0, 0, 0, 0]  # 3 Aug 2026 is a Monday too
    assert s["charts"]["by_hour"][9] == 2 and s["charts"]["by_hour"][22] == 1
    assert s["charts"]["by_project"] == [("A", 2), ("B", 1), ("(no project)", 1)]
    assert s["charts"]["by_type"] == [("read", 2), ("video", 1)]
    assert s["charts"]["time_by_project"] == [("B", 900)]
