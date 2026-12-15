"""Bulk import: parse JSON / CSV / plain lines, upsert by external_id."""

import json
import sqlite3

import pytest

from todo.db import init_db
from todo.importer import ImportFailed, apply_import, parse_import, run_import
from todo.tasks import create_task, get_task, get_task_by_external_id, list_projects


def _conn() -> sqlite3.Connection:
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys = ON")
    init_db(c)
    return c


def _titles(c):
    return [r[0] for r in c.execute("SELECT title FROM tasks ORDER BY id")]


# --- parsing ------------------------------------------------------------------

def test_parse_json_list():
    rows = parse_import(json.dumps([{"title": "A", "priority": "high"}]))
    assert rows[0]["title"] == "A"


def test_parse_json_object_with_tasks_key():
    rows = parse_import(json.dumps({"tasks": [{"title": "A"}, {"title": "B"}]}))
    assert [r["title"] for r in rows] == ["A", "B"]


def test_parse_csv_with_header():
    text = "title,project,priority,due,minutes,type,url,external_id,parent\n" \
           'Read it,AI,1,2030-01-01,15,read,https://x.example,s1-read,s1\n'
    rows = parse_import(text)
    assert rows[0]["title"] == "Read it"
    assert rows[0]["external_id"] == "s1-read"


def test_parse_plain_lines_with_indentation_as_subtasks():
    text = "Section 1\n  - first item\n  - second item\n\n# a comment\nSection 2\n"
    rows = parse_import(text)
    assert [r["title"] for r in rows] == ["Section 1", "first item", "second item", "Section 2"]
    assert rows[1]["_parent_index"] == 0 and rows[2]["_parent_index"] == 0
    assert "_parent_index" not in rows[3]


def test_parse_bad_json_raises():
    with pytest.raises(ImportFailed):
        parse_import("[{oops")


# --- applying -----------------------------------------------------------------

def test_creates_tasks_with_all_fields_and_projects():
    c = _conn()
    res = run_import(c, json.dumps([{
        "title": "Paper", "project": "AI", "priority": "high", "due": "2030-02-03",
        "notes": "**n**", "url": "https://arxiv.org/x", "type": "Paper", "minutes": 40,
        "external_id": "3.2-paper",
    }]))
    assert res.created == 1 and res.updated == 0
    t = get_task_by_external_id(c, "3.2-paper")
    assert (t.title, t.priority, t.due_date, t.notes, t.url, t.task_type, t.est_minutes) == (
        "Paper", 1, "2030-02-03", "**n**", "https://arxiv.org/x", "paper", 40)
    assert [p.name for p in list_projects(c)] == ["AI"]
    assert t.project_id == list_projects(c)[0].id


def test_parent_by_external_id_in_same_batch_any_order():
    c = _conn()
    run_import(c, json.dumps([
        {"title": "Item", "external_id": "s1-a", "parent": "s1"},
        {"title": "Section", "external_id": "s1", "project": "AI"},
    ]))
    item = get_task_by_external_id(c, "s1-a")
    section = get_task_by_external_id(c, "s1")
    assert item.parent_id == section.id
    assert item.project_id == section.project_id  # inherited


def test_parent_by_existing_external_id_or_task_id():
    c = _conn()
    create_task(c, title="Existing", external_id="old")
    create_task(c, title="Other")
    run_import(c, json.dumps([
        {"title": "A", "parent": "old"},
        {"title": "B", "parent": "#2"},
    ]))
    assert get_task(c, 3).parent_id == 1
    assert get_task(c, 4).parent_id == 2


def test_plain_lines_create_hierarchy():
    c = _conn()
    run_import(c, "Section\n  item one\n  item two\n", default_project="Reading")
    assert get_task(c, 2).parent_id == 1 and get_task(c, 3).parent_id == 1
    assert get_task(c, 1).project_id == list_projects(c)[0].id


def test_reimport_updates_instead_of_duplicating():
    c = _conn()
    payload = [{"title": "Read", "external_id": "k1", "minutes": 10}]
    run_import(c, json.dumps(payload))
    payload[0].update(title="Read v2", minutes=12)
    res = run_import(c, json.dumps(payload))
    assert (res.created, res.updated) == (0, 1)
    assert _titles(c) == ["Read v2"]
    assert get_task_by_external_id(c, "k1").est_minutes == 12


def test_reimport_identical_is_unchanged_and_keeps_updated_at():
    c = _conn()
    payload = json.dumps([{"title": "Read", "external_id": "k1", "url": "https://a.example"}])
    run_import(c, payload)
    c.execute("UPDATE tasks SET updated_at = '2000-01-01 00:00:00'")
    c.commit()
    res = run_import(c, payload)
    assert (res.created, res.updated, res.unchanged) == (0, 0, 1)
    assert get_task(c, 1).updated_at == "2000-01-01 00:00:00"


def test_update_leaves_unspecified_fields_alone():
    c = _conn()
    run_import(c, json.dumps([{"title": "T", "external_id": "k", "notes": "keep", "minutes": 5}]))
    run_import(c, json.dumps([{"title": "T", "external_id": "k", "minutes": 7}]))
    t = get_task_by_external_id(c, "k")
    assert t.notes == "keep" and t.est_minutes == 7


def test_status_syncs_both_ways():
    c = _conn()
    run_import(c, json.dumps([{"title": "T", "external_id": "k", "status": "done"}]))
    assert get_task_by_external_id(c, "k").status == "done"
    run_import(c, json.dumps([{"title": "T", "external_id": "k", "done": False}]))
    assert get_task_by_external_id(c, "k").status == "pending"


def test_validation_errors_abort_whole_import():
    c = _conn()
    with pytest.raises(ImportFailed) as exc:
        run_import(c, json.dumps([
            {"title": "Good"},
            {"title": ""},
            {"title": "Bad prio", "priority": 9},
            {"title": "Bad url", "url": "ftp://x"},
            {"title": "Bad due", "due": "soon"},
            {"title": "Bad parent", "parent": "missing"},
            {"title": "Dup", "external_id": "d"},
            {"title": "Dup again", "external_id": "d"},
        ]))
    rows_with_errors = {e["row"] for e in exc.value.errors}
    assert rows_with_errors == {2, 3, 4, 5, 6, 8}
    assert _titles(c) == []  # nothing written


def test_self_parent_rejected():
    c = _conn()
    with pytest.raises(ImportFailed):
        run_import(c, json.dumps([{"title": "Loop", "external_id": "x", "parent": "x"}]))


def test_result_lists_ids_per_row():
    c = _conn()
    res = run_import(c, json.dumps([{"title": "A", "external_id": "a"}, {"title": "B"}]))
    assert [(i["row"], i["action"], i["external_id"]) for i in res.items] == [
        (1, "created", "a"), (2, "created", None)]
    assert res.items[0]["id"] == get_task_by_external_id(c, "a").id


def test_apply_import_accepts_parsed_rows():
    c = _conn()
    res = apply_import(c, [{"title": "X"}])
    assert res.created == 1


def test_non_object_rows_rejected():
    c = _conn()
    with pytest.raises(ImportFailed) as exc:
        apply_import(c, [{"title": "ok"}, "just a string"])
    assert exc.value.errors == [{"row": 2, "error": "row must be an object"}]
