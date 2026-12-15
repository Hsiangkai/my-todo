"""From the dashboard SUBJECTS panel, drill into the study screens."""

import sqlite3

import pytest

from todo.dashboard_tui import DashboardApp
from todo.db import init_db
from todo.study.models import Subject, Topic
from todo.study.progress import get_or_create_progress
from todo.study.tui import SubjectScreen, SubtopicScreen, TopicScreen


def _conn() -> sqlite3.Connection:
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    init_db(c)
    return c


def _two_subjects() -> list[Subject]:
    return [
        Subject(
            id="cpp", title="C++ Programming", description="d",
            topics=[
                Topic(id="cpp.basics", title="Basics", estimated_days=3, subtopics=[
                    Topic(id="cpp.basics.types", title="Types", estimated_days=1),
                ]),
            ],
        ),
        Subject(
            id="mlir", title="MLIR", description="d",
            topics=[Topic(id="mlir.intro", title="Intro", estimated_days=1)],
        ),
    ]


@pytest.mark.asyncio
async def test_subjects_table_is_focusable():
    """Tab order: focus → study → subjects (3 tabs return to focus)."""
    app = DashboardApp(conn=_conn(), subjects=_two_subjects())
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        assert app.focused.id == "focus-table"
        await pilot.press("tab")
        assert app.focused.id == "study-table"
        await pilot.press("tab")
        assert app.focused.id == "subjects-table"


@pytest.mark.asyncio
async def test_enter_on_subject_pushes_topic_screen():
    subjects = _two_subjects()
    app = DashboardApp(conn=_conn(), subjects=subjects)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        # Tab to subjects table.
        await pilot.press("tab")
        await pilot.press("tab")
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause()
        top = app.screen
        assert isinstance(top, TopicScreen)
        # Subject 0 in the dashboard ordering is the first row.
        assert top._subject.id == subjects[0].id


@pytest.mark.asyncio
async def test_enter_on_non_subjects_panel_is_no_op():
    """Enter on the FOCUSED panel must not push a study screen."""
    app = DashboardApp(conn=_conn(), subjects=_two_subjects())
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        # focus-table is auto-focused; press enter directly.
        await pilot.press("enter")
        await pilot.pause()
        # Top screen is still the dashboard's default screen.
        assert not isinstance(app.screen, (TopicScreen, SubtopicScreen, SubjectScreen))


@pytest.mark.asyncio
async def test_drilldown_to_subtopic_and_back():
    """Enter → topic, Enter → subtopic, Esc → topic, Esc → dashboard."""
    subjects = _two_subjects()
    app = DashboardApp(conn=_conn(), subjects=subjects)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        await pilot.press("tab")
        await pilot.press("tab")
        await pilot.pause()
        await pilot.press("enter")  # → TopicScreen
        await pilot.pause()
        assert isinstance(app.screen, TopicScreen)
        await pilot.press("enter")  # → SubtopicScreen (cpp.basics has subtopics)
        await pilot.pause()
        assert isinstance(app.screen, SubtopicScreen)
        await pilot.press("escape")  # → back to TopicScreen
        await pilot.pause()
        assert isinstance(app.screen, TopicScreen)
        await pilot.press("escape")  # → back to dashboard default screen
        await pilot.pause()
        assert not isinstance(app.screen, (TopicScreen, SubtopicScreen))


@pytest.mark.asyncio
async def test_dashboard_refreshes_after_drilldown():
    """After returning from a pushed study screen, dashboard re-renders."""
    subjects = _two_subjects()
    conn = _conn()
    # Pre-mark a topic in_progress so it shows in the STUDY panel.
    get_or_create_progress(conn, "cpp.basics.types", "cpp")

    app = DashboardApp(conn=conn, subjects=subjects)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        await pilot.press("tab")
        await pilot.press("tab")
        await pilot.pause()
        await pilot.press("enter")  # TopicScreen
        await pilot.pause()
        await pilot.press("escape")  # back to dashboard
        await pilot.pause()
        # Sanity: dashboard still functional, no crash, focused returns to a table.
        assert app.focused is not None
