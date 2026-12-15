"""Calendar date-picker modal.

Pushes onto any App; dismisses with:
- 'YYYY-MM-DD' string when the user picks a day with Enter
- ''            when 'c' (clear) is pressed
- None          on Esc / cancel
"""

from __future__ import annotations

import calendar
from datetime import date, timedelta
from typing import Optional

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import Static

_WEEKDAYS = ["Mo", "Tu", "We", "Th", "Fr", "Sa", "Su"]
_CAL = calendar.Calendar(firstweekday=0)  # Monday-first


class DatePickerScreen(ModalScreen):
    DEFAULT_CSS = """
    DatePickerScreen {
        align: center middle;
    }
    #dp-dialog {
        width: 36;
        height: auto;
        background: $surface;
        border: double $accent;
        padding: 1 2;
    }
    #dp-header {
        text-align: center;
        text-style: bold;
        color: $accent;
        margin-bottom: 1;
    }
    #dp-grid {
        margin-bottom: 1;
    }
    #dp-help {
        color: $text-muted;
        text-align: center;
    }
    """

    BINDINGS = [
        Binding("left", "prev_day", "←", show=False),
        Binding("right", "next_day", "→", show=False),
        Binding("up", "prev_week", "↑", show=False),
        Binding("down", "next_week", "↓", show=False),
        Binding("less_than_sign", "prev_month", "prev mo", show=True),
        Binding("greater_than_sign", "next_month", "next mo", show=True),
        Binding("t", "go_today", "today", show=True),
        Binding("c", "clear", "clear", show=True),
        Binding("enter", "select", "select", show=True),
        Binding("escape", "cancel", "cancel", show=False),
    ]

    def __init__(self, initial: Optional[date] = None) -> None:
        super().__init__()
        self._cursor: date = initial if isinstance(initial, date) else date.today()

    def compose(self) -> ComposeResult:
        with Vertical(id="dp-dialog"):
            yield Static(id="dp-header")
            yield Static(id="dp-grid")
            yield Static(id="dp-help")

    def on_mount(self) -> None:
        self._redraw()

    def _redraw(self) -> None:
        c = self._cursor
        self.query_one("#dp-header", Static).update(c.strftime("%B %Y"))

        weeks = _CAL.monthdayscalendar(c.year, c.month)
        today = date.today()
        lines = ["[dim]" + "  ".join(_WEEKDAYS) + "[/dim]"]
        for week in weeks:
            cells = []
            for day in week:
                if day == 0:
                    cells.append("  ")
                    continue
                d = date(c.year, c.month, day)
                s = f"{day:2d}"
                if d == c:
                    s = f"[reverse]{s}[/reverse]"
                elif d == today:
                    s = f"[bold yellow]{s}[/bold yellow]"
                cells.append(s)
            lines.append("  ".join(cells))
        self.query_one("#dp-grid", Static).update("\n".join(lines))

        self.query_one("#dp-help", Static).update(
            "[dim]←→ day  ↑↓ week  <> month  t today  c clear  Enter ✓  Esc ✗[/dim]"
        )

    # --- cursor movement -----------------------------------------------------

    def _move(self, delta_days: int) -> None:
        try:
            self._cursor = self._cursor + timedelta(days=delta_days)
        except OverflowError:
            return
        self._redraw()

    def _move_month(self, delta_months: int) -> None:
        c = self._cursor
        m_index = (c.month - 1) + delta_months
        new_year = c.year + m_index // 12
        new_month = (m_index % 12) + 1
        last = calendar.monthrange(new_year, new_month)[1]
        new_day = min(c.day, last)
        self._cursor = date(new_year, new_month, new_day)
        self._redraw()

    # --- actions -------------------------------------------------------------

    def action_prev_day(self) -> None:
        self._move(-1)

    def action_next_day(self) -> None:
        self._move(1)

    def action_prev_week(self) -> None:
        self._move(-7)

    def action_next_week(self) -> None:
        self._move(7)

    def action_prev_month(self) -> None:
        self._move_month(-1)

    def action_next_month(self) -> None:
        self._move_month(1)

    def action_go_today(self) -> None:
        self._cursor = date.today()
        self._redraw()

    def action_select(self) -> None:
        self.dismiss(self._cursor.isoformat())

    def action_clear(self) -> None:
        self.dismiss("")

    def action_cancel(self) -> None:
        self.dismiss(None)
