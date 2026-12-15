"""Smoke tests for `todo study` command group."""

from unittest.mock import patch

import pytest
from click.testing import CliRunner

from todo.cli import cli
from todo.db import get_connection, init_db


@pytest.fixture
def isolated_db(tmp_path, monkeypatch):
    db = tmp_path / "todo.db"
    monkeypatch.setattr("todo.db.DB_PATH", db)
    yield db


def _make_db(path):
    import sqlite3
    conn = sqlite3.connect(str(path))
    conn.row_factory = __import__("sqlite3").Row
    init_db(conn)
    return conn


def test_study_subjects_lists_bundled(isolated_db):
    runner = CliRunner()
    result = runner.invoke(cli, ["study", "subjects"])
    assert result.exit_code == 0, result.output
    # Bundled plans
    assert "C++ Programming" in result.output
    assert "MLIR" in result.output


def test_study_reset_unknown_topic_exits_nonzero(isolated_db):
    runner = CliRunner()
    result = runner.invoke(cli, ["study", "reset", "does.not.exist"])
    assert result.exit_code != 0
    assert "No progress" in result.output


def test_study_reset_clears_progress(isolated_db):
    from todo.study.progress import get_or_create_progress, update_status

    conn = _make_db(isolated_db)
    get_or_create_progress(conn, "test.x", "test")
    update_status(conn, "test.x", "in_progress")
    update_status(conn, "test.x", "done")
    conn.close()

    runner = CliRunner()
    result = runner.invoke(cli, ["study", "reset", "test.x"])
    assert result.exit_code == 0, result.output
    assert "Reset" in result.output

    conn = _make_db(isolated_db)
    row = conn.execute(
        "SELECT status FROM study_progress WHERE topic_id = ?", ("test.x",)
    ).fetchone()
    assert row["status"] == "pending"
    conn.close()
