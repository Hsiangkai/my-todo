"""Tests for the calendar date-picker modal."""

from datetime import date, timedelta

import pytest
from textual.app import App, ComposeResult
from textual.widgets import Button


from todo.date_picker import DatePickerScreen


class _Harness(App):
    """Minimal host app: pushes the picker on mount and stores the result."""

    def __init__(self, initial=None):
        super().__init__()
        self._initial = initial
        self.result: object = "<<unset>>"

    def compose(self) -> ComposeResult:
        yield Button("anchor")  # need at least one widget

    async def on_mount(self) -> None:
        def _store(result):
            self.result = result
            self.exit()

        await self.push_screen(
            DatePickerScreen(initial=self._initial), _store
        )


@pytest.mark.asyncio
async def test_enter_returns_initial_date_iso():
    seed = date(2026, 5, 15)
    app = _Harness(initial=seed)
    async with app.run_test(size=(80, 30)) as pilot:
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause()
    assert app.result == "2026-05-15"


@pytest.mark.asyncio
async def test_arrow_right_advances_one_day():
    seed = date(2026, 5, 15)
    app = _Harness(initial=seed)
    async with app.run_test(size=(80, 30)) as pilot:
        await pilot.pause()
        await pilot.press("right", "right", "right")
        await pilot.press("enter")
        await pilot.pause()
    assert app.result == "2026-05-18"


@pytest.mark.asyncio
async def test_arrow_down_advances_one_week():
    seed = date(2026, 5, 4)  # Monday
    app = _Harness(initial=seed)
    async with app.run_test(size=(80, 30)) as pilot:
        await pilot.pause()
        await pilot.press("down")
        await pilot.press("enter")
        await pilot.pause()
    assert app.result == "2026-05-11"


@pytest.mark.asyncio
async def test_t_jumps_to_today():
    seed = date(2025, 1, 1)
    app = _Harness(initial=seed)
    async with app.run_test(size=(80, 30)) as pilot:
        await pilot.pause()
        await pilot.press("t")
        await pilot.press("enter")
        await pilot.pause()
    assert app.result == date.today().isoformat()


@pytest.mark.asyncio
async def test_c_clears_date():
    app = _Harness(initial=date(2026, 5, 15))
    async with app.run_test(size=(80, 30)) as pilot:
        await pilot.pause()
        await pilot.press("c")
        await pilot.pause()
    assert app.result == ""


@pytest.mark.asyncio
async def test_escape_cancels():
    app = _Harness(initial=date(2026, 5, 15))
    async with app.run_test(size=(80, 30)) as pilot:
        await pilot.pause()
        await pilot.press("escape")
        await pilot.pause()
    assert app.result is None


@pytest.mark.asyncio
async def test_default_initial_is_today():
    app = _Harness(initial=None)
    async with app.run_test(size=(80, 30)) as pilot:
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause()
    assert app.result == date.today().isoformat()


@pytest.mark.asyncio
async def test_next_month_advances_correctly():
    seed = date(2026, 1, 31)
    app = _Harness(initial=seed)
    async with app.run_test(size=(80, 30)) as pilot:
        await pilot.pause()
        await pilot.press("greater_than_sign")  # >
        await pilot.press("enter")
        await pilot.pause()
    # Feb has 28 days in 2026; cursor day should clamp to 28.
    assert app.result == "2026-02-28"


@pytest.mark.asyncio
async def test_f4_in_edit_form_opens_picker_and_writes_input(tmp_path, monkeypatch):
    """In the Edit task form, F4 opens the calendar; Enter writes the
    chosen ISO date back into the due-date Input."""
    import sqlite3
    from textual.widgets import Input
    from todo.db import init_db
    from todo.tasks import create_task
    from todo.tui import TaskFormScreen, TodoApp

    db = tmp_path / "todo.db"
    monkeypatch.setattr("todo.db.DB_PATH", db)
    c = sqlite3.connect(str(db))
    c.row_factory = sqlite3.Row
    init_db(c)
    create_task(c, title="Existing", due_date="2026-05-15")
    c.close()

    app = TodoApp()
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.press("l")  # focus task table
        await pilot.pause()
        await pilot.press("e")  # open edit modal
        await pilot.pause()
        await pilot.press("f4")  # open date picker
        await pilot.pause()
        # picker is on top; Enter selects current cursor (== seed = 2026-05-15)
        await pilot.press("enter")
        await pilot.pause()
        # Now back in the form; verify input still holds the value.
        form = app.screen
        assert isinstance(form, TaskFormScreen)
        assert form.query_one("#inp-due", Input).value == "2026-05-15"


@pytest.mark.asyncio
async def test_prev_month_wraps_year():
    seed = date(2026, 1, 15)
    app = _Harness(initial=seed)
    async with app.run_test(size=(80, 30)) as pilot:
        await pilot.pause()
        await pilot.press("less_than_sign")  # <
        await pilot.press("enter")
        await pilot.pause()
    assert app.result == "2025-12-15"
