"""What is scheduled on each day of a date range (the web calendar).

Pending one-shot tasks sit on their due date. Pending recurrent tasks sit
on every day of their current window and of the windows projected after
it. Anything overdue is also listed on ``today``; a stale recurrent
instance continues from the window covering today, as ``mark_done()``
would (missed windows are skipped). Reads only — nothing is rolled over.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Optional

from .models import Task
from .recurrence import advance_to_current, next_period
from .tasks import _row_to_task


@dataclass
class AgendaEntry:
    task: Task
    overdue: bool = False


def agenda_between(conn: sqlite3.Connection, start: date, end: date,
                   today: Optional[date] = None,
                   project_id: Optional[int] = None) -> dict[date, list[AgendaEntry]]:
    """Map each day in [start, end) that has something scheduled to its entries,
    sorted by priority then id. Days with nothing scheduled are absent."""
    today = today or date.today()
    sql = "SELECT * FROM tasks WHERE status = 'pending'"
    params: list = []
    if project_id is not None:
        sql += " AND project_id = ?"
        params.append(project_id)
    tasks = [_row_to_task(r) for r in conn.execute(sql, params)]

    out: dict[date, dict[int, AgendaEntry]] = {}

    def put(day: date, task: Task, overdue: bool) -> None:
        if start <= day < end:
            out.setdefault(day, {}).setdefault(task.id, AgendaEntry(task, overdue))

    def put_window(ws: date, we: date, task: Task, overdue: bool) -> None:
        d = max(ws, start)
        while d <= we and d < end:
            put(d, task, overdue)
            d += timedelta(days=1)

    for t in tasks:
        if t.recur_pattern and t.period_start and t.period_end:
            ws, we = date.fromisoformat(t.period_start), date.fromisoformat(t.period_end)
            if we < today:
                put_window(ws, we, t, True)
                put(today, t, True)  # first, so today's projected window doesn't override it
                ws, we = advance_to_current(we, t.recur_pattern, today)
            while ws < end:
                put_window(ws, we, t, False)
                ws, we = next_period(ws, we, t.recur_pattern)
        elif t.due_date:
            due = date.fromisoformat(t.due_date)
            put(due, t, due < today)
            if due < today:
                put(today, t, True)

    return {day: sorted(entries.values(), key=lambda e: (e.task.priority, e.task.id))
            for day, entries in sorted(out.items())}
