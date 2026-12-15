"""Persistence layer for study topic progress and round history."""

import sqlite3
from datetime import datetime, timezone
from typing import Optional

from .models import Progress, StudyHistory, TopicStats


def _row_to_progress(row: sqlite3.Row) -> Progress:
    return Progress(
        topic_id=row["topic_id"],
        subject_id=row["subject_id"],
        status=row["status"],
        last_studied_at=row["last_studied_at"],
        times_studied=row["times_studied"],
        notes=row["notes"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        session_started_at=row["session_started_at"],
    )


def _row_to_history(row: sqlite3.Row) -> StudyHistory:
    return StudyHistory(
        id=row["id"],
        topic_id=row["topic_id"],
        round_num=row["round_num"],
        started_at=row["started_at"],
        finished_at=row["finished_at"],
        days_spent=row["days_spent"],
        notes_snapshot=row["notes_snapshot"],
    )


def get_or_create_progress(
    conn: sqlite3.Connection, topic_id: str, subject_id: str
) -> Progress:
    row = conn.execute(
        "SELECT * FROM study_progress WHERE topic_id = ?", (topic_id,)
    ).fetchone()
    if row is not None:
        return _row_to_progress(row)

    conn.execute(
        "INSERT INTO study_progress (topic_id, subject_id) VALUES (?, ?)",
        (topic_id, subject_id),
    )
    conn.commit()
    row = conn.execute(
        "SELECT * FROM study_progress WHERE topic_id = ?", (topic_id,)
    ).fetchone()
    return _row_to_progress(row)


def update_status(
    conn: sqlite3.Connection, topic_id: str, status: str
) -> Progress:
    current = conn.execute(
        "SELECT * FROM study_progress WHERE topic_id = ?", (topic_id,)
    ).fetchone()

    if status == "in_progress":
        conn.execute(
            """
            UPDATE study_progress
            SET status = 'in_progress',
                session_started_at = datetime('now'),
                last_studied_at = datetime('now'),
                updated_at = datetime('now')
            WHERE topic_id = ?
            """,
            (topic_id,),
        )

    elif status == "done":
        started_at = current["session_started_at"] if current else None
        if started_at is None:
            started_at = datetime.now(timezone.utc).isoformat()
        round_num = (current["times_studied"] if current else 0) + 1
        conn.execute(
            """
            INSERT INTO study_history
                (topic_id, round_num, started_at, finished_at, days_spent, notes_snapshot)
            VALUES (?, ?, ?, datetime('now'),
                    julianday('now') - julianday(?),
                    ?)
            """,
            (
                topic_id,
                round_num,
                started_at,
                started_at,
                current["notes"] if current else None,
            ),
        )
        conn.execute(
            """
            UPDATE study_progress
            SET status = 'done',
                session_started_at = NULL,
                last_studied_at = datetime('now'),
                times_studied = times_studied + 1,
                updated_at = datetime('now')
            WHERE topic_id = ?
            """,
            (topic_id,),
        )

    else:  # 'pending' or any reset
        conn.execute(
            """
            UPDATE study_progress
            SET status = ?,
                session_started_at = NULL,
                updated_at = datetime('now')
            WHERE topic_id = ?
            """,
            (status, topic_id),
        )

    conn.commit()
    row = conn.execute(
        "SELECT * FROM study_progress WHERE topic_id = ?", (topic_id,)
    ).fetchone()
    return _row_to_progress(row)


def get_subject_progress(
    conn: sqlite3.Connection, subject_id: str
) -> dict[str, Progress]:
    rows = conn.execute(
        "SELECT * FROM study_progress WHERE subject_id = ?", (subject_id,)
    ).fetchall()
    return {row["topic_id"]: _row_to_progress(row) for row in rows}


def count_done(
    conn: sqlite3.Connection, subject_id: str
) -> tuple[int, int]:
    row = conn.execute(
        """
        SELECT
            SUM(CASE WHEN status = 'done' THEN 1 ELSE 0 END) AS done_count,
            COUNT(*) AS total_count
        FROM study_progress
        WHERE subject_id = ?
        """,
        (subject_id,),
    ).fetchone()
    return (row["done_count"] or 0, row["total_count"] or 0)


def get_topic_history(
    conn: sqlite3.Connection, topic_id: str
) -> list[StudyHistory]:
    rows = conn.execute(
        "SELECT * FROM study_history WHERE topic_id = ? ORDER BY round_num ASC",
        (topic_id,),
    ).fetchall()
    return [_row_to_history(r) for r in rows]


def get_topic_stats(
    conn: sqlite3.Connection, topic_id: str, estimated_days: int
) -> TopicStats:
    prog = conn.execute(
        "SELECT * FROM study_progress WHERE topic_id = ?", (topic_id,)
    ).fetchone()

    status = prog["status"] if prog else "pending"
    session_started_at = prog["session_started_at"] if prog else None

    history_rows = conn.execute(
        """
        SELECT finished_at, days_spent
        FROM study_history
        WHERE topic_id = ?
        ORDER BY round_num DESC
        """,
        (topic_id,),
    ).fetchall()

    rounds_completed = len(history_rows)
    total_days_spent = sum(r["days_spent"] for r in history_rows)
    avg = total_days_spent / rounds_completed if rounds_completed > 0 else 0.0
    efficiency_ratio = (
        estimated_days / avg
        if rounds_completed > 0 and avg > 0
        else None
    )
    last_finished_at = history_rows[0]["finished_at"] if history_rows else None

    current_session_days = 0.0
    if status == "in_progress" and session_started_at:
        row = conn.execute(
            "SELECT julianday('now') - julianday(?) AS d", (session_started_at,)
        ).fetchone()
        current_session_days = max(0.0, row["d"] or 0.0)

    return TopicStats(
        topic_id=topic_id,
        status=status,
        rounds_completed=rounds_completed,
        total_days_spent=total_days_spent,
        avg_days_per_round=avg,
        estimated_days=estimated_days,
        efficiency_ratio=efficiency_ratio,
        last_started_at=session_started_at,
        last_finished_at=last_finished_at,
        current_session_days=current_session_days,
    )
