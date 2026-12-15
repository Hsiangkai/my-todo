import sqlite3
from datetime import date, timedelta

import pytest

from todo.db import init_db
from todo.study.todo_link import push_topic
from todo.tasks import create_project, list_tasks


@pytest.fixture
def conn() -> sqlite3.Connection:
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    init_db(c)
    yield c
    c.close()


def test_push_topic_creates_task_in_study_project(conn):
    create_project(conn, "study")
    push_topic(conn, "Pointers", estimated_days=3)
    tasks = list_tasks(conn)
    assert len(tasks) == 1
    assert tasks[0].title == "Study: Pointers"


def test_push_topic_sets_due_date(conn):
    create_project(conn, "study")
    push_topic(conn, "Lambdas", estimated_days=5)
    expected = (date.today() + timedelta(days=5)).isoformat()
    assert list_tasks(conn)[0].due_date == expected


def test_push_topic_returns_summary(conn):
    create_project(conn, "study")
    msg = push_topic(conn, "Templates", estimated_days=7)
    assert "Templates" in msg
    assert "Task #" in msg


def test_push_topic_missing_project_raises(conn):
    # No "study" project created.
    with pytest.raises(RuntimeError, match="todo project add study"):
        push_topic(conn, "Anything", estimated_days=1)


def test_push_topic_custom_project(conn):
    create_project(conn, "learn")
    push_topic(conn, "Algorithms", estimated_days=2, project="learn")
    tasks = list_tasks(conn)
    assert tasks[0].project_id is not None
