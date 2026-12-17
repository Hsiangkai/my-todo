"""`todo plan generate`."""

import json
import sqlite3
from datetime import date

import pytest
from click.testing import CliRunner

from todo import plan as planmod
from todo.cli import cli
from todo.db import init_db
from todo.tasks import create_task


@pytest.fixture
def db(tmp_path, monkeypatch):
    path = tmp_path / "todo.db"
    monkeypatch.setattr("todo.db.DB_PATH", path)
    c = sqlite3.connect(path)
    c.row_factory = sqlite3.Row
    init_db(c)
    yield c
    c.close()


def _fake(monkeypatch, items, calls=None):
    def run(prompt):
        if calls is not None:
            calls.append(prompt)
        inner = json.dumps({"summary": "Rent first.", "items": items})
        return json.dumps({"is_error": False, "result": inner})
    monkeypatch.setattr(planmod, "run_claude", run)


def test_generate_prints_plan(db, monkeypatch):
    t = create_task(db, "Pay rent")
    _fake(monkeypatch, [{"task_id": t.id, "reason": "overdue"}])
    r = CliRunner().invoke(cli, ["plan", "generate", "--date", "2026-12-17"])
    assert r.exit_code == 0, r.output
    assert "2026-12-17" in r.output and "Rent first." in r.output
    assert f"[{t.id}] Pay rent" in r.output and "overdue" in r.output
    assert planmod.get_plan(db, date(2026, 12, 17)) is not None


def test_generate_keeps_existing_unless_forced(db, monkeypatch):
    t = create_task(db, "A")
    calls = []
    _fake(monkeypatch, [{"task_id": t.id, "reason": "r"}], calls)
    CliRunner().invoke(cli, ["plan", "generate"])
    r = CliRunner().invoke(cli, ["plan", "generate"])
    assert len(calls) == 1 and "already exists" in r.output
    CliRunner().invoke(cli, ["plan", "generate", "--force"])
    assert len(calls) == 2


def test_generate_failure_exits_nonzero(db, monkeypatch):
    def boom(_):
        raise planmod.PlanError("claude CLI not found")
    monkeypatch.setattr(planmod, "run_claude", boom)
    r = CliRunner().invoke(cli, ["plan", "generate"])
    assert r.exit_code == 1 and "claude CLI not found" in r.output
