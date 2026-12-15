"""TUI integration tests for dashboard actions (d/s/S/f/p/Tab)."""

import sqlite3

import pytest

from todo.dashboard_tui import DashboardApp
from todo.db import init_db
from todo.study.models import Subject, Topic
from todo.study.progress import get_or_create_progress, update_status
from todo.tasks import create_project, create_task, get_task, list_tasks, toggle_focus
from todo.time_tracking import get_active_session, start_timer


def _conn() -> sqlite3.Connection:
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    init_db(c)
    return c


def _study_subject() -> Subject:
    return Subject(
        id="demo",
        title="Demo",
        description="d",
        topics=[Topic(id="demo.a", title="Topic A", estimated_days=2)],
    )


@pytest.mark.asyncio
async def test_d_marks_focused_task_done():
    conn = _conn()
    create_task(conn, title="Reply to Alice")
    toggle_focus(conn, 1)

    app = DashboardApp(conn=conn, subjects=[])
    async with app.run_test(size=(120, 40)) as pilot:
        # focus-table is auto-focused on mount.
        await pilot.pause()
        await pilot.press("d")
        await pilot.pause()

    assert get_task(conn, 1).status == "done"


@pytest.mark.asyncio
async def test_s_starts_timer_on_focused_task():
    conn = _conn()
    create_task(conn, title="Reply to Alice")
    toggle_focus(conn, 1)

    app = DashboardApp(conn=conn, subjects=[])
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        await pilot.press("s")
        await pilot.pause()

    session = get_active_session(conn)
    assert session is not None
    assert session.task_id == 1


@pytest.mark.asyncio
async def test_capital_s_stops_active_timer():
    conn = _conn()
    create_task(conn, title="Working")
    toggle_focus(conn, 1)
    start_timer(conn, 1)

    app = DashboardApp(conn=conn, subjects=[])
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.press("S")
        await pilot.pause()

    assert get_active_session(conn) is None


@pytest.mark.asyncio
async def test_f_unstars_focused_task():
    """In the FOCUSED panel, pressing f removes the focus star."""
    conn = _conn()
    create_task(conn, title="Reply")
    toggle_focus(conn, 1)

    app = DashboardApp(conn=conn, subjects=[])
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        await pilot.press("f")
        await pilot.pause()

    assert get_task(conn, 1).focused is False


@pytest.mark.asyncio
async def test_d_marks_study_topic_done():
    conn = _conn()
    subj = _study_subject()
    get_or_create_progress(conn, "demo.a", subj.id)
    update_status(conn, "demo.a", "in_progress")

    app = DashboardApp(conn=conn, subjects=[subj])
    async with app.run_test(size=(120, 40)) as pilot:
        # Tab order is now: focus → study (subjects non-focusable, today gone).
        await pilot.press("tab")
        await pilot.pause()
        await pilot.press("d")
        await pilot.pause()

    row = conn.execute(
        "SELECT status, times_studied FROM study_progress WHERE topic_id='demo.a'"
    ).fetchone()
    assert row["status"] == "done"
    assert row["times_studied"] == 1


@pytest.mark.asyncio
async def test_p_pushes_study_topic_to_todo():
    conn = _conn()
    create_project(conn, "study")
    subj = _study_subject()
    get_or_create_progress(conn, "demo.a", subj.id)
    update_status(conn, "demo.a", "in_progress")

    app = DashboardApp(conn=conn, subjects=[subj])
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.press("tab")
        await pilot.pause()
        await pilot.press("p")
        await pilot.pause()

    tasks = list_tasks(conn)
    assert any(t.title == "Study: Topic A" for t in tasks)


@pytest.mark.asyncio
async def test_d_on_empty_panel_is_no_op():
    """Pressing 'd' when the focused panel has no rows must not crash."""
    conn = _conn()
    app = DashboardApp(conn=conn, subjects=[])
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        await pilot.press("d")
        await pilot.pause()
    assert list_tasks(conn) == []
