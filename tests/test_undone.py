"""Un-done: revert a one-shot task from 'done' back to 'pending'."""

import sqlite3

import pytest
from click.testing import CliRunner

from todo.cli import cli
from todo.db import init_db
from todo.tasks import create_task, get_task, mark_done


def _conn() -> sqlite3.Connection:
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    init_db(c)
    return c


# --- core ---------------------------------------------------------------------

def test_mark_undone_flips_done_to_pending():
    from todo.tasks import mark_undone
    c = _conn()
    create_task(c, title="Task")
    mark_done(c, 1)
    assert get_task(c, 1).status == "done"
    mark_undone(c, 1)
    assert get_task(c, 1).status == "pending"


def test_mark_undone_idempotent_on_pending():
    from todo.tasks import mark_undone
    c = _conn()
    create_task(c, title="Task")
    mark_undone(c, 1)  # already pending
    assert get_task(c, 1).status == "pending"


def test_mark_undone_unknown_task_raises():
    from todo.tasks import mark_undone
    c = _conn()
    with pytest.raises(ValueError):
        mark_undone(c, 999)


# --- CLI ----------------------------------------------------------------------

@pytest.fixture
def isolated_db(tmp_path, monkeypatch):
    db = tmp_path / "todo.db"
    monkeypatch.setattr("todo.db.DB_PATH", db)
    return db


def test_cli_undone_reverts_task(isolated_db):
    runner = CliRunner()
    runner.invoke(cli, ["add", "Task"])
    runner.invoke(cli, ["done", "1"])
    result = runner.invoke(cli, ["undone", "1"])
    assert result.exit_code == 0, result.output

    import sqlite3 as sq
    c = sq.connect(str(isolated_db))
    c.row_factory = sq.Row
    row = c.execute("SELECT status FROM tasks WHERE id=1").fetchone()
    assert row["status"] == "pending"


# --- TUI binding --------------------------------------------------------------

@pytest.mark.asyncio
async def test_u_key_unmarks_done_in_todo_tui(monkeypatch, tmp_path):
    """Pressing 'u' on a selected done task moves it back to pending."""
    from todo.tui import TodoApp
    db = tmp_path / "todo.db"
    monkeypatch.setattr("todo.db.DB_PATH", db)

    # Seed one done task before launching the app.
    c = sqlite3.connect(str(db))
    c.row_factory = sqlite3.Row
    init_db(c)
    create_task(c, title="Was done")
    mark_done(c, 1)
    c.close()

    app = TodoApp()
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.press("a")  # toggle showing done tasks
        await pilot.pause()
        await pilot.press("l")  # focus the task table
        await pilot.pause()
        await pilot.press("u")  # un-done
        await pilot.pause()

    c = sqlite3.connect(str(db))
    c.row_factory = sqlite3.Row
    row = c.execute("SELECT status FROM tasks WHERE id=1").fetchone()
    assert row["status"] == "pending"
