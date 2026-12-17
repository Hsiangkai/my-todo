"""Flask web UI mounted under /todo."""

import sqlite3

import pytest

from todo.db import init_db
from todo.tasks import create_project, create_task, get_task, toggle_focus
from todo.time_tracking import get_active_session, start_timer


@pytest.fixture
def db_path(tmp_path):
    path = tmp_path / "todo.db"
    conn = _open(path)
    init_db(conn)
    conn.close()
    return path


def _open(path) -> sqlite3.Connection:
    c = sqlite3.connect(str(path))
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys = ON")
    return c


@pytest.fixture
def conn(db_path):
    c = _open(db_path)
    yield c
    c.close()


@pytest.fixture
def client(db_path):
    from todo.web import create_app
    app = create_app(db_path=db_path)
    app.config["TESTING"] = True
    return app.test_client()


# --- routing / prefix ---------------------------------------------------------

def test_index_served_under_prefix(client):
    r = client.get("/todo/")
    assert r.status_code == 200
    assert b"<html" in r.data


def test_bare_prefix_redirects_to_slash(client):
    r = client.get("/todo")
    assert r.status_code in (301, 302, 308)
    assert r.headers["Location"].endswith("/todo/")


def test_root_is_not_served(client):
    assert client.get("/").status_code == 404


def test_stylesheet_served_under_prefix(client):
    r = client.get("/todo/static/style.css")
    assert r.status_code == 200
    assert "text/css" in r.headers["Content-Type"]


# --- auth gate ----------------------------------------------------------------

def test_allowed_email_rejects_missing_header(db_path):
    from todo.web import create_app
    app = create_app(db_path=db_path, allowed_email="me@example.com")
    c = app.test_client()
    assert c.get("/todo/").status_code == 403


def test_allowed_email_rejects_other_user(db_path):
    from todo.web import create_app
    app = create_app(db_path=db_path, allowed_email="me@example.com")
    c = app.test_client()
    r = c.get("/todo/", headers={"Cf-Access-Authenticated-User-Email": "x@example.com"})
    assert r.status_code == 403


def test_allowed_email_accepts_matching_header_case_insensitive(db_path):
    from todo.web import create_app
    app = create_app(db_path=db_path, allowed_email="Me@Example.com")
    c = app.test_client()
    r = c.get("/todo/", headers={"Cf-Access-Authenticated-User-Email": "me@example.COM"})
    assert r.status_code == 200


def test_cross_origin_post_rejected(client, conn):
    create_task(conn, title="Keep me")
    r = client.post("/todo/task/1/delete", headers={"Origin": "https://evil.example"})
    assert r.status_code == 403
    assert get_task(conn, 1) is not None


def test_same_origin_post_allowed(client, conn):
    create_task(conn, title="Bye")
    r = client.post("/todo/task/1/delete", headers={"Origin": "http://localhost"})
    assert r.status_code == 302
    assert get_task(conn, 1) is None


# --- listing ------------------------------------------------------------------

def test_index_lists_pending_tasks_grouped_by_project(client, conn):
    p = create_project(conn, "work")
    create_task(conn, title="Write report", project_id=p.id)
    create_task(conn, title="Buy milk")
    html = client.get("/todo/").get_data(as_text=True)
    assert "Write report" in html
    assert "Buy milk" in html
    assert "work" in html


def test_index_hides_done_tasks_by_default(client, conn):
    create_task(conn, title="Finished thing")
    conn.execute("UPDATE tasks SET status='done' WHERE id=1")
    conn.commit()
    assert "Finished thing" not in client.get("/todo/").get_data(as_text=True)
    assert "Finished thing" in client.get("/todo/?status=done").get_data(as_text=True)


def test_index_filters_by_project(client, conn):
    a = create_project(conn, "alpha")
    b = create_project(conn, "beta")
    create_task(conn, title="Alpha task", project_id=a.id)
    create_task(conn, title="Beta task", project_id=b.id)
    html = client.get(f"/todo/?project={a.id}").get_data(as_text=True)
    assert "Alpha task" in html
    assert "Beta task" not in html


def test_index_shows_subtasks_nested(client, conn):
    create_task(conn, title="Parent")
    create_task(conn, title="Child step", parent_id=1)
    html = client.get("/todo/").get_data(as_text=True)
    assert "Child step" in html


def test_index_shows_focus_section(client, conn):
    create_task(conn, title="Important one")
    toggle_focus(conn, 1)
    html = client.get("/todo/").get_data(as_text=True)
    assert "Focus" in html
    assert html.count("Important one") >= 1


def test_index_marks_overdue(client, conn):
    create_task(conn, title="Late", due_date="2000-01-01")
    assert "overdue" in client.get("/todo/").get_data(as_text=True).lower()


def test_index_escapes_html_in_titles(client, conn):
    create_task(conn, title="<script>alert(1)</script>")
    html = client.get("/todo/").get_data(as_text=True)
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;" in html


def test_index_shows_active_timer(client, conn):
    create_task(conn, title="Timed task")
    start_timer(conn, 1)
    html = client.get("/todo/").get_data(as_text=True)
    assert "Stop" in html


# --- task detail --------------------------------------------------------------

def test_task_detail(client, conn):
    create_task(conn, title="Detailed", notes="line one\nline two")
    create_task(conn, title="Sub", parent_id=1)
    html = client.get("/todo/task/1").get_data(as_text=True)
    assert "Detailed" in html
    assert "line two" in html
    assert "Sub" in html


def test_task_detail_missing_is_404(client):
    assert client.get("/todo/task/999").status_code == 404


# --- mutations ----------------------------------------------------------------

def test_add_task(client, conn):
    p = create_project(conn, "home")
    r = client.post("/todo/add", data={
        "title": "Fix sink", "project_id": str(p.id), "priority": "1",
        "due_date": "2030-01-02", "notes": "call plumber",
    })
    assert r.status_code == 302
    t = get_task(conn, 1)
    assert (t.title, t.project_id, t.priority, t.due_date, t.notes) == (
        "Fix sink", p.id, 1, "2030-01-02", "call plumber")


def test_add_subtask(client, conn):
    create_task(conn, title="Parent")
    client.post("/todo/add", data={"title": "Kid", "parent_id": "1"})
    assert get_task(conn, 2).parent_id == 1


def test_add_recurrent_task(client, conn):
    client.post("/todo/add", data={"title": "Exercise", "recur": "daily"})
    t = get_task(conn, 1)
    assert t.recur_pattern == "daily"
    assert t.period_start is not None


def test_add_rejects_empty_title(client, conn):
    r = client.post("/todo/add", data={"title": "   "})
    assert r.status_code == 400
    assert get_task(conn, 1) is None


def test_add_rejects_bad_recur(client, conn):
    r = client.post("/todo/add", data={"title": "x", "recur": "fortnightly"})
    assert r.status_code == 400


def test_add_rejects_bad_due_date(client, conn):
    r = client.post("/todo/add", data={"title": "x", "due_date": "tomorrow"})
    assert r.status_code == 400


def test_done_and_undone(client, conn):
    create_task(conn, title="T")
    client.post("/todo/task/1/done")
    assert get_task(conn, 1).status == "done"
    client.post("/todo/task/1/undone")
    assert get_task(conn, 1).status == "pending"


def test_done_recurrent_rolls_over(client, conn):
    create_task(conn, title="Daily", recur_pattern="daily")
    client.post("/todo/task/1/done")
    assert get_task(conn, 1) is None
    assert get_task(conn, 2).title == "Daily"


def test_toggle_focus(client, conn):
    create_task(conn, title="T")
    client.post("/todo/task/1/focus")
    assert get_task(conn, 1).focused


def test_start_and_stop_timer(client, conn):
    create_task(conn, title="T")
    client.post("/todo/task/1/start")
    assert get_active_session(conn).task_id == 1
    client.post("/todo/stop")
    assert get_active_session(conn) is None


def test_stop_without_timer_is_harmless(client):
    assert client.post("/todo/stop").status_code == 302


def test_edit_task(client, conn):
    create_task(conn, title="Old", priority=2)
    client.post("/todo/task/1/edit", data={
        "title": "New", "notes": "n", "priority": "3", "due_date": "2031-05-06",
        "project_id": "",
    })
    t = get_task(conn, 1)
    assert (t.title, t.notes, t.priority, t.due_date) == ("New", "n", 3, "2031-05-06")


def test_edit_can_clear_due_date_and_notes(client, conn):
    create_task(conn, title="T", due_date="2031-01-01", notes="x")
    client.post("/todo/task/1/edit", data={"title": "T", "due_date": "", "notes": "",
                                            "priority": "2", "project_id": ""})
    t = get_task(conn, 1)
    assert t.due_date is None
    assert t.notes is None


def test_edit_moves_project(client, conn):
    p = create_project(conn, "p")
    create_task(conn, title="T")
    client.post("/todo/task/1/edit", data={"title": "T", "priority": "2",
                                            "project_id": str(p.id)})
    assert get_task(conn, 1).project_id == p.id


def test_delete_task(client, conn):
    create_task(conn, title="T")
    client.post("/todo/task/1/delete")
    assert get_task(conn, 1) is None


def test_mutation_on_missing_task_is_404(client):
    assert client.post("/todo/task/42/done").status_code == 404


def test_redirect_honours_safe_next(client, conn):
    create_task(conn, title="T")
    r = client.post("/todo/task/1/done", data={"next": "/todo/task/1"})
    assert r.headers["Location"].endswith("/todo/task/1")


def test_redirect_ignores_offsite_next(client, conn):
    create_task(conn, title="T")
    r = client.post("/todo/task/1/done", data={"next": "https://evil.example/"})
    assert "evil" not in r.headers["Location"]
    r = client.post("/todo/task/1/undone", data={"next": "//evil.example/"})
    assert "evil" not in r.headers["Location"]


def test_add_project(client, conn):
    client.post("/todo/project/add", data={"name": "garden"})
    assert conn.execute("SELECT name FROM projects").fetchone()["name"] == "garden"


# --- stats --------------------------------------------------------------------

def test_stats_page(client, conn):
    p = create_project(conn, "work")
    create_task(conn, title="A", project_id=p.id)
    create_task(conn, title="Run", recur_pattern="daily")
    html = client.get("/todo/stats").get_data(as_text=True)
    assert "work" in html
    assert "Run" in html


# --- CLI ----------------------------------------------------------------------

def test_cli_web_runs_app_with_options(monkeypatch):
    from click.testing import CliRunner
    from todo.cli import cli
    import todo.web as web

    seen = {}

    class FakeApp:
        def run(self, host, port, **kw):
            seen.update(host=host, port=port)

    def fake_create_app(db_path=None, allowed_email="", api_token=""):
        seen["allowed_email"] = allowed_email
        return FakeApp()

    monkeypatch.setattr(web, "create_app", fake_create_app)
    monkeypatch.setenv("TODO_WEB_ALLOWED_EMAIL", "me@example.com")
    r = CliRunner().invoke(cli, ["web", "--host", "127.0.0.1", "--port", "9001"])
    assert r.exit_code == 0, r.output
    assert seen == {"host": "127.0.0.1", "port": 9001, "allowed_email": "me@example.com"}


# --- foldable groups ----------------------------------------------------------

def test_project_groups_are_foldable(client, conn):
    p = create_project(conn, "work")
    create_task(conn, title="A", project_id=p.id)
    create_task(conn, title="B")
    toggle_focus(conn, 2)
    html = client.get("/todo/").get_data(as_text=True)
    # Project groups start folded; Focus stays open.
    assert f'<details class="card group" data-project-id="{p.id}" data-group="project-{p.id}">' in html
    assert '<details class="card group" data-group="project-none">' in html
    assert '<details class="card group focus-card" data-group="focus" open>' in html


# --- quick priority -----------------------------------------------------------

def test_set_priority(client, conn):
    create_task(conn, title="T")
    r = client.post("/todo/task/1/priority", data={"priority": "1"})
    assert r.status_code == 302
    assert get_task(conn, 1).priority == 1


def test_set_priority_rejects_bad_value(client, conn):
    create_task(conn, title="T")
    assert client.post("/todo/task/1/priority", data={"priority": "7"}).status_code == 400
    assert get_task(conn, 1).priority == 2


def test_set_priority_missing_task_is_404(client):
    assert client.post("/todo/task/9/priority", data={"priority": "1"}).status_code == 404


def test_rows_have_priority_control(client, conn):
    create_task(conn, title="T", priority=3)
    for url in ("/todo/", "/todo/task/1"):
        html = client.get(url).get_data(as_text=True)
        assert 'action="/todo/task/1/priority"' in html
        assert '<option value="3" selected>' in html


# --- high-priority filter -----------------------------------------------------

def test_high_filter_lists_only_high_priority(client, conn):
    create_task(conn, title="Urgent top", priority=1)
    create_task(conn, title="Normal top", priority=2)
    create_task(conn, title="Urgent child", parent_id=2, priority=1)
    html = client.get("/todo/?priority=1").get_data(as_text=True)
    assert "Urgent top" in html
    assert "Urgent child" in html  # sub-tasks included, listed flat
    assert ">Normal top</a>" not in html  # only named as the child's parent
    assert "in Normal top" in html


def test_high_filter_groups_open_and_not_remembered(client, conn):
    p = create_project(conn, "work")
    create_task(conn, title="Urgent", project_id=p.id, priority=1)
    html = client.get("/todo/?priority=1").get_data(as_text=True)
    assert f'<details class="card group" data-project-id="{p.id}" open>' in html
    assert 'data-group="project-' not in html


def test_high_filter_respects_status_and_project(client, conn):
    a = create_project(conn, "a")
    create_task(conn, title="A high", project_id=a.id, priority=1)
    create_task(conn, title="Loose high", priority=1)
    create_task(conn, title="Done high", priority=1)
    conn.execute("UPDATE tasks SET status='done' WHERE id=3")
    conn.commit()
    html = client.get(f"/todo/?priority=1&project={a.id}").get_data(as_text=True)
    assert "A high" in html and "Loose high" not in html
    assert "Done high" not in client.get("/todo/?priority=1").get_data(as_text=True)


def test_high_filter_toggle_link(client):
    html = client.get("/todo/").get_data(as_text=True)
    assert "priority=1" in html


# --- auto focus -------------------------------------------------------------

def test_index_auto_focuses_tasks_due_by_tomorrow(client, conn):
    from datetime import date, timedelta
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    create_task(conn, title="Due tomorrow", due_date=tomorrow)
    html = client.get("/todo/").get_data(as_text=True)
    assert get_task(conn, 1).focused
    assert 'data-group="focus"' in html


# --- url field + markdown notes -----------------------------------------------

def test_add_task_with_url(client, conn):
    client.post("/todo/add", data={"title": "Watch talk", "url": "https://youtu.be/abc"})
    assert get_task(conn, 1).url == "https://youtu.be/abc"


def test_add_rejects_non_http_url(client, conn):
    r = client.post("/todo/add", data={"title": "x", "url": "javascript:alert(1)"})
    assert r.status_code == 400
    assert get_task(conn, 1) is None


def test_url_rendered_as_link_on_row_and_detail(client, conn):
    create_task(conn, title="Paper", url="https://arxiv.org/abs/1706.03762")
    for page in ("/todo/", "/todo/task/1"):
        html = client.get(page).get_data(as_text=True)
        assert 'href="https://arxiv.org/abs/1706.03762"' in html
        assert "arxiv.org" in html


def test_edit_sets_and_clears_url(client, conn):
    create_task(conn, title="T")
    form = {"title": "T", "priority": "2", "project_id": "", "url": "https://a.example/x"}
    client.post("/todo/task/1/edit", data=form)
    assert get_task(conn, 1).url == "https://a.example/x"
    form["url"] = ""
    client.post("/todo/task/1/edit", data=form)
    assert get_task(conn, 1).url is None


def test_notes_render_markdown(client, conn):
    notes = "# Reflect\n\n- [x] read part 1\n- [ ] read part 2\n\n**bold** and [doc](https://d.example)\n\nsee https://bare.example/page"
    create_task(conn, title="T", notes=notes)
    html = client.get("/todo/task/1").get_data(as_text=True)
    assert "<h1>Reflect</h1>" in html or "<h1>Reflect" in html
    assert "<strong>bold</strong>" in html
    assert 'href="https://d.example"' in html
    assert 'href="https://bare.example/page"' in html
    assert 'type="checkbox"' in html


def test_notes_markdown_is_sanitised(client, conn):
    create_task(conn, title="T", notes='<script>alert(1)</script>\n\n[x](javascript:alert(2))\n\n<img src=x onerror=alert(3)>')
    html = client.get("/todo/task/1").get_data(as_text=True)
    assert "<script>alert(1)" not in html
    assert "href=\"javascript:" not in html
    assert "<img src=x" not in html


# --- type + estimated minutes -------------------------------------------------

def test_add_task_with_type_and_minutes(client, conn):
    client.post("/todo/add", data={"title": "Talk", "task_type": "Video", "est_minutes": "18"})
    t = get_task(conn, 1)
    assert (t.task_type, t.est_minutes) == ("video", 18)


def test_add_rejects_bad_minutes(client, conn):
    assert client.post("/todo/add", data={"title": "x", "est_minutes": "-5"}).status_code == 400
    assert client.post("/todo/add", data={"title": "x", "est_minutes": "abc"}).status_code == 400


def test_edit_type_and_minutes(client, conn):
    create_task(conn, title="T", task_type="read", est_minutes=5)
    form = {"title": "T", "priority": "2", "project_id": "", "task_type": "paper", "est_minutes": "40"}
    client.post("/todo/task/1/edit", data=form)
    t = get_task(conn, 1)
    assert (t.task_type, t.est_minutes) == ("paper", 40)
    form.update(task_type="", est_minutes="")
    client.post("/todo/task/1/edit", data=form)
    t = get_task(conn, 1)
    assert (t.task_type, t.est_minutes) == (None, None)


def test_row_shows_type_and_minutes(client, conn):
    create_task(conn, title="T", task_type="podcast", est_minutes=35)
    html = client.get("/todo/").get_data(as_text=True)
    assert "podcast" in html and "35 min" in html


def test_filter_by_max_minutes(client, conn):
    create_task(conn, title="Quick read", est_minutes=15)
    create_task(conn, title="Long paper", est_minutes=45)
    create_task(conn, title="Unsized")
    create_task(conn, title="Quick child", parent_id=2, est_minutes=10)
    html = client.get("/todo/?max_min=20").get_data(as_text=True)
    assert "Quick read" in html and "Quick child" in html
    assert ">Long paper</a>" not in html and "Unsized" not in html


def test_filter_by_type(client, conn):
    create_task(conn, title="A video", task_type="video")
    create_task(conn, title="A read", task_type="read")
    html = client.get("/todo/?type=video").get_data(as_text=True)
    assert "A video" in html and "A read" not in html


def test_filters_combine(client, conn):
    create_task(conn, title="Short video", task_type="video", est_minutes=10)
    create_task(conn, title="Long video", task_type="video", est_minutes=50)
    create_task(conn, title="Short read", task_type="read", est_minutes=10)
    html = client.get("/todo/?type=video&max_min=20").get_data(as_text=True)
    assert "Short video" in html
    assert "Long video" not in html and "Short read" not in html


def test_type_filter_offers_existing_types(client, conn):
    create_task(conn, title="x", task_type="paper")
    html = client.get("/todo/").get_data(as_text=True)
    assert '<option value="paper"' in html


def test_flat_filter_rows_name_their_parent(client, conn):
    create_task(conn, title="Deep dive 3")
    create_task(conn, title="Short read", parent_id=1, est_minutes=10)
    html = client.get("/todo/?max_min=20").get_data(as_text=True)
    assert "in Deep dive 3" in html


# --- sub-task progress --------------------------------------------------------

def test_parent_row_and_detail_show_progress(client, conn):
    from todo.tasks import mark_done
    create_task(conn, title="Section")
    for i in range(4):
        create_task(conn, title=f"Item {i}", parent_id=1)
    mark_done(conn, 2)
    mark_done(conn, 3)
    assert "2/4 done" in client.get("/todo/").get_data(as_text=True)
    assert "2/4 done" in client.get("/todo/task/1").get_data(as_text=True)


def test_task_without_children_shows_no_progress(client, conn):
    create_task(conn, title="Solo")
    assert "/0 done" not in client.get("/todo/").get_data(as_text=True)
    assert " done</span>" not in client.get("/todo/").get_data(as_text=True)


# --- import page --------------------------------------------------------------

def test_import_page_renders(client):
    r = client.get("/todo/import")
    assert r.status_code == 200
    assert "<textarea" in r.get_data(as_text=True)


def test_import_page_imports_lines_into_project(client, conn):
    create_project(conn, "Reading")
    r = client.post("/todo/import", data={"text": "Section\n  item a\n  item b\n",
                                          "project": "Reading"})
    assert r.status_code == 200
    html = r.get_data(as_text=True)
    assert "3 created" in html
    assert get_task(conn, 2).parent_id == 1


def test_import_page_shows_errors_and_keeps_text(client, conn):
    r = client.post("/todo/import", data={"text": '[{"title": "x", "priority": 9}]'})
    assert r.status_code == 400
    html = r.get_data(as_text=True)
    assert "row 1" in html.lower() and "priority" in html
    assert "&#34;priority&#34;: 9" in html or "&quot;priority&quot;: 9" in html
    assert get_task(conn, 1) is None


def test_nav_links_to_import(client):
    assert 'href="/todo/import"' in client.get("/todo/").get_data(as_text=True)


# --- sub-tasks whose status differs from their parent -------------------------

def test_done_view_shows_done_subtask_of_pending_parent(client, conn):
    from todo.tasks import mark_done
    create_task(conn, title="Section 1")
    create_task(conn, title="Ticked item", parent_id=1)
    mark_done(conn, 2)
    html = client.get("/todo/?status=done").get_data(as_text=True)
    assert ">Ticked item</a>" in html
    assert "in Section 1" in html
    assert ">Section 1</a>" not in html  # the pending parent itself is not listed


def test_pending_view_shows_pending_subtask_of_done_parent(client, conn):
    from todo.tasks import mark_done
    create_task(conn, title="Closed section")
    create_task(conn, title="Leftover", parent_id=1)
    mark_done(conn, 1)
    html = client.get("/todo/").get_data(as_text=True)
    assert ">Leftover</a>" in html and "in Closed section" in html


def test_detached_subtasks_respect_project_filter(client, conn):
    from todo.tasks import mark_done
    a = create_project(conn, "a")
    b = create_project(conn, "b")
    create_task(conn, title="PA", project_id=a.id)
    create_task(conn, title="Item A", parent_id=1, project_id=a.id)
    create_task(conn, title="PB", project_id=b.id)
    create_task(conn, title="Item B", parent_id=3, project_id=b.id)
    mark_done(conn, 2)
    mark_done(conn, 4)
    html = client.get(f"/todo/?status=done&project={a.id}").get_data(as_text=True)
    assert ">Item A</a>" in html and ">Item B</a>" not in html


def test_done_subtask_not_listed_twice_when_parent_done(client, conn):
    from todo.tasks import mark_done
    create_task(conn, title="Sec")
    create_task(conn, title="Kid", parent_id=1)
    mark_done(conn, 2)
    mark_done(conn, 1)
    html = client.get("/todo/?status=done").get_data(as_text=True)
    assert html.count(">Kid</a>") == 1


# --- drag-to-reorder project groups ------------------------------------------

def test_index_groups_follow_saved_order(client, conn):
    from todo.tasks import reorder_projects
    a, b = create_project(conn, "alpha"), create_project(conn, "beta")
    create_task(conn, title="in alpha", project_id=a.id)
    create_task(conn, title="in beta", project_id=b.id)
    reorder_projects(conn, [b.id, a.id])
    html = client.get("/todo/").get_data(as_text=True)
    assert html.index("in beta") < html.index("in alpha")


def test_groups_have_drag_handles(client, conn):
    p = create_project(conn, "alpha")
    create_task(conn, title="x", project_id=p.id)
    create_task(conn, title="loose")
    html = client.get("/todo/").get_data(as_text=True)
    assert f'data-project-id="{p.id}"' in html
    assert 'class="grip"' in html
    assert html.count('class="grip"') == 1  # "(no project)" is not draggable


def test_save_project_order_endpoint(client, conn):
    a, b = create_project(conn, "alpha"), create_project(conn, "beta")
    r = client.post("/todo/projects/order", json={"order": [b.id, a.id]},
                    headers={"Origin": "http://localhost"})
    assert r.status_code == 204
    from todo.tasks import list_projects_ordered
    assert [p.name for p in list_projects_ordered(conn)] == ["beta", "alpha"]


def test_save_project_order_rejects_bad_body(client):
    assert client.post("/todo/projects/order", json={"order": "nope"}).status_code == 400
    assert client.post("/todo/projects/order", json={"order": ["x"]}).status_code == 400


def test_save_project_order_cross_origin_rejected(client, conn):
    a = create_project(conn, "alpha")
    r = client.post("/todo/projects/order", json={"order": [a.id]},
                    headers={"Origin": "https://evil.example"})
    assert r.status_code == 403


# --- app icon / installable web app -------------------------------------------

def test_pages_link_icons_and_manifest(client):
    html = client.get("/todo/").get_data(as_text=True)
    assert 'rel="manifest" href="/todo/manifest.webmanifest"' in html
    assert 'rel="apple-touch-icon" href="/todo/static/icon-180.png"' in html
    assert 'rel="icon" type="image/svg+xml" href="/todo/static/icon.svg"' in html
    assert 'name="apple-mobile-web-app-title" content="Todo"' in html
    assert 'name="theme-color"' in html


def test_manifest(client):
    r = client.get("/todo/manifest.webmanifest")
    assert r.status_code == 200
    assert r.mimetype == "application/manifest+json"
    m = r.get_json(force=True)
    assert m["start_url"] == "/todo/" and m["scope"] == "/todo/"
    assert m["display"] == "standalone" and m["name"] == "Todo"
    sizes = {i["sizes"] for i in m["icons"]}
    assert {"192x192", "512x512"} <= sizes
    for icon in m["icons"]:
        assert client.get(icon["src"]).status_code == 200


def test_icon_files_are_pngs_of_right_size(client):
    import struct
    for size in (180, 192, 512):
        r = client.get(f"/todo/static/icon-{size}.png")
        assert r.status_code == 200 and r.mimetype == "image/png"
        w, h = struct.unpack(">II", r.data[16:24])
        assert (w, h) == (size, size)


# --- history page -------------------------------------------------------------

def _mark_done_at(conn, task_id, at):
    conn.execute("UPDATE tasks SET status='done', completed_at=? WHERE id=?", (at, task_id))
    conn.commit()


def test_history_page_week(client, conn):
    create_task(conn, title="Read paper")
    _mark_done_at(conn, 1, "2026-11-24 10:00:00")
    html = client.get("/todo/history?period=week&date=2026-11-25").get_data(as_text=True)
    assert "Week of Mon 23 Nov 2026" in html
    assert "Read paper" in html
    assert "1 done" in html


def test_history_page_navigation_links(client):
    html = client.get("/todo/history?period=month&date=2026-03-31").get_data(as_text=True)
    assert "date=2026-02-28" in html and "date=2026-04-30" in html
    assert 'period=year' in html


def test_history_page_defaults_and_bad_input(client):
    assert client.get("/todo/history").status_code == 200
    assert client.get("/todo/history?period=decade").status_code == 400
    assert client.get("/todo/history?date=soon").status_code == 400


def test_nav_links_to_history(client):
    assert 'href="/todo/history"' in client.get("/todo/").get_data(as_text=True)


def test_stats_page_shows_achievements_and_heatmap(client, conn):
    from datetime import date
    create_task(conn, title="Win")
    conn.execute("UPDATE tasks SET status='done', completed_at=? WHERE id=1",
                 (f"{date.today().isoformat()} 08:00:00",))
    conn.commit()
    html = client.get("/todo/stats").get_data(as_text=True)
    for text in ("day streak", "On time", "Backlog", "Tracked", "heatmap"):
        assert text in html, text
    assert html.count('class="hm-cell') >= 26 * 7
    assert 'class="hm-cell l4"' in html  # today's only completion is the max level


# --- search -------------------------------------------------------------------

def test_index_search_box_and_results_include_done(client, conn):
    from todo.tasks import mark_done
    create_task(conn, title="Attention paper")
    t = create_task(conn, title="Attention video")
    mark_done(conn, t.id)
    create_task(conn, title="Groceries")
    html = client.get("/todo/").get_data(as_text=True)
    assert 'name="q"' in html
    html = client.get("/todo/?q=attention").get_data(as_text=True)
    assert ">Attention paper</a>" in html and ">Attention video</a>" in html
    assert ">Groceries</a>" not in html
    html = client.get("/todo/?q=attention&status=pending").get_data(as_text=True)
    assert ">Attention video</a>" not in html


def test_stats_page_has_charts(client, conn):
    from datetime import date
    p = create_project(conn, "AI")
    create_task(conn, title="Win", project_id=p.id, task_type="read", due_date=date.today().isoformat())
    conn.execute("UPDATE tasks SET status='done', completed_at=? WHERE id=1",
                 (f"{date.today().isoformat()} 08:00:00",))
    conn.commit()
    html = client.get("/todo/stats").get_data(as_text=True)
    for title in ("Completed per week", "By weekday", "By hour", "Completions by project",
                  "By type", "Completion rate"):
        assert title in html, title
    assert html.count('class="col-mark') >= 12 + 7 + 24
    assert 'class="hbar' in html and 'class="meter' in html
    assert 'data-tip="' in html  # hover tooltips


# --- reports ------------------------------------------------------------------

def _seed_month(conn):
    create_task(conn, title="Shipped it")
    conn.execute("UPDATE tasks SET status='done', completed_at='2026-10-14 10:00:00' WHERE id=1")
    conn.commit()


def test_reports_archive_lists_reports(client, conn):
    from todo.reports import generate_month_report
    _seed_month(conn)
    generate_month_report(conn, 2026, 10)
    html = client.get("/todo/reports").get_data(as_text=True)
    assert "October 2026" in html and 'href="/todo/reports/2026-10"' in html
    assert 'href="/todo/reports"' in client.get("/todo/").get_data(as_text=True)  # nav


def test_report_page_and_markdown_download(client, conn):
    from todo.reports import generate_month_report
    _seed_month(conn)
    generate_month_report(conn, 2026, 10)
    html = client.get("/todo/reports/2026-10").get_data(as_text=True)
    assert "October 2026" in html and "Shipped it" in html and 'class="col-mark' in html
    r = client.get("/todo/reports/2026-10.md")
    assert r.status_code == 200 and r.mimetype == "text/markdown"
    assert r.get_data(as_text=True).startswith("# October 2026")
    assert "attachment" in r.headers.get("Content-Disposition", "")
    assert client.get("/todo/reports/2020-01").status_code == 404


def test_generate_report_from_web(client, conn):
    from todo.reports import get_report
    _seed_month(conn)
    r = client.post("/todo/reports/generate", data={"month": "2026-10"})
    assert r.status_code == 302 and r.headers["Location"].endswith("/todo/reports/2026-10")
    assert get_report(conn, "2026-10")["data"]["summary"]["done"] == 1
    assert client.post("/todo/reports/generate", data={"month": "2026-99"}).status_code == 400
    # regenerate
    create_task(conn, title="Late add")
    conn.execute("UPDATE tasks SET status='done', completed_at='2026-10-20 10:00:00' WHERE id=2")
    conn.commit()
    client.post("/todo/reports/generate", data={"month": "2026-10", "force": "1"})
    assert get_report(conn, "2026-10")["data"]["summary"]["done"] == 2


# --- calendar page ------------------------------------------------------------

def test_calendar_page_month_grid_and_selected_day(client, conn):
    create_task(conn, title="Dentist", due_date="2026-03-20")
    html = client.get("/todo/calendar?date=2026-03-20").get_data(as_text=True)
    assert "March 2026" in html
    # Mon-first grid: 1 Mar 2026 is a Sunday -> grid starts Mon 23 Feb, 6 weeks.
    assert html.count('class="cal-day') == 42
    assert "date=2026-02-23" in html
    assert "Fri 20 Mar 2026" in html
    assert "Dentist" in html


def test_calendar_page_day_without_tasks(client, conn):
    create_task(conn, title="Dentist", due_date="2026-03-20")
    html = client.get("/todo/calendar?date=2026-03-21").get_data(as_text=True)
    assert "Dentist" not in html
    assert "Nothing scheduled" in html


def test_calendar_page_shows_completed_on_day(client, conn):
    create_task(conn, title="Shipped it")
    _mark_done_at(conn, 1, "2026-03-20 12:00:00")
    html = client.get("/todo/calendar?date=2026-03-20").get_data(as_text=True)
    assert "Shipped it" in html


def test_calendar_page_month_navigation(client):
    html = client.get("/todo/calendar?date=2026-03-31").get_data(as_text=True)
    assert "date=2026-02-28" in html and "date=2026-04-30" in html


def test_calendar_page_defaults_and_bad_input(client):
    assert client.get("/todo/calendar").status_code == 200
    assert client.get("/todo/calendar?date=soon").status_code == 400


def test_nav_links_to_calendar(client):
    assert 'href="/todo/calendar"' in client.get("/todo/").get_data(as_text=True)


# --- sidebar ------------------------------------------------------------------

def test_sidebar_on_every_page(client):
    for path in ("/todo/", "/todo/calendar", "/todo/history", "/todo/stats", "/todo/reports"):
        assert 'class="sidebar"' in client.get(path).get_data(as_text=True), path


def test_sidebar_project_counts(client, conn):
    from datetime import date, timedelta
    p = create_project(conn, "Home")
    create_task(conn, title="A", project_id=p.id)
    create_task(conn, title="B", project_id=p.id,
                due_date=(date.today() - timedelta(days=2)).isoformat())
    done = create_task(conn, title="C", project_id=p.id)
    conn.execute("UPDATE tasks SET status='done' WHERE id=?", (done.id,))
    conn.commit()
    html = client.get("/todo/").get_data(as_text=True)
    item = html[html.index(f'href="/todo/?project={p.id}"'):]
    item = item[:item.index("</a>")]
    assert "Home" in item
    assert 'class="side-late">1<' in item
    assert 'class="side-count">2<' in item


def test_sidebar_today_and_focus_counts(client, conn):
    from datetime import date, timedelta
    create_task(conn, title="Late", due_date=(date.today() - timedelta(days=1)).isoformat())
    create_task(conn, title="Now", due_date=date.today().isoformat())
    toggle_focus(conn, 2)
    html = client.get("/todo/history").get_data(as_text=True)
    today = html[html.index('data-side="today"'):]
    today = today[:today.index("</a>")]
    assert 'class="side-late">1<' in today and 'class="side-count">2<' in today
    assert f'class="cal-icon">{date.today().day}<' in today
    focus = html[html.index('data-side="focus"'):]
    assert 'class="side-count">1<' in focus[:focus.index("</a>")]


def test_sidebar_marks_current_page(client):
    html = client.get("/todo/stats").get_data(as_text=True)
    assert 'class="side-item on" href="/todo/stats"' in html


def test_sidebar_mini_calendar(client):
    from datetime import date
    html = client.get("/todo/").get_data(as_text=True)
    assert html.count('class="mini-day') == 42
    t = date.today().isoformat()
    assert f'class="mini-day today" href="/todo/calendar?date={t}"' in html


def test_menu_button_for_small_screens(client):
    assert 'class="menu-btn"' in client.get("/todo/").get_data(as_text=True)


def test_due_label():
    from datetime import date
    from todo.web import _due_label
    today = date(2026, 12, 16)  # Wednesday
    assert _due_label("2026-12-16", today) == "Today"
    assert _due_label("2026-12-17", today) == "Tomorrow"
    assert _due_label("2026-12-15", today) == "Yesterday"
    assert _due_label("2026-12-06", today) == "10 days ago"
    assert _due_label("2026-12-21", today) == "Mon"
    assert _due_label("2026-12-23", today) == "23 Dec"
    assert _due_label("2027-01-05", today) == "5 Jan 2027"


def test_task_row_shows_due_label_and_focus_star(client, conn):
    from datetime import date
    create_task(conn, title="Now", due_date=date.today().isoformat())
    toggle_focus(conn, 1)
    html = client.get("/todo/").get_data(as_text=True)
    assert '<span class="when">Today</span>' in html
    assert 'class="star"' in html


# --- add-task page ------------------------------------------------------------

def test_task_list_has_no_inline_add_form(client):
    html = client.get("/todo/").get_data(as_text=True)
    assert 'action="/todo/add"' not in html
    assert 'href="/todo/add' in html


def test_add_page_shows_all_fields(client):
    html = client.get("/todo/add").get_data(as_text=True)
    assert 'action="/todo/add"' in html
    for name in ("title", "project_id", "priority", "due_date", "recur",
                 "task_type", "est_minutes", "url", "notes"):
        assert f'name="{name}"' in html, name
    assert "<details" not in html[html.index("<main>"):]


def test_add_page_preselects_project_and_returns_to_list(client, conn):
    p = create_project(conn, "Home")
    html = client.get(f"/todo/add?project={p.id}&next=/todo/?project={p.id}").get_data(as_text=True)
    assert f'<option value="{p.id}" selected>' in html
    assert f'name="next" value="/todo/?project={p.id}"' in html


def test_task_list_add_link_carries_project(client, conn):
    p = create_project(conn, "Home")
    html = client.get(f"/todo/?project={p.id}").get_data(as_text=True)
    assert f'href="/todo/add?project={p.id}' in html


def test_add_another_returns_to_add_page(client, conn):
    p = create_project(conn, "Home")
    r = client.post("/todo/add", data={"title": "One", "project_id": str(p.id),
                                       "next": "/todo/", "again": "1"})
    assert r.status_code == 302
    loc = r.headers["Location"]
    assert loc.startswith("/todo/add?") and f"project={p.id}" in loc and "added=1" in loc
    html = client.get(loc).get_data(as_text=True)
    assert "Added" in html and "One" in html


# --- collapsible search -------------------------------------------------------

def _search_form(html):
    start = html.index('class="search"')
    return html[html.rindex("<form", 0, start):html.index("</form>", start)]


def test_search_hidden_by_default_with_toggle(client):
    html = client.get("/todo/").get_data(as_text=True)
    assert " hidden" in _search_form(html).split(">")[0]
    assert 'class="icon-btn search-toggle"' in html
    assert 'aria-expanded="false"' in html


def test_search_open_when_query_present(client):
    html = client.get("/todo/?q=fence").get_data(as_text=True)
    assert " hidden" not in _search_form(html).split(">")[0]
    assert 'aria-expanded="true"' in html


# --- add links default to the current project ---------------------------------

def _add_links(html):
    import re
    return re.findall(r'href="(/todo/add[^"]*)"', html)


def test_every_add_link_carries_current_project(client, conn):
    p = create_project(conn, "Home")
    for path in (f"/todo/?project={p.id}", f"/todo/calendar?project={p.id}",
                 f"/todo/history?project={p.id}"):
        links = _add_links(client.get(path).get_data(as_text=True))
        assert links and all(f"project={p.id}" in l for l in links), (path, links)


def test_add_links_on_task_page_use_task_project(client, conn):
    p = create_project(conn, "Home")
    t = create_task(conn, title="In home", project_id=p.id)
    links = _add_links(client.get(f"/todo/task/{t.id}").get_data(as_text=True))
    assert links and all(f"project={p.id}" in l for l in links)


def test_add_links_without_project(client):
    links = _add_links(client.get("/todo/").get_data(as_text=True))
    assert links and not any("project=" in l for l in links)


# --- daily plan card ----------------------------------------------------------

def _store_plan(conn, day, items, summary="Rent first, then reading."):
    import json
    from todo import plan as planmod
    inner = json.dumps({"summary": summary, "items": items})
    planmod.generate_plan(conn, day, runner=lambda _: json.dumps({"is_error": False, "result": inner}))


def test_plan_card_on_task_list(client, conn):
    from datetime import date
    a = create_task(conn, title="Pay rent")
    b = create_task(conn, title="Read paper")
    _store_plan(conn, date.today(), [{"task_id": a.id, "reason": "Overdue by a week"},
                                     {"task_id": b.id, "reason": "Keeps the study plan on track"}])
    conn.execute("UPDATE tasks SET status='done' WHERE id=?", (b.id,))
    conn.commit()
    html = client.get("/todo/").get_data(as_text=True)
    card = html[html.index('class="card plan-card"'):]
    card = card[:card.index("</section>")]
    assert "Rent first, then reading." in card
    assert "Overdue by a week" in card and f'href="/todo/task/{a.id}"' in card
    assert card.index("Pay rent") < card.index("Read paper")
    assert 'class="plan-item done"' in card


def test_no_plan_card_without_plan_or_when_filtered(client, conn):
    from datetime import date
    assert "plan-card" not in client.get("/todo/").get_data(as_text=True)
    p = create_project(conn, "Home")
    t = create_task(conn, title="A", project_id=p.id)
    _store_plan(conn, date.today(), [{"task_id": t.id, "reason": "r"}])
    assert "plan-card" not in client.get(f"/todo/?project={p.id}").get_data(as_text=True)


def test_plan_card_on_calendar_day(client, conn):
    from datetime import date
    t = create_task(conn, title="Pay rent")
    _store_plan(conn, date(2026, 12, 10), [{"task_id": t.id, "reason": "r"}])
    assert "plan-card" in client.get("/todo/calendar?date=2026-12-10").get_data(as_text=True)
    assert "plan-card" not in client.get("/todo/calendar?date=2026-12-11").get_data(as_text=True)
