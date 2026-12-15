"""Tests for TaskFormScreen project selector."""

import sqlite3
from unittest.mock import patch

import pytest
from textual.widgets import Select

from todo.db import init_db
from todo.tasks import create_project, create_task
from todo.tui import TaskFormScreen, TodoApp


def _make_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    init_db(conn)
    return conn


@pytest.mark.asyncio
async def test_project_field_is_select_widget():
    """Project field must be a Select, not a plain Input."""
    conn = _make_conn()
    create_project(conn, "Work")
    create_project(conn, "Personal")

    app = TodoApp()
    with patch("todo.tui.get_connection", return_value=conn):
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.press("n")
            await pilot.pause()
            # Modal is the current active screen
            form = app.screen
            assert isinstance(form, TaskFormScreen)
            select = form.query_one("#inp-project", Select)
            assert select is not None


@pytest.mark.asyncio
async def test_project_select_contains_existing_projects():
    """Select options must include all existing project names."""
    conn = _make_conn()
    create_project(conn, "Work")
    create_project(conn, "Personal")

    app = TodoApp()
    with patch("todo.tui.get_connection", return_value=conn):
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.press("n")
            await pilot.pause()
            form = app.screen
            assert isinstance(form, TaskFormScreen)
            select = form.query_one("#inp-project", Select)
            option_values = [v for _, v in select._options]
            assert "Work" in option_values
            assert "Personal" in option_values


@pytest.mark.asyncio
async def test_new_task_defaults_project_to_selected_sidebar_project():
    """Pressing 'n' with a project selected in the sidebar pre-fills that project."""
    conn = _make_conn()
    create_project(conn, "Work")

    app = TodoApp()
    with patch("todo.tui.get_connection", return_value=conn):
        async with app.run_test(size=(120, 40)) as pilot:
            # Focus project list and navigate to "Work":
            # j presses: None → 0 (All projects) → 1 (Focus) → 2 (Work)
            await pilot.press("h")
            await pilot.pause()
            for _ in range(3):
                await pilot.press("j")
                await pilot.pause()

            await pilot.press("n")
            await pilot.pause()
            form = app.screen
            assert isinstance(form, TaskFormScreen)
            select = form.query_one("#inp-project", Select)
            assert select.value == "Work"


@pytest.mark.asyncio
async def test_new_task_no_default_when_all_projects_view():
    """With 'All projects' selected, the form should not pre-select a project."""
    conn = _make_conn()
    create_project(conn, "Work")

    app = TodoApp()
    with patch("todo.tui.get_connection", return_value=conn):
        async with app.run_test(size=(120, 40)) as pilot:
            # Default state has no project selected (All projects view).
            await pilot.press("n")
            await pilot.pause()
            form = app.screen
            assert isinstance(form, TaskFormScreen)
            select = form.query_one("#inp-project", Select)
            assert select.value != "Work"


@pytest.mark.asyncio
async def test_edit_task_preselects_project():
    """Editing a task with a project pre-selects that project in the Select."""
    conn = _make_conn()
    proj = create_project(conn, "Work")
    create_task(conn, title="My Task", project_id=proj.id)

    app = TodoApp()
    with patch("todo.tui.get_connection", return_value=conn):
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.press("e")
            await pilot.pause()
            form = app.screen
            assert isinstance(form, TaskFormScreen)
            select = form.query_one("#inp-project", Select)
            assert select.value == "Work"
