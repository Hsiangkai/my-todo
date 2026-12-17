"""plan.py: daily 'what to do today' suggestions from Claude."""

import json
import sqlite3
from datetime import date

import pytest

from todo import plan as planmod
from todo.db import init_db
from todo.tasks import create_project, create_task, mark_done, toggle_focus

TODAY = date(2026, 12, 17)


@pytest.fixture
def conn():
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys = ON")
    init_db(c)
    yield c
    c.close()


def _reply(items, summary="Focus on the overdue rent first."):
    """What `claude -p --output-format json` prints."""
    inner = json.dumps({"summary": summary, "items": items})
    return json.dumps({"type": "result", "is_error": False, "result": inner})


# --- context ------------------------------------------------------------------

def test_context_lists_pending_tasks_with_signals(conn):
    p = create_project(conn, "Home")
    late = create_task(conn, "Pay rent", project_id=p.id, priority=1, due_date="2026-12-10")
    parent = create_task(conn, "Garden", project_id=p.id)
    create_task(conn, "Buy seeds", parent_id=parent.id, project_id=p.id, est_minutes=30)
    done = create_task(conn, "Old")
    mark_done(conn, done.id)
    toggle_focus(conn, late.id)

    ctx = planmod.build_context(conn, TODAY)
    by_id = {t["id"]: t for t in ctx["tasks"]}
    assert done.id not in by_id
    rent = by_id[late.id]
    assert rent["overdue"] and rent["focused"] and rent["priority"] == "high"
    assert rent["project"] == "Home" and rent["due"] == "2026-12-10"
    assert by_id[parent.id]["open_subtasks"] == 1
    seeds = [t for t in ctx["tasks"] if t["title"] == "Buy seeds"][0]
    assert seeds["parent"] == "Garden" and seeds["minutes"] == 30
    assert ctx["today"] == "2026-12-17 (Thursday)"


def test_context_truncates_long_notes(conn):
    create_task(conn, "Long", notes="x" * 1000)
    ctx = planmod.build_context(conn, TODAY)
    assert len(ctx["tasks"][0]["notes"]) <= planmod.NOTES_CHARS + 1


def test_context_recent_throughput(conn):
    t = create_task(conn, "Done recently")
    conn.execute("UPDATE tasks SET status='done', completed_at='2026-12-15 10:00:00' WHERE id=?", (t.id,))
    conn.commit()
    ctx = planmod.build_context(conn, TODAY)
    assert ctx["completed_last_14_days"] == 1
    assert ctx["recently_completed"][0]["title"] == "Done recently"


# --- parsing ------------------------------------------------------------------

def test_parse_keeps_known_ids_dedupes_and_caps(conn):
    ids = [create_task(conn, f"T{i}").id for i in range(15)]
    items = [{"task_id": i, "reason": f"r{i}"} for i in ids] + [
        {"task_id": ids[0], "reason": "dup"}, {"task_id": 9999, "reason": "ghost"}]
    plan = planmod.parse_reply(_reply(items), conn)
    got = [i["task_id"] for i in plan["items"]]
    assert got == ids[:planmod.MAX_ITEMS]
    assert plan["items"][0]["title"] == "T0" and plan["items"][0]["reason"] == f"r{ids[0]}"
    assert plan["summary"].startswith("Focus")


def test_parse_accepts_fenced_json(conn):
    t = create_task(conn, "A")
    inner = "Here you go:\n```json\n" + json.dumps(
        {"summary": "s", "items": [{"task_id": t.id, "reason": "r"}]}) + "\n```"
    plan = planmod.parse_reply(json.dumps({"is_error": False, "result": inner}), conn)
    assert [i["task_id"] for i in plan["items"]] == [t.id]


@pytest.mark.parametrize("raw", [
    "not json",
    json.dumps({"is_error": True, "result": "Not logged in"}),
    json.dumps({"is_error": False, "result": "no json here"}),
])
def test_parse_rejects_bad_replies(conn, raw):
    with pytest.raises(planmod.PlanError):
        planmod.parse_reply(raw, conn)


# --- generate / store ---------------------------------------------------------

def test_generate_stores_plan_and_skips_existing(conn):
    t = create_task(conn, "A")
    calls = []

    def runner(prompt):
        calls.append(prompt)
        return _reply([{"task_id": t.id, "reason": "due soon"}])

    p = planmod.generate_plan(conn, TODAY, runner=runner)
    assert p["items"][0]["task_id"] == t.id
    assert "Pay rent" not in calls[0] and '"title": "A"' in calls[0]
    assert planmod.get_plan(conn, TODAY)["items"][0]["reason"] == "due soon"

    again = planmod.generate_plan(conn, TODAY, runner=runner)
    assert len(calls) == 1 and again["items"][0]["task_id"] == t.id

    planmod.generate_plan(conn, TODAY, runner=lambda _: _reply([]), force=True)
    assert planmod.get_plan(conn, TODAY)["items"] == []


def test_generate_failure_stores_nothing(conn):
    create_task(conn, "A")

    def boom(_):
        raise planmod.PlanError("claude not found")

    with pytest.raises(planmod.PlanError):
        planmod.generate_plan(conn, TODAY, runner=boom)
    assert planmod.get_plan(conn, TODAY) is None


def test_run_claude_has_no_tools_and_runs_outside_repo(monkeypatch):
    seen = {}

    class Done:
        returncode, stdout, stderr = 0, "{}", ""

    def fake_run(cmd, **kw):
        seen["cmd"], seen["kw"] = cmd, kw
        return Done()

    monkeypatch.setattr(planmod.subprocess, "run", fake_run)
    monkeypatch.setenv("TODO_PLAN_CLAUDE", "/opt/bin/claude")
    monkeypatch.delenv("TODO_PLAN_MODEL", raising=False)
    assert planmod.run_claude("hello") == "{}"
    cmd = seen["cmd"]
    assert cmd[0] == "/opt/bin/claude" and "-p" in cmd
    assert cmd[cmd.index("--tools") + 1] == ""
    assert "--strict-mcp-config" in cmd and "--no-session-persistence" in cmd
    assert "--model" not in cmd
    assert seen["kw"]["input"] == "hello"
    assert "my-todo" not in str(seen["kw"]["cwd"])


def test_run_claude_errors(monkeypatch):
    class Failed:
        returncode, stdout, stderr = 1, "", "auth required"

    monkeypatch.setattr(planmod.subprocess, "run", lambda *a, **k: Failed())
    with pytest.raises(planmod.PlanError, match="auth required"):
        planmod.run_claude("x")

    def missing(*a, **k):
        raise FileNotFoundError("claude")

    monkeypatch.setattr(planmod.subprocess, "run", missing)
    with pytest.raises(planmod.PlanError, match="not found"):
        planmod.run_claude("x")


# --- resolving items for display ----------------------------------------------

def test_resolve_marks_done_and_follows_recurrence(conn):
    a = create_task(conn, "One-shot")
    r = create_task(conn, "Stretch", recur_pattern="daily",
                    period_start=TODAY.isoformat(), period_end=TODAY.isoformat())
    gone = create_task(conn, "Deleted later")
    reply = _reply([{"task_id": a.id, "reason": "x"}, {"task_id": r.id, "reason": "y"},
                    {"task_id": gone.id, "reason": "z"}])
    planmod.generate_plan(conn, TODAY, runner=lambda _: reply)

    mark_done(conn, a.id)
    mark_done(conn, r.id)  # deletes the instance, creates tomorrow's
    conn.execute("DELETE FROM tasks WHERE id = ?", (gone.id,))
    conn.commit()

    rows = planmod.resolve_items(conn, planmod.get_plan(conn, TODAY))
    assert [(x["title"], x["done"]) for x in rows] == [
        ("One-shot", True), ("Stretch", True), ("Deleted later", False)]
    assert rows[0]["task"] is not None and rows[2]["task"] is None


def test_run_claude_error_shows_result_from_json(monkeypatch):
    class Failed:
        returncode, stderr = 1, ""
        stdout = json.dumps({"is_error": True, "usage": {"x": 1} , "result": "Not logged in"})

    monkeypatch.setattr(planmod.subprocess, "run", lambda *a, **k: Failed())
    with pytest.raises(planmod.PlanError) as e:
        planmod.run_claude("x")
    assert str(e.value) == "claude exited 1: Not logged in"
