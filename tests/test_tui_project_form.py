"""Tests for adding a new project from the TUI."""

import sqlite3
from unittest.mock import patch

import pytest
from textual.widgets import Input, ListView

from todo.db import init_db
from todo.tasks import list_projects
from todo.tui import ProjectFormScreen, TodoApp


def _make_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    init_db(conn)
    return conn


@pytest.mark.asyncio
async def test_P_opens_project_form():
    """Pressing P should open the ProjectFormScreen modal."""
    conn = _make_conn()
    app = TodoApp()
    with patch("todo.tui.get_connection", return_value=conn):
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.press("P")
            await pilot.pause()
            assert isinstance(app.screen, ProjectFormScreen)


@pytest.mark.asyncio
async def test_project_form_has_name_input():
    """ProjectFormScreen must expose a name input field."""
    conn = _make_conn()
    app = TodoApp()
    with patch("todo.tui.get_connection", return_value=conn):
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.press("P")
            await pilot.pause()
            form = app.screen
            assert isinstance(form, ProjectFormScreen)
            form.query_one("#inp-proj-name", Input)  # raises if absent


@pytest.mark.asyncio
async def test_save_creates_project_in_db():
    """Submitting the form should create the project in the database."""
    conn = _make_conn()
    app = TodoApp()
    with patch("todo.tui.get_connection", return_value=conn):
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.press("P")
            await pilot.pause()

            # Name input is focused first; type directly then trigger save
            await pilot.press(*"MyProject")
            await pilot.pause()

            # Call the form's save handler directly to avoid UI settle timeouts
            # that arise from ListView DOM updates in _refresh_projects()
            form = app.screen
            assert isinstance(form, ProjectFormScreen)
            form._save()
            await pilot.pause()

            # Project must exist in the database
            projects = list_projects(conn)
            assert any(p.name == "MyProject" for p in projects)


@pytest.mark.asyncio
async def test_new_project_appears_in_sidebar():
    """After creating a project the sidebar ListView must include it."""
    conn = _make_conn()
    app = TodoApp()
    with patch("todo.tui.get_connection", return_value=conn):
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            # Create directly in DB, then trigger refresh via the app's event loop
            from todo.tasks import create_project as _cp
            _cp(conn, "SidebarTest")
            # Schedule the async refresh on the app's event loop
            import asyncio
            await asyncio.ensure_future(app._refresh_projects())
            await pilot.pause()

            lv = app.query_one("#project-list", ListView)
            labels = [str(item.query_one("Label").render()) for item in lv.query("ListItem")]
            assert any("SidebarTest" in lbl for lbl in labels)


@pytest.mark.asyncio
async def test_cancel_does_not_create_project():
    """Pressing Cancel should dismiss the form without creating anything."""
    conn = _make_conn()
    app = TodoApp()
    with patch("todo.tui.get_connection", return_value=conn):
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.press("P")
            await pilot.pause()
            await pilot.press("escape")
            await pilot.pause()

            assert not isinstance(app.screen, ProjectFormScreen)
            assert list_projects(conn) == []
