"""Monthly reports: build a frozen snapshot, archive it, list and show it."""

import json
import sqlite3
import time
from datetime import date

import pytest
from click.testing import CliRunner

from todo.cli import cli
from todo.db import init_db
from todo.reports import (
    ReportExists, build_month_report, generate_month_report, get_report, list_reports,
    months_with_activity, previous_month, render_markdown,
)
from todo.tasks import create_project, create_task


@pytest.fixture(autouse=True)
def utc(monkeypatch):
    monkeypatch.setenv("TZ", "UTC")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


def _conn():
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    init_db(c)
    return c


def _done(c, title, at, created="2026-10-01 09:00:00", **kw):
    t = create_task(c, title=title, **kw)
    c.execute("UPDATE tasks SET status='done', completed_at=?, created_at=? WHERE id=?", (at, created, t.id))
    c.commit()
    return t


def _session(c, task_id, start, secs):
    c.execute("INSERT INTO time_entries (task_id, started_at, stopped_at, duration_s) "
              "VALUES (?, ?, datetime(?, '+' || ? || ' seconds'), ?)", (task_id, start, start, secs, secs))
    c.commit()


def _sample(c):
    ai = create_project(c, "AI")
    sec = create_task(c, title="Section 3", project_id=ai.id)
    c.execute("UPDATE tasks SET created_at = '2026-10-01 09:00:00' WHERE id = ?", (sec.id,))
    t = _done(c, "Read paper", "2026-11-03 09:00:00", project_id=ai.id, parent_id=sec.id,
              task_type="paper", priority=1, due_date="2026-11-05")
    _session(c, t.id, "2026-11-03 08:00:00", 3600)
    _done(c, "Late thing", "2026-11-04 10:00:00", due_date="2026-11-01", created="2026-11-02 09:00:00")
    _done(c, "Another", "2026-11-04 11:00:00", task_type="read")
    _done(c, "October win", "2026-10-20 09:00:00")
    c.execute("""INSERT INTO recur_completions (anchor_id, project_id, title, recur_pattern, period_start,
                 period_end, completed_at, time_s) VALUES (9, ?, 'Daily vocab', 'daily', '2026-11-05',
                 '2026-11-05', '2026-11-05 07:00:00', 1200)""", (ai.id,))
    c.commit()


# --- building -----------------------------------------------------------------

def test_previous_month():
    assert previous_month(date(2026, 1, 15)) == (2025, 12)
    assert previous_month(date(2026, 11, 1)) == (2026, 10)


def test_build_month_report_contents():
    c = _conn()
    _sample(c)
    r = build_month_report(c, 2026, 11)
    s = r["summary"]
    assert r["period"] == "2026-11" and r["label"] == "November 2026"
    assert (s["done"], s["prev_done"], s["tracked_s"]) == (4, 1, 3600 + 1200)
    assert s["active_days"] == 3 and s["days_in_month"] == 30
    assert s["best_day"] == ["2026-11-04", 2]
    assert s["longest_streak"] == 3            # Nov 3, 4, 5
    assert r["by_project"][0] == {"name": "AI", "done": 2, "time_s": 4800}
    assert {"name": "(no project)", "done": 2, "time_s": 0} in r["by_project"]
    assert r["by_type"] == [["paper", 1], ["read", 1]]
    assert r["by_day"][2] == 1 and r["by_day"][3] == 2 and len(r["by_day"]) == 30
    q = r["quality"]
    assert (q["on_time"], q["with_due"], q["completed"]) == (1, 2, 3)
    assert q["created"] == 1                  # "Late thing" was created in November
    assert r["top_time"][0] == ["Read paper", 3600]
    assert [i["title"] for i in r["high_priority"]] == ["Read paper"]
    titles = [i["title"] for i in r["items"]]
    assert titles == ["Read paper", "Late thing", "Another", "Daily vocab"]
    assert r["items"][0]["parent"] == "Section 3"
    json.dumps(r)  # must be JSON-serialisable


def test_markdown_rendering():
    c = _conn()
    _sample(c)
    md = render_markdown(build_month_report(c, 2026, 11))
    assert md.startswith("# November 2026")
    assert "**4** completed" in md and "+3 vs October" in md
    assert "| AI | 2 |" in md
    assert "- Read paper" in md and "Section 3" in md


# --- archive ------------------------------------------------------------------

def test_generate_stores_and_freezes_snapshot():
    c = _conn()
    _sample(c)
    rep = generate_month_report(c, 2026, 11)
    assert rep["summary"]["done"] == 4
    _done(c, "Added later", "2026-11-20 09:00:00")
    assert get_report(c, "2026-11")["data"]["summary"]["done"] == 4   # frozen
    with pytest.raises(ReportExists):
        generate_month_report(c, 2026, 11)
    generate_month_report(c, 2026, 11, force=True)
    assert get_report(c, "2026-11")["data"]["summary"]["done"] == 5


def test_list_reports_newest_first_and_markdown_stored():
    c = _conn()
    _sample(c)
    generate_month_report(c, 2026, 10)
    generate_month_report(c, 2026, 11)
    reps = list_reports(c)
    assert [r["period"] for r in reps] == ["2026-11", "2026-10"]
    assert reps[0]["done"] == 4 and reps[0]["label"] == "November 2026"
    assert get_report(c, "2026-10")["markdown"].startswith("# October 2026")
    assert get_report(c, "1999-01") is None


def test_months_with_activity():
    c = _conn()
    _sample(c)
    assert months_with_activity(c, before=date(2026, 12, 1)) == [(2026, 10), (2026, 11)]
    assert months_with_activity(c, before=date(2026, 11, 1)) == [(2026, 10)]


# --- CLI ----------------------------------------------------------------------

@pytest.fixture
def db(tmp_path, monkeypatch):
    path = tmp_path / "todo.db"
    monkeypatch.setattr("todo.db.DB_PATH", path)
    c = sqlite3.connect(path)
    c.row_factory = sqlite3.Row
    init_db(c)
    _sample(c)
    yield c
    c.close()


def test_cli_generate_list_show(db):
    r = CliRunner().invoke(cli, ["report", "generate", "--month", "2026-11"])
    assert r.exit_code == 0, r.output
    assert "November 2026" in r.output
    r = CliRunner().invoke(cli, ["report", "generate", "--month", "2026-11"])
    assert r.exit_code == 0 and "already" in r.output.lower()
    r = CliRunner().invoke(cli, ["report", "list"])
    assert "2026-11" in r.output and "4 done" in r.output
    r = CliRunner().invoke(cli, ["report", "show", "2026-11"])
    assert "# November 2026" in r.output
    r = CliRunner().invoke(cli, ["report", "show", "2020-01"])
    assert r.exit_code != 0


def test_cli_generate_all_skips_existing_and_current_month(db):
    r = CliRunner().invoke(cli, ["report", "generate", "--all"])
    assert r.exit_code == 0, r.output
    periods = [x["period"] for x in list_reports(db)]
    assert "2026-10" in periods
    today = date.today()
    assert f"{today.year}-{today.month:02d}" not in periods  # month not finished yet


def test_cli_bad_month(db):
    r = CliRunner().invoke(cli, ["report", "generate", "--month", "2026-13"])
    assert r.exit_code != 0
