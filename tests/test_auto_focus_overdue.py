"""Auto-promote pending tasks that are overdue or due by tomorrow into the focus list."""

import sqlite3
from datetime import date, timedelta

import pytest

from todo.db import init_db
from todo.tasks import create_task, get_task, toggle_focus


def _conn() -> sqlite3.Connection:
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    init_db(c)
    return c


def _yesterday() -> str:
    return (date.today() - timedelta(days=1)).isoformat()


def _today() -> str:
    return date.today().isoformat()


def _tomorrow() -> str:
    return (date.today() + timedelta(days=1)).isoformat()


def test_auto_focus_promotes_overdue():
    from todo.tasks import auto_focus_overdue
    c = _conn()
    create_task(c, title="Overdue", due_date=_yesterday())
    n = auto_focus_overdue(c)
    assert n == 1
    assert get_task(c, 1).focused is True


def test_auto_focus_promotes_due_today_and_tomorrow():
    from todo.tasks import auto_focus_overdue
    c = _conn()
    create_task(c, title="Today", due_date=_today())
    create_task(c, title="Tomorrow", due_date=_tomorrow())
    n = auto_focus_overdue(c)
    assert n == 2
    assert get_task(c, 1).focused is True
    assert get_task(c, 2).focused is True


def test_auto_focus_skips_later_and_undated():
    from todo.tasks import auto_focus_overdue
    c = _conn()
    create_task(c, title="Day after", due_date=(date.today() + timedelta(days=2)).isoformat())
    create_task(c, title="Undated")
    n = auto_focus_overdue(c)
    assert n == 0
    for tid in (1, 2):
        assert get_task(c, tid).focused is False


def test_auto_focus_skips_done():
    from todo.tasks import auto_focus_overdue, mark_done
    c = _conn()
    create_task(c, title="Was overdue but done", due_date=_yesterday())
    mark_done(c, 1)
    n = auto_focus_overdue(c)
    assert n == 0
    assert get_task(c, 1).focused is False


def test_auto_focus_idempotent_on_already_focused():
    from todo.tasks import auto_focus_overdue
    c = _conn()
    create_task(c, title="Overdue+focused", due_date=_yesterday())
    toggle_focus(c, 1)  # already focused
    n = auto_focus_overdue(c)
    assert n == 0  # no row updated
    assert get_task(c, 1).focused is True


def test_auto_focus_promotes_multiple():
    from todo.tasks import auto_focus_overdue
    c = _conn()
    create_task(c, title="A", due_date=_yesterday())
    create_task(c, title="B", due_date=_yesterday())
    create_task(c, title="C", due_date=(date.today() + timedelta(days=2)).isoformat())
    n = auto_focus_overdue(c)
    assert n == 2
    assert get_task(c, 1).focused is True
    assert get_task(c, 2).focused is True
    assert get_task(c, 3).focused is False


@pytest.mark.asyncio
async def test_dashboard_mount_auto_focuses_overdue(tmp_path, monkeypatch):
    """Opening the dashboard should sweep overdue tasks into the focus list."""
    from todo.dashboard_tui import DashboardApp
    from todo.dashboard import get_focused_tasks

    db = tmp_path / "todo.db"
    monkeypatch.setattr("todo.db.DB_PATH", db)
    c = sqlite3.connect(str(db))
    c.row_factory = sqlite3.Row
    init_db(c)
    create_task(c, title="Forgotten", due_date=_yesterday())
    c.close()

    c = sqlite3.connect(str(db))
    c.row_factory = sqlite3.Row
    init_db(c)
    app = DashboardApp(conn=c, subjects=[])
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()

    # After mount, the overdue task is focused and visible in FOCUSED panel.
    rows = get_focused_tasks(c)
    assert len(rows) == 1
    assert rows[0].title == "Forgotten"
    assert rows[0].focused is True
