"""Chain my-todo's three Textual apps so the user can switch between
them with F1/F2/F3 without dropping back to the shell.

Each App's exit() return value drives the next iteration:
  "dashboard" → DashboardApp
  "tasks"     → TodoApp
  "study"     → StudyApp
   None       → quit
"""

from __future__ import annotations

from .db import get_connection, init_db


def _run_dashboard() -> object:
    from .dashboard_tui import DashboardApp
    from .study.loader import default_plans_dir, load_all_subjects
    conn = get_connection()
    init_db(conn)
    subjects = load_all_subjects(default_plans_dir())
    return DashboardApp(conn=conn, subjects=subjects).run()


def _run_tasks() -> object:
    from .tui import TodoApp
    return TodoApp().run()


def _run_study() -> object:
    from .study.loader import default_plans_dir, load_all_subjects
    from .study.tui import StudyApp
    conn = get_connection()
    init_db(conn)
    subjects = load_all_subjects(default_plans_dir())
    return StudyApp(subjects=subjects, conn=conn).run()


_RUNNERS = {
    "dashboard": _run_dashboard,
    "tasks": _run_tasks,
    "study": _run_study,
}


def run_chain(start: str = "dashboard") -> None:
    """Run apps in a loop, following each one's exit() sentinel."""
    current = start
    while current in _RUNNERS:
        result = _RUNNERS[current]()
        if not isinstance(result, str):
            return
        current = result
