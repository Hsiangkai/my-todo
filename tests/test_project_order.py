"""User-defined project order (drag to reorder in the web UI)."""

import sqlite3

from todo.db import init_db
from todo.tasks import create_project, list_projects_ordered, reorder_projects


def _conn() -> sqlite3.Connection:
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    init_db(c)
    return c


def _names(c):
    return [p.name for p in list_projects_ordered(c)]


def test_default_order_is_by_name():
    c = _conn()
    for n in ("b", "a", "c"):
        create_project(c, n)
    assert _names(c) == ["a", "b", "c"]


def test_reorder_all():
    c = _conn()
    a, b, cc = (create_project(c, n) for n in ("a", "b", "c"))
    reorder_projects(c, [cc.id, a.id, b.id])
    assert _names(c) == ["c", "a", "b"]


def test_reorder_subset_keeps_others_in_place():
    c = _conn()
    ps = [create_project(c, n) for n in ("a", "b", "c", "d")]
    reorder_projects(c, [p.id for p in ps])           # a b c d
    reorder_projects(c, [ps[3].id, ps[1].id])          # only b and d visible: swap them
    assert _names(c) == ["a", "d", "c", "b"]


def test_new_project_goes_last_after_reorder():
    c = _conn()
    a, b = create_project(c, "a"), create_project(c, "b")
    reorder_projects(c, [b.id, a.id])
    create_project(c, "0-new")
    assert _names(c) == ["b", "a", "0-new"]


def test_unknown_ids_ignored():
    c = _conn()
    a, b = create_project(c, "a"), create_project(c, "b")
    reorder_projects(c, [b.id, 999, a.id])
    assert _names(c) == ["b", "a"]
