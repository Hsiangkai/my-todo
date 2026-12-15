"""One-shot migration from the standalone study_tracking SQLite DB.

Reads ~/.local/share/study_tracking/study.db (or a path passed in)
and copies its progress and study_history rows into the my-todo
study_progress / study_history tables. Idempotent — re-running on
already-migrated data is safe (uses INSERT OR IGNORE for progress
keyed on topic_id, and skips duplicate (topic_id, round_num) pairs
in study_history).
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Optional

from ..db import get_connection, init_db

DEFAULT_OLD_DB = Path.home() / ".local" / "share" / "study_tracking" / "study.db"


def migrate(
    old_db_path: Path = DEFAULT_OLD_DB,
    target: Optional[sqlite3.Connection] = None,
) -> tuple[int, int]:
    """Copy rows from the legacy study_tracking DB into my-todo.

    Returns (progress_inserted, history_inserted).
    """
    if not old_db_path.exists():
        raise FileNotFoundError(f"No legacy study DB at {old_db_path}")

    if target is None:
        target = get_connection()
        init_db(target)

    src = sqlite3.connect(str(old_db_path))
    src.row_factory = sqlite3.Row

    progress_rows = src.execute("SELECT * FROM progress").fetchall()
    history_rows = src.execute("SELECT * FROM study_history").fetchall()

    p_inserted = 0
    for r in progress_rows:
        cur = target.execute(
            """
            INSERT OR IGNORE INTO study_progress (
                topic_id, subject_id, status, last_studied_at,
                session_started_at, times_studied, notes,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                r["topic_id"], r["subject_id"], r["status"],
                r["last_studied_at"], r["session_started_at"],
                r["times_studied"], r["notes"],
                r["created_at"], r["updated_at"],
            ),
        )
        p_inserted += cur.rowcount

    h_inserted = 0
    for r in history_rows:
        existing = target.execute(
            """
            SELECT 1 FROM study_history
            WHERE topic_id = ? AND round_num = ?
            """,
            (r["topic_id"], r["round_num"]),
        ).fetchone()
        if existing:
            continue
        target.execute(
            """
            INSERT INTO study_history (
                topic_id, round_num, started_at, finished_at,
                days_spent, notes_snapshot
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                r["topic_id"], r["round_num"], r["started_at"],
                r["finished_at"], r["days_spent"], r["notes_snapshot"],
            ),
        )
        h_inserted += 1

    target.commit()
    src.close()
    return (p_inserted, h_inserted)
