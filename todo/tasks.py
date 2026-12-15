import sqlite3
from datetime import date, datetime, timedelta, timezone
from typing import Optional

from . import timelog
from .models import Project, Task
from .recurrence import advance_to_current, next_period, parse_pattern


# ---------------------------------------------------------------------------
# Row → dataclass helpers
# ---------------------------------------------------------------------------

def _row_to_project(row: sqlite3.Row) -> Project:
    return Project(id=row["id"], name=row["name"], desc=row["desc"])


def _row_to_task(row: sqlite3.Row) -> Task:
    return Task(
        id=row["id"],
        project_id=row["project_id"],
        parent_id=row["parent_id"],
        title=row["title"],
        notes=row["notes"],
        status=row["status"],
        priority=row["priority"],
        due_date=row["due_date"],
        recur_pattern=row["recur_pattern"],
        recur_anchor_id=row["recur_anchor_id"],
        period_start=row["period_start"],
        period_end=row["period_end"],
        gcal_event_id=row["gcal_event_id"],
        focused=bool(row["focused"]),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        url=row["url"],
        task_type=row["task_type"],
        est_minutes=row["est_minutes"],
        external_id=row["external_id"],
        completed_at=row["completed_at"],
    )


# ---------------------------------------------------------------------------
# Projects
# ---------------------------------------------------------------------------

def create_project(conn: sqlite3.Connection, name: str, desc: Optional[str] = None) -> Project:
    cur = conn.execute(
        "INSERT INTO projects (name, desc) VALUES (?, ?)",
        (name, desc),
    )
    conn.commit()
    return get_project_by_id(conn, cur.lastrowid)


def get_project_by_id(conn: sqlite3.Connection, project_id: int) -> Optional[Project]:
    row = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
    return _row_to_project(row) if row else None


def get_project_by_name(conn: sqlite3.Connection, name: str) -> Optional[Project]:
    row = conn.execute("SELECT * FROM projects WHERE name = ?", (name,)).fetchone()
    return _row_to_project(row) if row else None


def list_projects(conn: sqlite3.Connection) -> list[Project]:
    rows = conn.execute("SELECT * FROM projects ORDER BY name").fetchall()
    return [_row_to_project(r) for r in rows]


def list_projects_ordered(conn: sqlite3.Connection) -> list[Project]:
    """Projects in the user's chosen order; never-ordered ones last, by name."""
    rows = conn.execute(
        "SELECT * FROM projects ORDER BY position IS NULL, position, name"
    ).fetchall()
    return [_row_to_project(r) for r in rows]


def reorder_projects(conn: sqlite3.Connection, project_ids: list[int]) -> None:
    """Apply a new relative order for ``project_ids``.

    The ids may be a subset (e.g. only the groups visible on a filtered
    page): they are placed, in the given order, into the slots they
    already occupy, and every other project keeps its place.
    """
    current = [p.id for p in list_projects_ordered(conn)]
    known = set(current)
    moved = [pid for pid in dict.fromkeys(project_ids) if pid in known]
    moved_set = set(moved)
    it = iter(moved)
    merged = [next(it) if pid in moved_set else pid for pid in current]
    conn.executemany(
        "UPDATE projects SET position = ? WHERE id = ?",
        [(pos, pid) for pos, pid in enumerate(merged)],
    )
    conn.commit()


def delete_project(conn: sqlite3.Connection, project_id: int, force: bool = False) -> None:
    if not force:
        count = conn.execute(
            "SELECT COUNT(*) FROM tasks WHERE project_id = ?", (project_id,)
        ).fetchone()[0]
        if count > 0:
            raise ValueError(
                f"Project has {count} task(s). Use --force to delete anyway (tasks will lose their project)."
            )
    conn.execute("DELETE FROM projects WHERE id = ?", (project_id,))
    conn.commit()


# ---------------------------------------------------------------------------
# Tasks — CRUD
# ---------------------------------------------------------------------------

def create_task(
    conn: sqlite3.Connection,
    title: str,
    project_id: Optional[int] = None,
    parent_id: Optional[int] = None,
    notes: Optional[str] = None,
    priority: int = 2,
    due_date: Optional[str] = None,
    recur_pattern: Optional[str] = None,
    period_start: Optional[str] = None,
    period_end: Optional[str] = None,
    recur_anchor_id: Optional[int] = None,
    url: Optional[str] = None,
    task_type: Optional[str] = None,
    est_minutes: Optional[int] = None,
    external_id: Optional[str] = None,
) -> Task:
    if recur_pattern:
        parse_pattern(recur_pattern)  # validate early
        today = date.today().isoformat()
        if period_start is None:
            period_start = today
        if period_end is None:
            # end = start + delta - 1 day
            delta = parse_pattern(recur_pattern)
            from datetime import timedelta
            end = date.fromisoformat(period_start) + delta - timedelta(days=1)
            period_end = end.isoformat()

    cur = conn.execute(
        """INSERT INTO tasks
           (project_id, parent_id, title, notes, priority, due_date,
            recur_pattern, recur_anchor_id, period_start, period_end,
            url, task_type, est_minutes, external_id)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            project_id, parent_id, title, notes, priority, due_date,
            recur_pattern, recur_anchor_id, period_start, period_end,
            url, task_type, est_minutes, external_id,
        ),
    )
    task_id = cur.lastrowid

    # For recurrent tasks with no explicit anchor (first in chain), self-reference
    if recur_pattern and recur_anchor_id is None:
        conn.execute(
            "UPDATE tasks SET recur_anchor_id = ? WHERE id = ?",
            (task_id, task_id),
        )

    conn.commit()
    return get_task(conn, task_id)


def get_task_by_external_id(conn: sqlite3.Connection, external_id: str) -> Optional[Task]:
    row = conn.execute("SELECT * FROM tasks WHERE external_id = ?", (external_id,)).fetchone()
    return _row_to_task(row) if row else None


def get_task(conn: sqlite3.Connection, task_id: int) -> Optional[Task]:
    row = conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
    return _row_to_task(row) if row else None


def list_tasks(
    conn: sqlite3.Connection,
    project_id: Optional[int] = None,
    status: Optional[str] = None,  # 'pending' | 'done' | None (all)
    parent_id: Optional[int] = -1,  # -1 = top-level only, None = any
    focused: Optional[bool] = None,
) -> list[Task]:
    sql = "SELECT * FROM tasks WHERE 1=1"
    params: list = []

    if project_id is not None:
        sql += " AND project_id = ?"
        params.append(project_id)

    if status is not None:
        sql += " AND status = ?"
        params.append(status)

    if parent_id == -1:
        sql += " AND parent_id IS NULL"
    elif parent_id is not None:
        sql += " AND parent_id = ?"
        params.append(parent_id)

    if focused is not None:
        sql += " AND focused = ?"
        params.append(1 if focused else 0)

    sql += " ORDER BY priority ASC, due_date ASC NULLS LAST, id ASC"
    rows = conn.execute(sql, params).fetchall()
    return [_row_to_task(r) for r in rows]


def _search_terms(text: str) -> list[str]:
    import shlex
    try:
        return [w for w in shlex.split(text) if w]
    except ValueError:  # unbalanced quote: fall back to plain words
        return text.split()


def search_tasks(
    conn: sqlite3.Connection,
    text: str,
    project_id: Optional[int] = None,
    status: Optional[str] = None,       # 'pending' | 'done' | None (both)
    task_type: Optional[str] = None,
    priority: Optional[int] = None,
    limit: Optional[int] = None,
) -> list[Task]:
    """Tasks at any depth whose title, notes, url, external_id or project
    name contain every word of ``text`` (case-insensitive; "quoted phrases" match as a
    whole). Pending first, then by priority, due date and id."""
    sql = "SELECT * FROM tasks WHERE 1=1"
    params: list = []
    for term in _search_terms(text):
        like = "%" + term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        sql += (" AND (title LIKE ? ESCAPE '\\' OR notes LIKE ? ESCAPE '\\'"
                " OR url LIKE ? ESCAPE '\\' OR external_id LIKE ? ESCAPE '\\'"
                " OR project_id IN (SELECT id FROM projects WHERE name LIKE ? ESCAPE '\\'))")
        params += [like] * 5
    for col, val in (("project_id", project_id), ("status", status),
                     ("task_type", task_type), ("priority", priority)):
        if val is not None:
            sql += f" AND {col} = ?"
            params.append(val)
    sql += " ORDER BY status = 'done', priority ASC, due_date ASC NULLS LAST, id ASC"
    if limit:
        sql += " LIMIT ?"
        params.append(limit)
    return [_row_to_task(r) for r in conn.execute(sql, params)]


def get_children(conn: sqlite3.Connection, task_id: int) -> list[Task]:
    rows = conn.execute(
        "SELECT * FROM tasks WHERE parent_id = ? ORDER BY priority ASC, id ASC",
        (task_id,),
    ).fetchall()
    return [_row_to_task(r) for r in rows]


def update_task(
    conn: sqlite3.Connection,
    task_id: int,
    **fields,
) -> Task:
    allowed = {
        "title", "notes", "priority", "due_date", "status",
        "project_id", "gcal_event_id", "period_start", "period_end",
        "url", "task_type", "est_minutes", "external_id", "parent_id",
    }
    updates = {k: v for k, v in fields.items() if k in allowed and v is not None}
    if not updates:
        return get_task(conn, task_id)
    updates["updated_at"] = datetime.utcnow().isoformat()
    set_clause = ", ".join(f"{k} = ?" for k in updates)
    values = list(updates.values()) + [task_id]
    conn.execute(f"UPDATE tasks SET {set_clause} WHERE id = ?", values)
    conn.commit()
    return get_task(conn, task_id)


def clear_task_fields(conn: sqlite3.Connection, task_id: int, fields: list[str]) -> Task:
    """Set nullable fields back to NULL (update_task skips None values)."""
    allowed = {"notes", "due_date", "project_id", "url", "task_type", "est_minutes",
               "external_id", "parent_id"}
    names = [f for f in fields if f in allowed]
    if not names:
        return get_task(conn, task_id)
    set_clause = ", ".join(f"{k} = NULL" for k in names)
    conn.execute(
        f"UPDATE tasks SET {set_clause}, updated_at = ? WHERE id = ?",
        (datetime.utcnow().isoformat(), task_id),
    )
    conn.commit()
    return get_task(conn, task_id)


def delete_task(conn: sqlite3.Connection, task_id: int) -> None:
    conn.execute("DELETE FROM tasks WHERE id = ?", (task_id,))
    conn.commit()


def auto_focus_overdue(conn: sqlite3.Connection) -> int:
    """Mark every pending task that is overdue or due by tomorrow as focused.

    Returns the number of rows promoted. Idempotent — already-focused
    tasks are skipped, so this is safe to call on every TUI refresh.
    Pure side-effect: callers list the focus list afterwards.
    """
    cutoff = (date.today() + timedelta(days=1)).isoformat()
    cur = conn.execute(
        """
        UPDATE tasks
        SET focused = 1, updated_at = datetime('now')
        WHERE status = 'pending'
          AND due_date IS NOT NULL
          AND due_date <= ?
          AND focused = 0
        """,
        (cutoff,),
    )
    conn.commit()
    return cur.rowcount


def toggle_focus(conn: sqlite3.Connection, task_id: int) -> Task:
    task = get_task(conn, task_id)
    if task is None:
        raise ValueError(f"Task {task_id} not found")
    new_focused = 0 if task.focused else 1
    conn.execute(
        "UPDATE tasks SET focused = ?, updated_at = datetime('now') WHERE id = ?",
        (new_focused, task_id),
    )
    conn.commit()
    return get_task(conn, task_id)


# ---------------------------------------------------------------------------
# Mark done — one-shot vs recurrent
# ---------------------------------------------------------------------------

def mark_undone(conn: sqlite3.Connection, task_id: int) -> Task:
    """Revert a 'done' task back to 'pending'.

    No-op for tasks already pending. Recurrent tasks are deleted on
    completion, so there is no row to revert — callers should not
    call this on a recurrent chain (the row simply won't exist).
    """
    task = get_task(conn, task_id)
    if task is None:
        raise ValueError(f"Task {task_id} not found")
    if task.status == "pending":
        return task
    conn.execute(
        "UPDATE tasks SET status = 'pending', completed_at = NULL, updated_at = datetime('now') WHERE id = ?",
        (task_id,),
    )
    conn.commit()
    return get_task(conn, task_id)


def mark_done(conn: sqlite3.Connection, task_id: int) -> Optional[Task]:
    """
    Mark a task done.
    - One-shot: set status='done', return None (no successor).
    - Recurrent: delete current instance, create next period instance, return it.
    """
    task = get_task(conn, task_id)
    if task is None:
        raise ValueError(f"Task {task_id} not found")

    if task.recur_pattern is None:
        # One-shot
        conn.execute(
            "UPDATE tasks SET status = 'done', completed_at = datetime('now'), updated_at = datetime('now') WHERE id = ?",
            (task_id,),
        )
        conn.commit()
        return None

    # Recurrent: compute next period
    today = date.today()
    period_end = date.fromisoformat(task.period_end)

    if today <= period_end:
        new_start, new_end = next_period(
            date.fromisoformat(task.period_start), period_end, task.recur_pattern
        )
    else:
        new_start, new_end = advance_to_current(period_end, task.recur_pattern, today)

    # Stable chain key: anchor_id may be None if FK was previously NULLed, fall back to own id
    chain_id = task.recur_anchor_id if task.recur_anchor_id is not None else task.id

    # Auto-stop any running session on this task so its time is captured
    active = conn.execute(
        "SELECT task_id, started_at FROM active_session WHERE id = 1 AND task_id = ?",
        (task_id,),
    ).fetchone()
    if active:
        now = datetime.now(timezone.utc).replace(tzinfo=None).isoformat()
        started = datetime.fromisoformat(active["started_at"])
        duration_s_running = max(0, int((datetime.fromisoformat(now) - started).total_seconds()))
        conn.execute(
            "UPDATE time_entries SET stopped_at = ?, duration_s = ? WHERE task_id = ? AND stopped_at IS NULL",
            (now, duration_s_running, task_id),
        )
        conn.execute("DELETE FROM active_session WHERE id = 1")
        timelog.notify_stop(now)

    # Capture time logged on this instance before it gets CASCADE-deleted
    time_s = conn.execute(
        "SELECT COALESCE(SUM(duration_s), 0) FROM time_entries WHERE task_id = ? AND stopped_at IS NOT NULL",
        (task_id,),
    ).fetchone()[0]

    # Record completion for streak tracking (before deleting the instance)
    conn.execute(
        """INSERT INTO recur_completions (anchor_id, project_id, title, recur_pattern, period_start, period_end, time_s)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (chain_id, task.project_id, task.title, task.recur_pattern, task.period_start, task.period_end, time_s),
    )

    # Create next instance before deleting current (avoids FK issues)
    next_task = create_task(
        conn,
        title=task.title,
        project_id=task.project_id,
        parent_id=task.parent_id,
        notes=task.notes,
        priority=task.priority,
        due_date=task.due_date,
        recur_pattern=task.recur_pattern,
        recur_anchor_id=chain_id,
        period_start=new_start.isoformat(),
        period_end=new_end.isoformat(),
    )

    # Delete completed instance (CASCADE removes its time_entries)
    delete_task(conn, task_id)

    return next_task
