import sqlite3
from datetime import datetime
from typing import Optional

from . import timelog
from .models import ActiveSession, TimeEntry
from .tasks import get_project_by_id, get_task


# ---------------------------------------------------------------------------
# Row helpers
# ---------------------------------------------------------------------------

def _row_to_entry(row: sqlite3.Row) -> TimeEntry:
    return TimeEntry(
        id=row["id"],
        task_id=row["task_id"],
        started_at=row["started_at"],
        stopped_at=row["stopped_at"],
        duration_s=row["duration_s"],
    )


def _row_to_session(row: sqlite3.Row) -> ActiveSession:
    return ActiveSession(task_id=row["task_id"], started_at=row["started_at"])


# ---------------------------------------------------------------------------
# Active session
# ---------------------------------------------------------------------------

def get_active_session(conn: sqlite3.Connection) -> Optional[ActiveSession]:
    row = conn.execute("SELECT * FROM active_session WHERE id = 1").fetchone()
    return _row_to_session(row) if row else None


def _stop_session(
    conn: sqlite3.Connection, session: ActiveSession, now: Optional[str] = None,
) -> int:
    """Close the open time_entry for session at ``now`` (naive UTC ISO,
    default: current time); return duration_s."""
    if now is None:
        now = datetime.utcnow().isoformat()
    started = datetime.fromisoformat(session.started_at)
    stopped = datetime.fromisoformat(now)
    duration_s = max(0, int((stopped - started).total_seconds()))

    conn.execute(
        """UPDATE time_entries
           SET stopped_at = ?, duration_s = ?
           WHERE task_id = ? AND stopped_at IS NULL""",
        (now, duration_s, session.task_id),
    )
    conn.execute("DELETE FROM active_session WHERE id = 1")
    conn.commit()
    return duration_s


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def start_timer(conn: sqlite3.Connection, task_id: int) -> Optional[int]:
    """
    Start timing task_id. Auto-stops any running session first.
    Returns the task_id of the session that was auto-stopped, or None.
    """
    task = get_task(conn, task_id)
    if task is None:
        raise ValueError(f"Task {task_id} not found")

    stopped_task_id: Optional[int] = None
    existing = get_active_session(conn)
    if existing:
        stopped_task_id = existing.task_id
        _stop_session(conn, existing)

    now = datetime.utcnow().isoformat()
    # Insert open time_entry for crash safety
    conn.execute(
        "INSERT INTO time_entries (task_id, started_at) VALUES (?, ?)",
        (task_id, now),
    )
    conn.execute(
        "INSERT OR REPLACE INTO active_session (id, task_id, started_at) VALUES (1, ?, ?)",
        (task_id, now),
    )
    conn.commit()
    project = get_project_by_id(conn, task.project_id) if task.project_id else None
    timelog.notify_start(task.title, project.name if project else None, now)
    return stopped_task_id


def stop_timer(conn: sqlite3.Connection) -> tuple[int, int]:
    """
    Stop the active session.
    Returns (task_id, duration_s).
    Raises ValueError if no session is running.
    """
    session = get_active_session(conn)
    if session is None:
        raise ValueError("No timer is currently running")
    now = datetime.utcnow().isoformat()
    duration_s = _stop_session(conn, session, now)
    timelog.notify_stop(now)
    return session.task_id, duration_s


def get_log(conn: sqlite3.Connection, task_id: int) -> dict:
    """
    Return time log for task_id including all subtasks (recursive).
    Returns:
        {
          "total_s": int,
          "by_task": [{"task_id": int, "title": str, "total_s": int, "sessions": [TimeEntry]}]
        }
    """
    task = get_task(conn, task_id)
    if task is None:
        raise ValueError(f"Task {task_id} not found")

    rows = conn.execute(
        """
        WITH RECURSIVE subtree(id) AS (
            SELECT ?
            UNION ALL
            SELECT t.id FROM tasks t JOIN subtree s ON t.parent_id = s.id
        )
        SELECT
            te.id, te.task_id, te.started_at, te.stopped_at, te.duration_s,
            t.title
        FROM time_entries te
        JOIN subtree ON te.task_id = subtree.id
        JOIN tasks t ON t.id = te.task_id
        WHERE te.stopped_at IS NOT NULL
        ORDER BY te.started_at
        """,
        (task_id,),
    ).fetchall()

    # Group by task_id
    by_task: dict[int, dict] = {}
    for row in rows:
        tid = row["task_id"]
        if tid not in by_task:
            by_task[tid] = {"task_id": tid, "title": row["title"], "total_s": 0, "sessions": []}
        entry = TimeEntry(
            id=row["id"],
            task_id=tid,
            started_at=row["started_at"],
            stopped_at=row["stopped_at"],
            duration_s=row["duration_s"],
        )
        by_task[tid]["sessions"].append(entry)
        by_task[tid]["total_s"] += row["duration_s"] or 0

    total_s = sum(t["total_s"] for t in by_task.values())
    return {"total_s": total_s, "by_task": list(by_task.values())}


def format_duration(seconds: int) -> str:
    """Convert seconds to human-readable string like '1h 23m 45s'."""
    h = seconds // 3600
    m = (seconds % 3600) // 60
    s = seconds % 60
    parts = []
    if h:
        parts.append(f"{h}h")
    if m or h:
        parts.append(f"{m}m")
    parts.append(f"{s}s")
    return " ".join(parts)
