"""Monthly reports: a frozen, archived snapshot of one calendar month.

A report is built from the live data (history.py helpers, local time),
then stored in the ``reports`` table as JSON plus a Markdown rendering.
Stored reports never change unless regenerated with ``force=True``.
"""

from __future__ import annotations

import calendar
import json
import sqlite3
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from typing import Optional

from .history import completed_between, to_local, tracked_between, utc_bound


class ReportExists(Exception):
    pass


def previous_month(today: Optional[date] = None) -> tuple[int, int]:
    first = (today or date.today()).replace(day=1)
    last = first - timedelta(days=1)
    return last.year, last.month


def parse_period(text: str) -> tuple[int, int]:
    """'YYYY-MM' -> (year, month); ValueError if malformed."""
    y, m = text.split("-")
    year, month = int(y), int(m)
    if not (1 <= month <= 12 and 1970 <= year <= 9999) or len(y) != 4:
        raise ValueError(f"bad month {text!r}; use YYYY-MM")
    return year, month


def _bounds(year: int, month: int) -> tuple[date, date]:
    start = date(year, month, 1)
    return start, date(year + (month == 12), month % 12 + 1, 1)


def build_month_report(conn: sqlite3.Connection, year: int, month: int) -> dict:
    start, end = _bounds(year, month)
    prev_start, prev_end = _bounds(*previous_month(start))
    items = completed_between(conn, start, end)
    per_day = Counter(i.when.date() for i in items)
    ndays = (end - start).days

    longest = run = 0
    for k in range(ndays):
        run = run + 1 if per_day.get(start + timedelta(days=k)) else 0
        longest = max(longest, run)
    best = max(per_day.items(), key=lambda kv: (kv[1], -kv[0].toordinal()), default=None)

    lo, hi = utc_bound(start), utc_bound(end)
    in_month = "datetime({col}) >= datetime(?) AND datetime({col}) < datetime(?)"

    # Per project: completions in the month and time tracked in the month.
    by_project: dict[str, dict] = {}
    for i in items:
        name = i.project or "(no project)"
        by_project.setdefault(name, {"name": name, "done": 0, "time_s": 0})["done"] += 1
    for r in conn.execute(
            f"""SELECT COALESCE(pr.name, '(no project)') AS name, SUM(te.duration_s) AS s
                FROM time_entries te JOIN tasks t ON t.id = te.task_id
                LEFT JOIN projects pr ON pr.id = t.project_id
                WHERE te.stopped_at IS NOT NULL AND {in_month.format(col='te.started_at')}
                GROUP BY name""", (lo, hi)):
        by_project.setdefault(r["name"], {"name": r["name"], "done": 0, "time_s": 0})["time_s"] += r["s"] or 0
    for r in conn.execute(
            f"""SELECT COALESCE(pr.name, '(no project)') AS name, SUM(rc.time_s) AS s
                FROM recur_completions rc LEFT JOIN projects pr ON pr.id = rc.project_id
                WHERE {in_month.format(col='rc.completed_at')} GROUP BY name""", (lo, hi)):
        if r["s"]:
            by_project.setdefault(r["name"], {"name": r["name"], "done": 0, "time_s": 0})["time_s"] += r["s"]

    done_rows = conn.execute(
        f"""SELECT title, priority, due_date, task_type, completed_at FROM tasks
            WHERE status = 'done' AND recur_pattern IS NULL AND completed_at IS NOT NULL
              AND {in_month.format(col='completed_at')}
            ORDER BY datetime(completed_at)""", (lo, hi)).fetchall()
    with_due = [r for r in done_rows if r["due_date"]]
    created = conn.execute(
        f"SELECT COUNT(*) FROM tasks WHERE recur_pattern IS NULL AND {in_month.format(col='created_at')}",
        (lo, hi)).fetchone()[0]
    by_type = Counter(r["task_type"] for r in done_rows if r["task_type"])

    top_time = Counter()
    for r in conn.execute(
            f"""SELECT t.title, SUM(te.duration_s) AS s FROM time_entries te JOIN tasks t ON t.id = te.task_id
                WHERE te.stopped_at IS NOT NULL AND {in_month.format(col='te.started_at')}
                GROUP BY t.id""", (lo, hi)):
        top_time[r["title"]] += r["s"] or 0
    for r in conn.execute(
            f"SELECT title, time_s FROM recur_completions WHERE time_s > 0 AND {in_month.format(col='completed_at')}",
            (lo, hi)):
        top_time[r["title"]] += r["time_s"]

    return {
        "kind": "month",
        "period": f"{year}-{month:02d}",
        "label": start.strftime("%B %Y"),
        "prev_label": prev_start.strftime("%B"),
        "start": start.isoformat(),
        "end": end.isoformat(),
        "generated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "summary": {
            "done": len(items),
            "prev_done": len(completed_between(conn, prev_start, prev_end)),
            "tracked_s": tracked_between(conn, start, end),
            "prev_tracked_s": tracked_between(conn, prev_start, prev_end),
            "active_days": len(per_day),
            "days_in_month": ndays,
            "best_day": [best[0].isoformat(), best[1]] if best else None,
            "longest_streak": longest,
        },
        "by_day": [per_day.get(start + timedelta(days=k), 0) for k in range(ndays)],
        "by_project": sorted(by_project.values(), key=lambda p: (-p["done"], -p["time_s"], p["name"])),
        "by_type": sorted(([k, n] for k, n in by_type.items()), key=lambda kv: (-kv[1], kv[0])),
        "quality": {
            "completed": len(done_rows),
            "created": created,
            "with_due": len(with_due),
            "on_time": sum(1 for r in with_due
                           if to_local(r["completed_at"]).date() <= date.fromisoformat(r["due_date"])),
        },
        "top_time": [[t, s] for t, s in top_time.most_common(5) if s > 0],
        "high_priority": [{"title": r["title"], "date": to_local(r["completed_at"]).date().isoformat()}
                          for r in done_rows if r["priority"] == 1],
        "items": [{
            "date": i.when.date().isoformat(), "time": i.when.strftime("%H:%M"), "title": i.title,
            "project": i.project, "parent": i.parent_title, "kind": i.kind, "time_s": i.time_s,
            "task_id": i.task_id,
        } for i in items],
    }


def _dur(seconds: int) -> str:
    h, m = divmod(round(seconds / 60), 60)
    return f"{h}h {m:02d}m" if h else f"{m}m"


def render_markdown(r: dict) -> str:
    s, q = r["summary"], r["quality"]
    delta = s["done"] - s["prev_done"]
    lines = [
        f"# {r['label']}",
        "",
        f"**{s['done']}** completed ({'+' if delta > 0 else ''}{delta} vs {r['prev_label']}) · "
        f"**{_dur(s['tracked_s'])}** tracked · active on **{s['active_days']}/{s['days_in_month']}** days",
        "",
    ]
    if s["best_day"]:
        best = date.fromisoformat(s["best_day"][0])
        lines.append(f"- Best day: {best:%a %-d %b} ({s['best_day'][1]} done)")
    lines.append(f"- Longest streak this month: {s['longest_streak']} days")
    if q["with_due"]:
        lines.append(f"- On time: {q['on_time']}/{q['with_due']} tasks with a due date")
    lines.append(f"- Created {q['created']}, completed {q['completed']} one-off tasks")
    if r["by_project"]:
        lines += ["", "## By project", "", "| Project | Done | Time |", "|---|---:|---:|"]
        lines += [f"| {p['name']} | {p['done']} | {_dur(p['time_s'])} |" for p in r["by_project"]]
    if r["by_type"]:
        lines += ["", "## By type", ""] + [f"- {k}: {n}" for k, n in r["by_type"]]
    if r["high_priority"]:
        lines += ["", "## High-priority done", ""] + [f"- {h['title']}" for h in r["high_priority"]]
    if r["top_time"]:
        lines += ["", "## Most time", ""] + [f"- {t}: {_dur(sec)}" for t, sec in r["top_time"]]
    if r["items"]:
        lines += ["", "## Completed", ""]
        day = None
        for i in r["items"]:
            if i["date"] != day:
                day = i["date"]
                lines += ["", f"### {date.fromisoformat(day):%a %-d %b}", ""]
            extra = [x for x in (i["project"], f"in {i['parent']}" if i["parent"] else None,
                                 "recurrent" if i["kind"] == "recurrent" else None) if x]
            lines.append(f"- {i['title']}" + (f" ({', '.join(extra)})" if extra else ""))
    return "\n".join(lines).replace("\n\n\n", "\n\n") + "\n"


# ---------------------------------------------------------------------------
# Archive
# ---------------------------------------------------------------------------

def generate_month_report(conn: sqlite3.Connection, year: int, month: int,
                          force: bool = False) -> dict:
    period = f"{year}-{month:02d}"
    exists = conn.execute("SELECT 1 FROM reports WHERE kind = 'month' AND period = ?", (period,)).fetchone()
    if exists and not force:
        raise ReportExists(period)
    data = build_month_report(conn, year, month)
    conn.execute(
        """INSERT INTO reports (kind, period, data, markdown, generated_at)
           VALUES ('month', ?, ?, ?, ?)
           ON CONFLICT(kind, period) DO UPDATE SET
             data = excluded.data, markdown = excluded.markdown, generated_at = excluded.generated_at""",
        (period, json.dumps(data), render_markdown(data), data["generated_at"]))
    conn.commit()
    return data


def get_report(conn: sqlite3.Connection, period: str) -> Optional[dict]:
    row = conn.execute("SELECT * FROM reports WHERE kind = 'month' AND period = ?", (period,)).fetchone()
    if row is None:
        return None
    return {"period": row["period"], "data": json.loads(row["data"]),
            "markdown": row["markdown"], "generated_at": row["generated_at"]}


def list_reports(conn: sqlite3.Connection) -> list[dict]:
    out = []
    for row in conn.execute("SELECT period, data, generated_at FROM reports WHERE kind = 'month' "
                            "ORDER BY period DESC"):
        d = json.loads(row["data"])
        out.append({"period": row["period"], "label": d["label"], "generated_at": row["generated_at"],
                    "done": d["summary"]["done"], "prev_done": d["summary"]["prev_done"],
                    "tracked_s": d["summary"]["tracked_s"], "active_days": d["summary"]["active_days"],
                    "by_day": d["by_day"]})
    return out


def months_with_activity(conn: sqlite3.Connection, before: date) -> list[tuple[int, int]]:
    """(year, month) of every month before ``before`` that has completions
    or tracked time, oldest first."""
    stamps = [r[0] for r in conn.execute(
        """SELECT completed_at FROM tasks WHERE completed_at IS NOT NULL
           UNION ALL SELECT completed_at FROM recur_completions
           UNION ALL SELECT started_at FROM time_entries WHERE stopped_at IS NOT NULL""")]
    months = {(d.year, d.month) for d in (to_local(s).date() for s in stamps)}
    limit = (before.year, before.month)
    return sorted(m for m in months if m < limit)
