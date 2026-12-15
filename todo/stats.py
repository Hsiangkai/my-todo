import sqlite3
from datetime import date, datetime, timedelta
from typing import Optional


def get_overall_stats(conn: sqlite3.Connection) -> dict:
    """Return high-level counts across all tasks."""
    today = date.today().isoformat()

    row = conn.execute(
        """SELECT
               COUNT(*) AS total,
               SUM(status = 'pending') AS pending,
               SUM(status = 'done') AS done
           FROM tasks"""
    ).fetchone()

    # Recurrent completions count as done (those task rows are deleted on done)
    recur_done = conn.execute("SELECT COUNT(*) FROM recur_completions").fetchone()[0]

    # Overdue: pending tasks whose due_date or period_end < today
    overdue = conn.execute(
        """SELECT COUNT(*) FROM tasks
           WHERE status = 'pending'
             AND (
               (recur_pattern IS NULL AND due_date IS NOT NULL AND due_date < ?)
               OR (recur_pattern IS NOT NULL AND period_end < ?)
             )""",
        (today, today),
    ).fetchone()[0]

    total_time_s = conn.execute(
        """SELECT
               COALESCE((SELECT SUM(duration_s) FROM time_entries WHERE stopped_at IS NOT NULL), 0)
             + COALESCE((SELECT SUM(time_s) FROM recur_completions), 0)"""
    ).fetchone()[0]

    return {
        "total": row["total"],
        "pending": row["pending"] or 0,
        "done": (row["done"] or 0) + recur_done,
        "overdue": overdue,
        "total_time_s": total_time_s,
    }


def get_project_stats(conn: sqlite3.Connection) -> list[dict]:
    """Return per-project task counts and time totals."""
    today = date.today().isoformat()

    rows = conn.execute(
        """SELECT
               p.id,
               p.name,
               SUM(t.status = 'pending') AS pending,
               SUM(t.status = 'done') AS done,
               SUM(
                   t.status = 'pending' AND (
                       (t.recur_pattern IS NULL AND t.due_date IS NOT NULL AND t.due_date < ?)
                       OR (t.recur_pattern IS NOT NULL AND t.period_end < ?)
                   )
               ) AS overdue
           FROM projects p
           LEFT JOIN tasks t ON t.project_id = p.id
           GROUP BY p.id
           ORDER BY p.name""",
        (today, today),
    ).fetchall()

    # Time per project: live time_entries + preserved time from completed recurrent periods
    time_rows = conn.execute(
        """SELECT t.project_id, COALESCE(SUM(te.duration_s), 0) AS total_s
           FROM time_entries te
           JOIN tasks t ON t.id = te.task_id
           WHERE te.stopped_at IS NOT NULL
           GROUP BY t.project_id"""
    ).fetchall()
    time_by_project: dict = {r["project_id"]: r["total_s"] for r in time_rows}

    # Add time and done counts from recur_completions
    recur_rows = conn.execute(
        """SELECT project_id, COUNT(*) AS done_count, COALESCE(SUM(time_s), 0) AS total_s
           FROM recur_completions
           GROUP BY project_id"""
    ).fetchall()
    recur_done_by_project: dict = {}
    for r in recur_rows:
        pid = r["project_id"]
        time_by_project[pid] = time_by_project.get(pid, 0) + r["total_s"]
        recur_done_by_project[pid] = recur_done_by_project.get(pid, 0) + r["done_count"]

    result = []
    for row in rows:
        pid = row["id"]
        result.append({
            "id": pid,
            "name": row["name"],
            "pending": row["pending"] or 0,
            "done": (row["done"] or 0) + recur_done_by_project.get(pid, 0),
            "overdue": row["overdue"] or 0,
            "time_s": time_by_project.get(pid, 0),
        })

    # Tasks with no project
    no_proj = conn.execute(
        """SELECT
               SUM(status = 'pending') AS pending,
               SUM(status = 'done') AS done,
               SUM(
                   status = 'pending' AND (
                       (recur_pattern IS NULL AND due_date IS NOT NULL AND due_date < ?)
                       OR (recur_pattern IS NOT NULL AND period_end < ?)
                   )
               ) AS overdue
           FROM tasks WHERE project_id IS NULL""",
        (today, today),
    ).fetchone()

    no_proj_time = time_by_project.get(None, 0)

    no_proj_done = (no_proj["done"] or 0) + recur_done_by_project.get(None, 0)
    if (no_proj["pending"] or 0) + no_proj_done > 0:
        result.append({
            "id": None,
            "name": "(no project)",
            "pending": no_proj["pending"] or 0,
            "done": no_proj_done,
            "overdue": no_proj["overdue"] or 0,
            "time_s": no_proj_time,
        })

    return result


def get_streak_stats(conn: sqlite3.Connection) -> list[dict]:
    """
    Return streak info for each recurrent task chain.
    Streak = consecutive completed periods with no gap.
    """
    # Get all unique anchor chains
    anchors = conn.execute(
        """SELECT DISTINCT anchor_id, title, recur_pattern
           FROM recur_completions
           ORDER BY title"""
    ).fetchall()

    # Also include currently-pending recurrent tasks that have no completions yet
    pending_recur = conn.execute(
        """SELECT id AS anchor_id, title, recur_pattern
           FROM tasks
           WHERE recur_pattern IS NOT NULL
             AND recur_anchor_id = id
             AND id NOT IN (SELECT DISTINCT anchor_id FROM recur_completions)"""
    ).fetchall()

    results = []

    for anchor in list(anchors) + list(pending_recur):
        anchor_id = anchor["anchor_id"]
        title = anchor["title"]
        pattern = anchor["recur_pattern"]

        completions = conn.execute(
            """SELECT period_start, period_end, completed_at
               FROM recur_completions
               WHERE anchor_id = ?
               ORDER BY period_start ASC""",
            (anchor_id,),
        ).fetchall()

        total_completions = len(completions)

        if total_completions == 0:
            results.append({
                "title": title,
                "pattern": pattern,
                "current_streak": 0,
                "best_streak": 0,
                "total_completions": 0,
                "last_completed": None,
            })
            continue

        last_completed = completions[-1]["period_end"]

        # Compute streaks: consecutive periods where each period_start = prev period_end + 1 day
        streaks = []
        current = 1
        for i in range(1, len(completions)):
            prev_end = date.fromisoformat(completions[i - 1]["period_end"])
            curr_start = date.fromisoformat(completions[i]["period_start"])
            if curr_start == prev_end + timedelta(days=1):
                current += 1
            else:
                streaks.append(current)
                current = 1
        streaks.append(current)
        best_streak = max(streaks)

        # Current streak: work backwards from the last completion
        # Check if it's still active: the pending instance's period must not be overdue
        # (i.e., last_completed >= yesterday, meaning no missed period between last done and today)
        current_streak = streaks[-1]
        today = date.today()
        last_end = date.fromisoformat(last_completed)
        # If more than one full period has elapsed since last completion, streak is broken
        from .recurrence import parse_pattern
        try:
            delta = parse_pattern(pattern)
        except ValueError:
            delta = timedelta(days=1)

        days_since = (today - last_end).days
        if days_since > delta.days:
            # Missed at least one full period → streak reset
            current_streak = 0

        results.append({
            "title": title,
            "pattern": pattern,
            "current_streak": current_streak,
            "best_streak": best_streak,
            "total_completions": total_completions,
            "last_completed": last_completed,
        })

    results.sort(key=lambda r: (-r["current_streak"], r["title"]))
    return results


# ---------------------------------------------------------------------------
# Achievements: completion trends, streaks, quality, backlog, time
# ---------------------------------------------------------------------------

def get_achievement_stats(conn: sqlite3.Connection, today: Optional[date] = None,
                          project_id: Optional[int] = None) -> dict:
    """Productivity metrics in local time. Completions include one-shot
    tasks (tasks.completed_at) and recurrent instances (recur_completions);
    quality/backlog metrics cover one-shot tasks only."""
    import statistics
    from collections import Counter

    from .history import completed_between, period_bounds, to_local, tracked_between, utc_bound

    today = today or date.today()
    tomorrow = today + timedelta(days=1)
    items = completed_between(conn, date(1970, 1, 1), tomorrow, project_id)
    per_day = Counter(i.when.date() for i in items)

    def count(start: date, end: date) -> int:
        return sum(n for d, n in per_day.items() if start <= d < end)

    def period_count(period: str, ref: date) -> int:
        return count(*period_bounds(period, ref))

    completed = {
        "today": per_day.get(today, 0),
        "week": period_count("week", today),
        "month": period_count("month", today),
        "year": period_count("year", today),
        "all_time": len(items),
        "last_week": period_count("week", today - timedelta(days=7)),
        "last_month": period_count("month", today.replace(day=1) - timedelta(days=1)),
        "avg_per_day_7": count(today - timedelta(days=6), tomorrow) / 7,
        "avg_per_day_30": count(today - timedelta(days=29), tomorrow) / 30,
    }

    # Daily streak: consecutive days with >= 1 completion. Today without a
    # completion yet doesn't break it; the run may end yesterday.
    days = sorted(per_day)
    longest, longest_end, run = 0, None, 0
    for i, d in enumerate(days):
        run = run + 1 if i and d == days[i - 1] + timedelta(days=1) else 1
        if run > longest:
            longest, longest_end = run, d
    current = 0
    d = today if per_day.get(today) else today - timedelta(days=1)
    while per_day.get(d):
        current += 1
        d -= timedelta(days=1)
    streak = {"current": current, "longest": longest, "longest_end": longest_end}

    weekdays = Counter(i.when.strftime("%A") for i in items)
    hours = Counter(i.when.hour for i in items)
    best_day = max(per_day.items(), key=lambda kv: (kv[1], kv[0])) if per_day else None
    patterns = {
        "best_day": best_day,
        "best_weekday": weekdays.most_common(1)[0] if weekdays else None,
        "peak_hour": hours.most_common(1)[0][0] if hours else None,
        "active_days_30": sum(1 for d in per_day if today - timedelta(days=29) <= d <= today),
        "last_30": [per_day.get(today - timedelta(days=k), 0) for k in range(29, -1, -1)],
        "heatmap": {d: n for d, n in per_day.items() if d > today - timedelta(weeks=26)},
    }

    # One-shot task quality metrics.
    proj = " AND project_id = ?" if project_id is not None else ""
    pargs = [project_id] if project_id is not None else []
    one_shot = conn.execute(
        f"""SELECT title, status, priority, due_date, created_at, completed_at FROM tasks
            WHERE recur_pattern IS NULL{proj}""", pargs).fetchall()
    done = [r for r in one_shot if r["status"] == "done" and r["completed_at"]]
    with_due = [r for r in done if r["due_date"]]
    on_time = sum(1 for r in with_due
                  if to_local(r["completed_at"]).date() <= date.fromisoformat(r["due_date"]))
    leads = [(datetime.fromisoformat(r["completed_at"]) - datetime.fromisoformat(r["created_at"]))
             .total_seconds() / 86400 for r in done]
    since_30 = today - timedelta(days=29)
    in_30 = lambda ts: ts and since_30 <= to_local(ts).date() <= today
    n_done = sum(1 for r in one_shot if r["status"] == "done")
    quality = {
        "completion_rate": n_done / len(one_shot) if one_shot else None,
        "on_time": on_time,
        "with_due": len(with_due),
        "median_lead_days": statistics.median(leads) if leads else None,
        "high_priority_done_30": sum(1 for r in done if r["priority"] == 1 and in_30(r["completed_at"])),
        "created_30": sum(1 for r in one_shot if in_30(r["created_at"])),
        "completed_30": sum(1 for r in done if in_30(r["completed_at"])),
    }

    pending = conn.execute(
        f"""SELECT title, created_at, due_date, period_end, recur_pattern FROM tasks
            WHERE status = 'pending'{proj} ORDER BY datetime(created_at), id""", pargs).fetchall()
    iso_today = today.isoformat()
    due = lambda r: r["period_end"] if r["recur_pattern"] else r["due_date"]
    overdue = sum(1 for r in pending if due(r) and due(r) < iso_today)
    oldest = pending[0] if pending else None
    backlog = {
        "pending": len(pending),
        "overdue": overdue,
        "oldest": (oldest["title"], (today - to_local(oldest["created_at"]).date()).days) if oldest else None,
    }

    # Time tracking.
    sessions = conn.execute(
        f"""SELECT te.duration_s, tk.title FROM time_entries te
            JOIN tasks tk ON tk.id = te.task_id
            WHERE te.stopped_at IS NOT NULL{proj.replace('project_id', 'tk.project_id')}""",
        pargs).fetchall()
    durations = [r["duration_s"] or 0 for r in sessions]
    longest_s = max(sessions, key=lambda r: r["duration_s"] or 0) if sessions else None
    by_task = Counter()
    for r in sessions:
        by_task[r["title"]] += r["duration_s"] or 0
    for r in conn.execute(f"SELECT title, time_s FROM recur_completions WHERE time_s > 0{proj}", pargs):
        by_task[r["title"]] += r["time_s"]
    est = conn.execute(
        f"""SELECT t.est_minutes, SUM(te.duration_s) AS actual FROM tasks t
            JOIN time_entries te ON te.task_id = t.id AND te.stopped_at IS NOT NULL
            WHERE t.status = 'done' AND t.est_minutes IS NOT NULL{proj.replace('project_id', 't.project_id')}
            GROUP BY t.id HAVING actual > 0""", pargs).fetchall()
    ratios = [r["actual"] / (r["est_minutes"] * 60) for r in est]
    week_start, week_end = period_bounds("week", today)
    month_start, month_end = period_bounds("month", today)
    time_stats = {
        "today": tracked_between(conn, today, tomorrow, project_id),
        "week": tracked_between(conn, week_start, week_end, project_id),
        "month": tracked_between(conn, month_start, month_end, project_id),
        "avg_per_day_30": tracked_between(conn, since_30, tomorrow, project_id) / 30,
        "sessions": len(sessions),
        "avg_session": round(sum(durations) / len(durations)) if durations else 0,
        "longest_session": (longest_s["title"], longest_s["duration_s"]) if longest_s else None,
        "top_tasks": by_task.most_common(5),
        "estimate_ratio": statistics.median(ratios) if ratios else None,
        "estimate_n": len(ratios),
    }

    # Breakdowns for charts.
    this_monday = today - timedelta(days=today.weekday())
    weekly = [(this_monday - timedelta(weeks=k),
               count(this_monday - timedelta(weeks=k), this_monday - timedelta(weeks=k - 1)))
              for k in range(11, -1, -1)]
    weekday_counts = Counter(i.when.weekday() for i in items)
    by_type = conn.execute(
        f"""SELECT task_type, COUNT(*) AS n FROM tasks
            WHERE status = 'done' AND task_type IS NOT NULL{proj}
            GROUP BY task_type ORDER BY n DESC, task_type""", pargs).fetchall()
    time_by_project = Counter()
    for r in conn.execute(
            f"""SELECT COALESCE(pr.name, '(no project)') AS name, SUM(te.duration_s) AS s
                FROM time_entries te JOIN tasks tk ON tk.id = te.task_id
                LEFT JOIN projects pr ON pr.id = tk.project_id
                WHERE te.stopped_at IS NOT NULL{proj.replace('project_id', 'tk.project_id')}
                GROUP BY name""", pargs):
        time_by_project[r["name"]] += r["s"] or 0
    for r in conn.execute(
            f"""SELECT COALESCE(pr.name, '(no project)') AS name, SUM(rc.time_s) AS s
                FROM recur_completions rc LEFT JOIN projects pr ON pr.id = rc.project_id
                WHERE rc.time_s > 0{proj.replace('project_id', 'rc.project_id')}
                GROUP BY name""", pargs):
        time_by_project[r["name"]] += r["s"] or 0
    by_project = Counter(i.project or "(no project)" for i in items)
    charts = {
        "weekly": weekly,                                   # [(monday, count)] oldest first
        "by_weekday": [weekday_counts.get(d, 0) for d in range(7)],   # Mon..Sun
        "by_hour": [hours.get(h, 0) for h in range(24)],
        "by_project": sorted(by_project.items(), key=lambda kv: (-kv[1], kv[0] == "(no project)", kv[0])),
        "by_type": [(r["task_type"], r["n"]) for r in by_type],
        "time_by_project": [kv for kv in time_by_project.most_common() if kv[1] > 0],
    }

    return {"completed": completed, "streak": streak, "patterns": patterns,
            "quality": quality, "backlog": backlog, "time": time_stats, "charts": charts}
