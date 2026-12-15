"""'Time logged' is visible on done tasks via show + TUI detail panel."""

import sqlite3
from unittest.mock import patch

import pytest
from click.testing import CliRunner
from textual.widgets import Static

from todo.cli import cli
from todo.db import init_db
from todo.tasks import create_task, mark_done


def _seed_with_time(db_path, title="Done with time"):
    """Create a task, log some time, mark it done. Returns task id."""
    c = sqlite3.connect(str(db_path))
    c.row_factory = sqlite3.Row
    init_db(c)
    create_task(c, title=title)
    # Two completed time entries totalling 75s.
    c.execute(
        "INSERT INTO time_entries (task_id, started_at, stopped_at, duration_s) "
        "VALUES (1, '2026-04-01T10:00:00', '2026-04-01T10:00:30', 30)"
    )
    c.execute(
        "INSERT INTO time_entries (task_id, started_at, stopped_at, duration_s) "
        "VALUES (1, '2026-04-01T11:00:00', '2026-04-01T11:00:45', 45)"
    )
    c.commit()
    mark_done(c, 1)
    c.close()
    return 1


@pytest.fixture
def isolated_db(tmp_path, monkeypatch):
    db = tmp_path / "todo.db"
    monkeypatch.setattr("todo.db.DB_PATH", db)
    return db


def test_cli_show_includes_time_logged_for_done_task(isolated_db):
    _seed_with_time(isolated_db)
    result = CliRunner().invoke(cli, ["show", "1"])
    assert result.exit_code == 0, result.output
    # 75 seconds = "1m 15s"
    assert "Time logged" in result.output
    assert "1m 15s" in result.output


def test_cli_show_omits_time_logged_when_zero(isolated_db):
    """A task with no time entries should not display the line."""
    c = sqlite3.connect(str(isolated_db))
    c.row_factory = sqlite3.Row
    init_db(c)
    create_task(c, title="Untracked")
    c.close()

    result = CliRunner().invoke(cli, ["show", "1"])
    assert result.exit_code == 0
    assert "Time logged" not in result.output


@pytest.mark.asyncio
async def test_tui_detail_shows_time_logged_for_done_task(isolated_db, monkeypatch):
    from todo.tui import TodoApp
    _seed_with_time(isolated_db)

    app = TodoApp()
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.press("a")  # show all (so done task is visible)
        await pilot.pause()
        await pilot.press("l")  # focus task table
        await pilot.pause()
        # Detail panel re-renders on selection change; it should already
        # be showing the (only) task.
        detail_text = str(app.query_one("#detail", Static).render())
        assert "Time logged" in detail_text
        assert "1m 15s" in detail_text
