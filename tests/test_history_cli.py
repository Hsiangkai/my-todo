"""`todo history` command."""

import sqlite3
import time

import pytest
from click.testing import CliRunner

from todo.cli import cli
from todo.db import init_db
from todo.tasks import create_project, create_task


@pytest.fixture
def db(tmp_path, monkeypatch):
    path = tmp_path / "todo.db"
    monkeypatch.setattr("todo.db.DB_PATH", path)
    monkeypatch.setenv("TZ", "UTC")
    time.tzset()
    c = sqlite3.connect(path)
    c.row_factory = sqlite3.Row
    init_db(c)
    yield c
    c.close()
    monkeypatch.undo()
    time.tzset()


def _done(c, title, at, **kw):
    t = create_task(c, title=title, **kw)
    c.execute("UPDATE tasks SET status='done', completed_at=? WHERE id=?", (at, t.id))
    c.commit()


def test_history_week_lists_items_grouped_by_day(db):
    p = create_project(db, "AI")
    _done(db, "Read paper", "2026-11-23 09:00:00", project_id=p.id)
    _done(db, "Watch talk", "2026-11-25 18:00:00")
    r = CliRunner().invoke(cli, ["history", "week", "--date", "2026-11-25"])
    assert r.exit_code == 0, r.output
    out = r.output
    assert "Week of Mon 23 Nov 2026" in out
    assert "2 done" in out
    assert out.index("Mon 23 Nov") < out.index("Read paper") < out.index("Wed 25 Nov") < out.index("Watch talk")
    assert "AI" in out


def test_history_ago_and_default_day(db):
    from datetime import date, timedelta
    y = (date.today() - timedelta(days=1)).isoformat()
    _done(db, "Yesterday thing", f"{y} 12:00:00")
    r = CliRunner().invoke(cli, ["history"])
    assert "Yesterday thing" not in r.output and "0 done" in r.output
    r = CliRunner().invoke(cli, ["history", "day", "--ago", "1"])
    assert "Yesterday thing" in r.output


def test_history_year_summarises_by_month(db):
    _done(db, "Jan task", "2026-01-10 09:00:00")
    _done(db, "Mar task", "2026-03-10 09:00:00")
    r = CliRunner().invoke(cli, ["history", "year", "--date", "2026-06-01"])
    assert "Jan" in r.output and "Mar" in r.output
    assert "Jan task" not in r.output  # summary only
    r = CliRunner().invoke(cli, ["history", "year", "--date", "2026-06-01", "--list"])
    assert "Jan task" in r.output


def test_history_project_filter_and_errors(db):
    create_project(db, "AI")
    r = CliRunner().invoke(cli, ["history", "--project", "nope"])
    assert r.exit_code != 0
    r = CliRunner().invoke(cli, ["history", "week", "--date", "bad"])
    assert r.exit_code != 0


def test_stats_shows_achievement_sections(db):
    from datetime import date
    _done(db, "Today's win", f"{date.today().isoformat()} 08:00:00")
    r = CliRunner().invoke(cli, ["stats"])
    assert r.exit_code == 0, r.output
    for heading in ("Achievements", "Streak", "Quality", "Backlog", "Time", "By Project"):
        assert heading in r.output, heading
    assert "today" in r.output.lower()
