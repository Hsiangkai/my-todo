"""Bridge between study topics and the my-todo task list.

Replaces the subprocess shell-out from the original study_tracking
project — we are inside my-todo now and can call into todo.tasks
directly using the same SQLite connection.
"""

import sqlite3
from datetime import date, timedelta

from ..tasks import create_task, get_project_by_name

DEFAULT_PROJECT = "study"


def push_topic(
    conn: sqlite3.Connection,
    title: str,
    estimated_days: int,
    project: str = DEFAULT_PROJECT,
) -> str:
    """Create a 'Study: <title>' task in the given project (default 'study').

    Due date is today + estimated_days. Raises RuntimeError if the project
    doesn't exist — telling the user how to fix it is the caller's job.
    """
    proj = get_project_by_name(conn, project)
    if proj is None:
        raise RuntimeError(
            f"Project {project!r} not found. Run: todo project add {project}"
        )
    due = (date.today() + timedelta(days=estimated_days)).isoformat()
    task = create_task(
        conn,
        title=f"Study: {title}",
        project_id=proj.id,
        due_date=due,
    )
    return f"Task #{task.id} added: {task.title}  (due {due})"
