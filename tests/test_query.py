"""Finding tasks: tasks.search_tasks(), `todo query`, web ?q=, API ?q=."""

import sqlite3

import pytest
from click.testing import CliRunner

from todo.cli import cli
from todo.db import init_db
from todo.tasks import create_project, create_task, mark_done, search_tasks


def _conn():
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    init_db(c)
    return c


def _titles(tasks):
    return [t.title for t in tasks]


def test_matches_title_notes_url_external_id_case_insensitive():
    c = _conn()
    create_task(c, title="Read Attention paper")
    create_task(c, title="Video", notes="covers ATTENTION heads")
    create_task(c, title="Link", url="https://example.com/attention-guide")
    create_task(c, title="Ext", external_id="s3-attention")
    create_task(c, title="Unrelated")
    assert sorted(_titles(search_tasks(c, "attention"))) == ["Ext", "Link", "Read Attention paper", "Video"]


def test_all_words_must_match_and_quoted_phrase():
    c = _conn()
    create_task(c, title="torch compile deep dive")
    create_task(c, title="compile the torch")
    create_task(c, title="torch only")
    assert sorted(_titles(search_tasks(c, "torch compile"))) == ["compile the torch", "torch compile deep dive"]
    assert _titles(search_tasks(c, '"torch compile"')) == ["torch compile deep dive"]


def test_like_wildcards_are_literal():
    c = _conn()
    create_task(c, title="100% done")
    create_task(c, title="1000 things")
    create_task(c, title="snake_case")
    create_task(c, title="snakeXcase")
    assert _titles(search_tasks(c, "100%")) == ["100% done"]
    assert _titles(search_tasks(c, "snake_case")) == ["snake_case"]


def test_filters_and_ordering():
    c = _conn()
    p = create_project(c, "AI")
    create_task(c, title="paper low", priority=3, project_id=p.id, task_type="paper")
    create_task(c, title="paper high", priority=1, project_id=p.id, task_type="paper")
    create_task(c, title="paper other project", priority=1)
    d = create_task(c, title="paper done", project_id=p.id, task_type="paper")
    mark_done(c, d.id)
    assert _titles(search_tasks(c, "paper", project_id=p.id)) == ["paper high", "paper low", "paper done"]
    assert _titles(search_tasks(c, "paper", status="done")) == ["paper done"]
    assert _titles(search_tasks(c, "paper", priority=1)) == ["paper high", "paper other project"]
    assert len(search_tasks(c, "paper", task_type="paper")) == 3
    assert len(search_tasks(c, "paper", limit=2)) == 2


def test_empty_query_with_filters_lists_matching_tasks():
    c = _conn()
    create_task(c, title="a", task_type="video")
    create_task(c, title="b")
    assert _titles(search_tasks(c, "", task_type="video")) == ["a"]


# --- CLI ----------------------------------------------------------------------

@pytest.fixture
def db(tmp_path, monkeypatch):
    path = tmp_path / "todo.db"
    monkeypatch.setattr("todo.db.DB_PATH", path)
    c = sqlite3.connect(path)
    c.row_factory = sqlite3.Row
    init_db(c)
    yield c
    c.close()


def test_cli_query(db):
    p = create_project(db, "AI")
    sec = create_task(db, title="Section 3", project_id=p.id)
    create_task(db, title="Attention paper", project_id=p.id, parent_id=sec.id)
    create_task(db, title="Groceries")
    r = CliRunner().invoke(cli, ["query", "attention"])
    assert r.exit_code == 0, r.output
    assert "Attention paper" in r.output and "Groceries" not in r.output
    assert "Section 3" in r.output  # parent shown for context
    assert "1 match" in r.output


def test_cli_query_no_match_and_bad_project(db):
    r = CliRunner().invoke(cli, ["query", "zzz"])
    assert r.exit_code == 0 and "No tasks match" in r.output
    r = CliRunner().invoke(cli, ["query", "x", "--project", "nope"])
    assert r.exit_code != 0


def test_matches_project_name():
    c = _conn()
    p = create_project(c, "Driving theory")
    create_task(c, title="Week 0", project_id=p.id)
    create_task(c, title="Elsewhere")
    assert _titles(search_tasks(c, '"driving theory"')) == ["Week 0"]
    assert _titles(search_tasks(c, "theory week")) == ["Week 0"]  # words may span fields


def test_cli_import_file_is_idempotent(db, tmp_path):
    from pathlib import Path
    sample = Path(__file__).parent.parent / "examples" / "sample-tasks.json"
    r = CliRunner().invoke(cli, ["import", str(sample)])
    assert r.exit_code == 0, r.output
    assert "9 created" in r.output
    r = CliRunner().invoke(cli, ["import", str(sample)])
    assert "0 created" in r.output and "9 unchanged" in r.output


def test_cli_import_lines_with_project_and_errors(db, tmp_path):
    f = tmp_path / "list.txt"
    f.write_text("Section\n  item one\n")
    r = CliRunner().invoke(cli, ["import", str(f), "--project", "Inbox"])
    assert r.exit_code == 0 and "2 created" in r.output
    bad = tmp_path / "bad.json"
    bad.write_text('[{"title": ""}]')
    r = CliRunner().invoke(cli, ["import", str(bad)])
    assert r.exit_code != 0 and "row 1" in r.output.lower()
