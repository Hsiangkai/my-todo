"""Data-fetching helpers and read-only Textual dashboard.

Combines the my-todo task list and the study tracker into a single
overview screen. Pure-function helpers live in this module so the TUI
can stay a thin renderer (and so they're easy to unit-test).
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime
from typing import Optional

from .models import Task
from .study.loader import get_all_topic_ids
from .study.models import Subject
from .tasks import _row_to_task


# ---------------------------------------------------------------------------
# Data records returned to the renderer
# ---------------------------------------------------------------------------

@dataclass
class ActiveTimerInfo:
    task_id: int
    task_title: str
    duration_s: int


@dataclass
class StudyTopicInProgress:
    subject_id: str
    subject_title: str
    topic_id: str
    topic_title: str
    estimated_days: int
    current_session_days: float


@dataclass
class SubjectSummary:
    id: str
    title: str
    done: int
    total: int  # number of leaf topics tracked
    percent: int  # 0-100


# ---------------------------------------------------------------------------
# Tasks
# ---------------------------------------------------------------------------

def get_focused_tasks(conn: sqlite3.Connection) -> list[Task]:
    """All pending focused tasks, in display order."""
    rows = conn.execute(
        """
        SELECT * FROM tasks
        WHERE status = 'pending' AND focused = 1
        ORDER BY priority ASC, due_date ASC NULLS LAST, id ASC
        """
    ).fetchall()
    return [_row_to_task(r) for r in rows]


def get_active_timer(conn: sqlite3.Connection) -> Optional[ActiveTimerInfo]:
    """Currently-running timer with elapsed seconds, or None."""
    row = conn.execute(
        """
        SELECT a.task_id, a.started_at, t.title
        FROM active_session a
        JOIN tasks t ON t.id = a.task_id
        WHERE a.id = 1
        """
    ).fetchone()
    if row is None:
        return None
    started = datetime.fromisoformat(row["started_at"])
    duration_s = max(0, int((datetime.utcnow() - started).total_seconds()))
    return ActiveTimerInfo(
        task_id=row["task_id"],
        task_title=row["title"],
        duration_s=duration_s,
    )


# ---------------------------------------------------------------------------
# Study
# ---------------------------------------------------------------------------

def get_in_progress_topics(
    conn: sqlite3.Connection, subjects: list[Subject]
) -> list[StudyTopicInProgress]:
    """All study topics currently in_progress, joined to YAML metadata."""
    # Topic id → (subject, title, est_days) lookup.
    meta: dict[str, tuple[Subject, str, int]] = {}
    for s in subjects:
        def _walk(topics):
            for t in topics:
                meta[t.id] = (s, t.title, t.estimated_days)
                _walk(t.subtopics)
        _walk(s.topics)

    rows = conn.execute(
        """
        SELECT topic_id, subject_id, session_started_at,
               julianday('now') - julianday(COALESCE(session_started_at, 'now')) AS days
        FROM study_progress
        WHERE status = 'in_progress'
        ORDER BY session_started_at ASC
        """
    ).fetchall()

    out: list[StudyTopicInProgress] = []
    for r in rows:
        m = meta.get(r["topic_id"])
        if m is None:
            continue  # progress row references a topic no longer in the YAML
        subj, title, est = m
        out.append(StudyTopicInProgress(
            subject_id=subj.id,
            subject_title=subj.title,
            topic_id=r["topic_id"],
            topic_title=title,
            estimated_days=est,
            current_session_days=max(0.0, r["days"] or 0.0),
        ))
    return out


def get_subject_summaries(
    conn: sqlite3.Connection, subjects: list[Subject]
) -> list[SubjectSummary]:
    """Per-subject done/total/percent. Total is the count of leaf topics."""
    out: list[SubjectSummary] = []
    for s in subjects:
        all_ids = get_all_topic_ids(s)
        total = len(all_ids)
        if total == 0:
            out.append(SubjectSummary(s.id, s.title, 0, 0, 0))
            continue
        row = conn.execute(
            """
            SELECT COUNT(*) AS done
            FROM study_progress
            WHERE subject_id = ? AND status = 'done'
            """,
            (s.id,),
        ).fetchone()
        done = row["done"] or 0
        percent = round(done / total * 100)
        out.append(SubjectSummary(s.id, s.title, done, total, percent))
    return out
