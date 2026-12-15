"""JSON API under /todo/api for agents (bearer-token auth)."""

import sqlite3

import pytest

from todo.db import init_db
from todo.tasks import create_project, create_task, get_task, get_task_by_external_id

TOKEN = "s3cret-token"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


def _open(path) -> sqlite3.Connection:
    c = sqlite3.connect(str(path))
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys = ON")
    return c


@pytest.fixture
def db_path(tmp_path):
    path = tmp_path / "todo.db"
    c = _open(path)
    init_db(c)
    c.close()
    return path


@pytest.fixture
def conn(db_path):
    c = _open(db_path)
    yield c
    c.close()


@pytest.fixture
def client(db_path):
    from todo.web import create_app
    app = create_app(db_path=db_path, allowed_email="me@example.com", api_token=TOKEN)
    return app.test_client()


# --- auth ---------------------------------------------------------------------

def test_api_requires_token(client):
    assert client.get("/todo/api/tasks").status_code == 401
    assert client.get("/todo/api/tasks", headers={"Authorization": "Bearer nope"}).status_code == 401


def test_api_accepts_token_without_email_header(client):
    r = client.get("/todo/api/tasks", headers=AUTH)
    assert r.status_code == 200
    assert r.get_json() == {"tasks": []}


def test_email_header_alone_does_not_unlock_api(client):
    r = client.get("/todo/api/tasks", headers={"Cf-Access-Authenticated-User-Email": "me@example.com"})
    assert r.status_code == 401


def test_token_does_not_unlock_html_pages(client):
    assert client.get("/todo/", headers=AUTH).status_code == 403


def test_api_disabled_without_configured_token(db_path):
    from todo.web import create_app
    c = create_app(db_path=db_path).test_client()
    assert c.get("/todo/api/tasks", headers=AUTH).status_code == 404


# --- read ---------------------------------------------------------------------

def test_list_and_get_task_json(client, conn):
    p = create_project(conn, "AI")
    create_task(conn, title="Sec", project_id=p.id, external_id="s1")
    create_task(conn, title="Item", parent_id=1, url="https://a.example", task_type="read",
                est_minutes=15, external_id="s1-a")
    tasks = client.get("/todo/api/tasks", headers=AUTH).get_json()["tasks"]
    assert [t["title"] for t in tasks] == ["Sec", "Item"]  # all depths
    item = client.get("/todo/api/tasks/2", headers=AUTH).get_json()
    assert item["external_id"] == "s1-a" and item["parent_id"] == 1
    assert item["parent_external_id"] == "s1"
    assert (item["url"], item["type"], item["minutes"], item["status"]) == (
        "https://a.example", "read", 15, "pending")
    sec = client.get("/todo/api/tasks/1", headers=AUTH).get_json()
    assert sec["project"] == "AI"
    assert sec["subtasks"] == {"done": 0, "total": 1}


def test_list_filters(client, conn):
    create_task(conn, title="A", external_id="a")
    create_task(conn, title="B")
    conn.execute("UPDATE tasks SET status='done', updated_at='2030-01-01 10:00:00' WHERE id=2")
    conn.execute("UPDATE tasks SET updated_at='2020-01-01 10:00:00' WHERE id=1")
    conn.commit()
    get = lambda q: [t["title"] for t in client.get(f"/todo/api/tasks?{q}", headers=AUTH).get_json()["tasks"]]
    assert get("status=done") == ["B"]
    assert get("external_id=a") == ["A"]
    assert get("updated_since=2025-01-01T00:00:00") == ["B"]


def test_get_by_external_id(client, conn):
    create_task(conn, title="A", external_id="3.2/attention")
    r = client.get("/todo/api/tasks/ext/3.2/attention", headers=AUTH)
    assert r.status_code == 200 and r.get_json()["title"] == "A"
    assert client.get("/todo/api/tasks/ext/none", headers=AUTH).status_code == 404


def test_missing_task_is_json_404(client):
    r = client.get("/todo/api/tasks/99", headers=AUTH)
    assert r.status_code == 404
    assert "error" in r.get_json()


def test_list_projects(client, conn):
    create_project(conn, "AI")
    assert client.get("/todo/api/projects", headers=AUTH).get_json() == {
        "projects": [{"id": 1, "name": "AI", "desc": None}]}


# --- write --------------------------------------------------------------------

def test_create_task(client, conn):
    r = client.post("/todo/api/tasks", headers=AUTH, json={
        "title": "New", "project": "AI", "minutes": 12, "external_id": "n1"})
    assert r.status_code == 201
    body = r.get_json()
    assert body["title"] == "New" and body["project"] == "AI" and body["id"] == 1


def test_create_with_existing_external_id_updates(client, conn):
    create_task(conn, title="Old", external_id="n1")
    r = client.post("/todo/api/tasks", headers=AUTH, json={"title": "New", "external_id": "n1"})
    assert r.status_code == 200
    assert get_task(conn, 1).title == "New"


def test_create_validation_error(client):
    r = client.post("/todo/api/tasks", headers=AUTH, json={"title": "x", "priority": 7})
    assert r.status_code == 400
    assert r.get_json()["errors"][0]["row"] == 1


def test_patch_fields_status_and_clearing(client, conn):
    create_task(conn, title="T", notes="n", url="https://a.example", est_minutes=5)
    r = client.patch("/todo/api/tasks/1", headers=AUTH, json={
        "title": "T2", "priority": "high", "notes": None, "url": None, "minutes": 9,
        "status": "done", "focused": True})
    assert r.status_code == 200
    t = get_task(conn, 1)
    assert (t.title, t.priority, t.notes, t.url, t.est_minutes, t.status, t.focused) == (
        "T2", 1, None, None, 9, "done", True)
    client.patch("/todo/api/tasks/1", headers=AUTH, json={"status": "pending"})
    assert get_task(conn, 1).status == "pending"


def test_patch_parent_and_project(client, conn):
    create_task(conn, title="P", external_id="p")
    create_task(conn, title="C")
    client.patch("/todo/api/tasks/2", headers=AUTH, json={"parent": "p", "project": "AI"})
    t = get_task(conn, 2)
    assert t.parent_id == 1 and t.project_id is not None
    client.patch("/todo/api/tasks/2", headers=AUTH, json={"parent": None, "project": None})
    t = get_task(conn, 2)
    assert t.parent_id is None and t.project_id is None


def test_patch_rejects_cycle_and_bad_values(client, conn):
    create_task(conn, title="P")
    create_task(conn, title="C", parent_id=1)
    assert client.patch("/todo/api/tasks/1", headers=AUTH, json={"parent": "#2"}).status_code == 400
    assert client.patch("/todo/api/tasks/1", headers=AUTH, json={"due": "soon"}).status_code == 400
    assert client.patch("/todo/api/tasks/1", headers=AUTH, json={"title": ""}).status_code == 400
    assert client.patch("/todo/api/tasks/1", headers=AUTH, json={"bogus": 1}).status_code == 400


def test_patch_by_external_id(client, conn):
    create_task(conn, title="T", external_id="k")
    client.patch("/todo/api/tasks/ext/k", headers=AUTH, json={"status": "done"})
    assert get_task_by_external_id(conn, "k").status == "done"


def test_delete_task(client, conn):
    create_task(conn, title="T")
    assert client.delete("/todo/api/tasks/1", headers=AUTH).status_code == 204
    assert get_task(conn, 1) is None


def test_import_json_and_text(client, conn):
    r = client.post("/todo/api/import", headers=AUTH, json=[
        {"title": "S", "external_id": "s"}, {"title": "I", "parent": "s"}])
    assert r.status_code == 200
    assert r.get_json()["created"] == 2
    r = client.post("/todo/api/import?project=Reading", headers=AUTH,
                    data="Sec\n  item\n", content_type="text/plain")
    assert r.get_json()["created"] == 2
    r = client.post("/todo/api/import", headers=AUTH, json=[{"title": ""}])
    assert r.status_code == 400 and r.get_json()["errors"]


def test_cli_passes_api_token(monkeypatch):
    from click.testing import CliRunner
    from todo.cli import cli
    import todo.web as web
    seen = {}

    class FakeApp:
        def run(self, host, port, **kw):
            pass

    def fake_create_app(db_path=None, allowed_email="", api_token=""):
        seen["api_token"] = api_token
        return FakeApp()

    monkeypatch.setattr(web, "create_app", fake_create_app)
    monkeypatch.setenv("TODO_WEB_API_TOKEN", "tok")
    r = CliRunner().invoke(cli, ["web"])
    assert r.exit_code == 0, r.output
    assert seen["api_token"] == "tok"


def test_list_tasks_q(client, conn):
    create_task(conn, title="Attention paper")
    create_task(conn, title="Other")
    r = client.get("/todo/api/tasks?q=attention", headers=AUTH)
    assert [t["title"] for t in r.get_json()["tasks"]] == ["Attention paper"]


def test_reports_api(client, conn):
    from todo.reports import generate_month_report
    generate_month_report(conn, 2026, 10)
    r = client.get("/todo/api/reports", headers=AUTH)
    assert [x["period"] for x in r.get_json()["reports"]] == ["2026-10"]
    r = client.get("/todo/api/reports/2026-10", headers=AUTH)
    assert r.get_json()["data"]["label"] == "October 2026" and r.get_json()["markdown"].startswith("# ")
    assert client.get("/todo/api/reports/2020-01", headers=AUTH).status_code == 404
