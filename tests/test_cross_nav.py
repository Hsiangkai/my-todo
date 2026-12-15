"""Cross-app navigation: F1=dashboard, F2=tasks, F3=study.

Each App exits with a sentinel string (or None for plain quit) so a
small launcher loop can chain the next app.
"""

import sqlite3

import pytest

from todo.dashboard_tui import DashboardApp
from todo.db import init_db
from todo.study.models import Subject, Topic
from todo.study.tui import StudyApp
from todo.tui import TodoApp


def _conn() -> sqlite3.Connection:
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    init_db(c)
    return c


def _subj() -> Subject:
    return Subject(
        id="demo", title="Demo", description="d",
        topics=[Topic(id="demo.a", title="A", estimated_days=1)],
    )


# --- DashboardApp ------------------------------------------------------------

@pytest.mark.asyncio
async def test_dashboard_f2_exits_with_tasks_sentinel():
    app = DashboardApp(conn=_conn(), subjects=[])
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.press("f2")
        await pilot.pause()
    assert app.return_value == "tasks"


@pytest.mark.asyncio
async def test_dashboard_f3_exits_with_study_sentinel():
    app = DashboardApp(conn=_conn(), subjects=[])
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.press("f3")
        await pilot.pause()
    assert app.return_value == "study"


@pytest.mark.asyncio
async def test_dashboard_q_exits_with_none():
    app = DashboardApp(conn=_conn(), subjects=[])
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.press("q")
        await pilot.pause()
    assert app.return_value is None


# --- StudyApp ----------------------------------------------------------------

@pytest.mark.asyncio
async def test_study_f1_exits_with_dashboard_sentinel():
    app = StudyApp(subjects=[_subj()], conn=_conn())
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.press("f1")
        await pilot.pause()
    assert app.return_value == "dashboard"


@pytest.mark.asyncio
async def test_study_f2_exits_with_tasks_sentinel():
    app = StudyApp(subjects=[_subj()], conn=_conn())
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.press("f2")
        await pilot.pause()
    assert app.return_value == "tasks"


# --- TodoApp -----------------------------------------------------------------

@pytest.mark.asyncio
async def test_todo_f1_exits_with_dashboard_sentinel():
    app = TodoApp()
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.press("f1")
        await pilot.pause()
    assert app.return_value == "dashboard"


@pytest.mark.asyncio
async def test_todo_f3_exits_with_study_sentinel():
    app = TodoApp()
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.press("f3")
        await pilot.pause()
    assert app.return_value == "study"
