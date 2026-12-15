"""Tests for hjkl navigation in the TUI."""

import sqlite3
from unittest.mock import patch

import pytest
from textual.widgets import DataTable, ListView

from todo.db import init_db
from todo.tasks import create_task
from todo.tui import TodoApp


def _make_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    init_db(conn)
    return conn


@pytest.mark.asyncio
async def test_l_focuses_task_table():
    conn = _make_conn()
    app = TodoApp()
    with patch("todo.tui.get_connection", return_value=conn):
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.press("l")
            await pilot.pause()
            assert isinstance(app.focused, DataTable)


@pytest.mark.asyncio
async def test_h_focuses_project_list():
    conn = _make_conn()
    app = TodoApp()
    with patch("todo.tui.get_connection", return_value=conn):
        async with app.run_test(size=(120, 40)) as pilot:
            # First move focus to task table, then back with h
            await pilot.press("l")
            await pilot.pause()
            await pilot.press("h")
            await pilot.pause()
            assert isinstance(app.focused, ListView)


@pytest.mark.asyncio
async def test_j_moves_cursor_down_in_datatable():
    conn = _make_conn()
    create_task(conn, title="Task A")
    create_task(conn, title="Task B")
    create_task(conn, title="Task C")

    app = TodoApp()
    with patch("todo.tui.get_connection", return_value=conn):
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.press("l")
            await pilot.pause()

            table = app.query_one("#task-table", DataTable)
            assert table.cursor_row == 0

            await pilot.press("j")
            await pilot.pause()
            assert table.cursor_row == 1


@pytest.mark.asyncio
async def test_k_moves_cursor_up_in_datatable():
    conn = _make_conn()
    create_task(conn, title="Task A")
    create_task(conn, title="Task B")
    create_task(conn, title="Task C")

    app = TodoApp()
    with patch("todo.tui.get_connection", return_value=conn):
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.press("l")
            await pilot.pause()

            table = app.query_one("#task-table", DataTable)
            # Move down first so we have room to go back up
            await pilot.press("j")
            await pilot.pause()
            assert table.cursor_row == 1

            await pilot.press("k")
            await pilot.pause()
            assert table.cursor_row == 0


@pytest.mark.asyncio
async def test_j_moves_cursor_down_in_listview():
    conn = _make_conn()
    app = TodoApp()
    with patch("todo.tui.get_connection", return_value=conn):
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.press("h")
            await pilot.pause()

            lv = app.query_one("#project-list", ListView)
            # index is None until first navigation
            await pilot.press("j")
            await pilot.pause()
            # With only "★ All projects", cursor lands on index 0
            assert lv.index == 0


@pytest.mark.asyncio
async def test_k_moves_cursor_up_in_listview():
    conn = _make_conn()
    # Add a project so there are two items in the list
    from todo.tasks import create_project
    create_project(conn, "Work")

    app = TodoApp()
    with patch("todo.tui.get_connection", return_value=conn):
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.press("h")
            await pilot.pause()

            lv = app.query_one("#project-list", ListView)
            # First j: None → 0; second j: 0 → 1
            await pilot.press("j")
            await pilot.pause()
            await pilot.press("j")
            await pilot.pause()
            assert lv.index == 1

            # k should move back to 0
            await pilot.press("k")
            await pilot.pause()
            assert lv.index == 0
