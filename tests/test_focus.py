"""Tests for focus list functionality."""

import sqlite3
from unittest.mock import patch

import pytest
from textual.widgets import DataTable

from todo.db import init_db
from todo.tasks import create_task, get_task, list_tasks, toggle_focus
from todo.tui import TodoApp


def _make_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    init_db(conn)
    return conn


# ---------------------------------------------------------------------------
# Unit tests for toggle_focus and list_tasks focused filter
# ---------------------------------------------------------------------------

def test_new_task_is_not_focused():
    conn = _make_conn()
    task = create_task(conn, title="Test task")
    assert task.focused is False


def test_toggle_focus_marks_task_focused():
    conn = _make_conn()
    task = create_task(conn, title="Test task")
    toggled = toggle_focus(conn, task.id)
    assert toggled.focused is True


def test_toggle_focus_unmarks_focused():
    conn = _make_conn()
    task = create_task(conn, title="Test task")
    toggle_focus(conn, task.id)
    toggled = toggle_focus(conn, task.id)
    assert toggled.focused is False


def test_toggle_focus_raises_on_missing_task():
    conn = _make_conn()
    with pytest.raises(ValueError):
        toggle_focus(conn, 9999)


def test_list_tasks_focused_filter():
    conn = _make_conn()
    t1 = create_task(conn, title="Focused task")
    t2 = create_task(conn, title="Normal task")
    toggle_focus(conn, t1.id)

    focused = list_tasks(conn, focused=True)
    ids = [t.id for t in focused]
    assert t1.id in ids
    assert t2.id not in ids


def test_list_tasks_no_focused_filter_returns_all():
    conn = _make_conn()
    t1 = create_task(conn, title="Focused task")
    t2 = create_task(conn, title="Normal task")
    toggle_focus(conn, t1.id)

    all_tasks = list_tasks(conn)
    ids = [t.id for t in all_tasks]
    assert t1.id in ids
    assert t2.id in ids


# ---------------------------------------------------------------------------
# TUI integration tests
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_f_key_toggles_focus_on_selected_task():
    conn = _make_conn()
    create_task(conn, title="Task A")

    app = TodoApp()
    with patch("todo.tui.get_connection", return_value=conn):
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.press("l")
            await pilot.pause()

            await pilot.press("f")
            await pilot.pause()

            task = get_task(conn, 1)
            assert task.focused is True


@pytest.mark.asyncio
async def test_f_key_toggles_focus_off():
    conn = _make_conn()
    create_task(conn, title="Task A")
    toggle_focus(conn, 1)

    app = TodoApp()
    with patch("todo.tui.get_connection", return_value=conn):
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.press("l")
            await pilot.pause()

            await pilot.press("f")
            await pilot.pause()

            task = get_task(conn, 1)
            assert task.focused is False


@pytest.mark.asyncio
async def test_focus_view_shows_only_focused_tasks():
    conn = _make_conn()
    t1 = create_task(conn, title="Focused task")
    _t2 = create_task(conn, title="Normal task")
    toggle_focus(conn, t1.id)

    app = TodoApp()
    with patch("todo.tui.get_connection", return_value=conn):
        async with app.run_test(size=(120, 40)) as pilot:
            # Navigate to Focus view: it is the second item in the project list
            # (index 0 = "★ All projects", index 1 = "★ Focus")
            await pilot.press("h")
            await pilot.pause()
            await pilot.press("j")  # index 0 → "★ All projects"
            await pilot.pause()
            await pilot.press("j")  # index 1 → "★ Focus"
            await pilot.pause()

            table = app.query_one("#task-table", DataTable)
            assert table.row_count == 1


@pytest.mark.asyncio
async def test_all_view_shows_all_tasks():
    conn = _make_conn()
    t1 = create_task(conn, title="Focused task")
    t2 = create_task(conn, title="Normal task")
    toggle_focus(conn, t1.id)

    app = TodoApp()
    with patch("todo.tui.get_connection", return_value=conn):
        async with app.run_test(size=(120, 40)) as pilot:
            # Navigate to "★ All projects" (index 0)
            await pilot.press("h")
            await pilot.pause()
            await pilot.press("j")
            await pilot.pause()

            table = app.query_one("#task-table", DataTable)
            assert table.row_count == 2
