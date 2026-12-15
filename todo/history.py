"""What was completed in a day / week / month / year.

Periods are calendar periods in the machine's local time zone (weeks start
on Monday); timestamps in the database are naive UTC. Completions come
from one-shot tasks (tasks.completed_at) and recurrent instances
(recur_completions.completed_at).
"""

from __future__ import annotations

import calendar
import sqlite3
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Optional

PERIODS = ("day", "week", "month", "year")


@dataclass
class CompletedItem:
    when: datetime              # local, tz-aware
    title: str
    kind: str                   # 'task' | 'recurrent'
    project: Optional[str]
    task_id: Optional[int]      # None for recurrent (instance rows are deleted)
    parent_title: Optional[str]
    time_s: int                 # time logged on the task (all sessions)


@dataclass
class History:
    period: str
    start: date                 # inclusive
    end: date                   # exclusive
    label: str
    items: list[CompletedItem] = field(default_factory=list)
    tracked_s: int = 0          # time tracked within the period
    previous_count: int = 0     # completions in the previous period

    @property
    def by_day(self) -> Counter:
        return Counter(i.when.date() for i in self.items)


def period_bounds(period: str, ref: date) -> tuple[date, date]:
    if period == "day":
        return ref, ref + timedelta(days=1)
    if period == "week":
        start = ref - timedelta(days=ref.weekday())
        return start, start + timedelta(days=7)
    if period == "month":
        start = ref.replace(day=1)
        return start, _add_months(start, 1)
    if period == "year":
        return date(ref.year, 1, 1), date(ref.year + 1, 1, 1)
    raise ValueError(f"period must be one of {', '.join(PERIODS)}")


def _add_months(d: date, n: int) -> date:
    m = d.month - 1 + n
    y, m = d.year + m // 12, m % 12 + 1
    return date(y, m, min(d.day, calendar.monthrange(y, m)[1]))


def shift_ref(period: str, ref: date, n: int) -> date:
    """Move ``ref`` by ``n`` periods (negative = back in time)."""
    if period == "day":
        return ref + timedelta(days=n)
    if period == "week":
        return ref + timedelta(weeks=n)
    if period == "month":
        return _add_months(ref, n)
    if period == "year":
        return _add_months(ref, 12 * n)
    raise ValueError(f"period must be one of {', '.join(PERIODS)}")


def period_label(period: str, start: date) -> str:
    if period == "day":
        return start.strftime("%a %-d %b %Y")
    if period == "week":
        return "Week of " + start.strftime("%a %-d %b %Y")
    if period == "month":
        return start.strftime("%B %Y")
    return str(start.year)


def utc_bound(d: date) -> str:
    """Local midnight at the start of ``d`` as a naive-UTC SQL timestamp."""
    local = datetime(d.year, d.month, d.day).astimezone()
    return local.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def to_local(utc_text: str) -> datetime:
    return datetime.fromisoformat(utc_text).replace(tzinfo=timezone.utc).astimezone()


def completed_between(conn: sqlite3.Connection, start: date, end: date,
                      project_id: Optional[int] = None) -> list[CompletedItem]:
    lo, hi = utc_bound(start), utc_bound(end)
    proj_sql = " AND t.project_id = ?" if project_id is not None else ""
    params: list = [lo, hi] + ([project_id] if project_id is not None else [])
    items = [
        CompletedItem(
            when=to_local(r["completed_at"]), title=r["title"], kind="task",
            project=r["project"], task_id=r["id"], parent_title=r["parent_title"],
            time_s=r["time_s"])
        for r in conn.execute(
            f"""SELECT t.id, t.title, t.completed_at, pr.name AS project, par.title AS parent_title,
                       (SELECT COALESCE(SUM(duration_s), 0) FROM time_entries te
                         WHERE te.task_id = t.id AND te.stopped_at IS NOT NULL) AS time_s
                FROM tasks t
                LEFT JOIN projects pr ON pr.id = t.project_id
                LEFT JOIN tasks par ON par.id = t.parent_id
                WHERE t.status = 'done' AND t.completed_at IS NOT NULL
                  AND datetime(t.completed_at) >= datetime(?) AND datetime(t.completed_at) < datetime(?)
                  {proj_sql}""", params)
    ]
    proj_sql = " AND rc.project_id = ?" if project_id is not None else ""
    items += [
        CompletedItem(
            when=to_local(r["completed_at"]), title=r["title"], kind="recurrent",
            project=r["project"], task_id=None, parent_title=None, time_s=r["time_s"])
        for r in conn.execute(
            f"""SELECT rc.title, rc.completed_at, rc.time_s, pr.name AS project
                FROM recur_completions rc LEFT JOIN projects pr ON pr.id = rc.project_id
                WHERE datetime(rc.completed_at) >= datetime(?) AND datetime(rc.completed_at) < datetime(?)
                {proj_sql}""", params)
    ]
    items.sort(key=lambda i: i.when)
    return items


def tracked_between(conn: sqlite3.Connection, start: date, end: date,
                    project_id: Optional[int] = None) -> int:
    """Seconds tracked in sessions that started in the period, plus time
    carried by recurrent completions in the period (their sessions were
    deleted with the instance)."""
    lo, hi = utc_bound(start), utc_bound(end)
    if project_id is None:
        live = conn.execute(
            """SELECT COALESCE(SUM(duration_s), 0) FROM time_entries
               WHERE stopped_at IS NOT NULL
                 AND datetime(started_at) >= datetime(?) AND datetime(started_at) < datetime(?)""",
            (lo, hi)).fetchone()[0]
        recur = conn.execute(
            """SELECT COALESCE(SUM(time_s), 0) FROM recur_completions
               WHERE datetime(completed_at) >= datetime(?) AND datetime(completed_at) < datetime(?)""",
            (lo, hi)).fetchone()[0]
    else:
        live = conn.execute(
            """SELECT COALESCE(SUM(te.duration_s), 0) FROM time_entries te
               JOIN tasks t ON t.id = te.task_id
               WHERE te.stopped_at IS NOT NULL AND t.project_id = ?
                 AND datetime(te.started_at) >= datetime(?) AND datetime(te.started_at) < datetime(?)""",
            (project_id, lo, hi)).fetchone()[0]
        recur = conn.execute(
            """SELECT COALESCE(SUM(time_s), 0) FROM recur_completions
               WHERE project_id = ?
                 AND datetime(completed_at) >= datetime(?) AND datetime(completed_at) < datetime(?)""",
            (project_id, lo, hi)).fetchone()[0]
    return live + recur


def get_history(conn: sqlite3.Connection, period: str, ref: date,
                project_id: Optional[int] = None) -> History:
    start, end = period_bounds(period, ref)
    prev_start, prev_end = period_bounds(period, shift_ref(period, ref, -1))
    return History(
        period=period, start=start, end=end, label=period_label(period, start),
        items=completed_between(conn, start, end, project_id),
        tracked_s=tracked_between(conn, start, end, project_id),
        previous_count=len(completed_between(conn, prev_start, prev_end, project_id)),
    )
