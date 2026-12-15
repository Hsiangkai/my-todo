"""Unit tests for the cross-app chainer."""

from unittest.mock import patch

from todo import launcher


def test_run_chain_quits_on_none():
    calls: list[str] = []

    def fake_dashboard() -> None:
        calls.append("dashboard")
        return None

    with patch.dict(launcher._RUNNERS, {
        "dashboard": fake_dashboard, "tasks": lambda: None, "study": lambda: None
    }, clear=True):
        launcher.run_chain("dashboard")

    assert calls == ["dashboard"]


def test_run_chain_follows_sentinel():
    calls: list[str] = []

    def fake_dashboard():
        calls.append("dashboard")
        return "tasks"

    def fake_tasks():
        calls.append("tasks")
        return "study"

    def fake_study():
        calls.append("study")
        return None

    with patch.dict(launcher._RUNNERS, {
        "dashboard": fake_dashboard,
        "tasks": fake_tasks,
        "study": fake_study,
    }, clear=True):
        launcher.run_chain("dashboard")

    assert calls == ["dashboard", "tasks", "study"]


def test_run_chain_unknown_start_returns_immediately():
    with patch.dict(launcher._RUNNERS, {}, clear=True):
        launcher.run_chain("dashboard")  # must not raise
