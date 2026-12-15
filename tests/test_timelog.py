"""Best-effort reporting of timer start/stop to the local timelog server."""

import json
import sqlite3
import threading
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from todo import timelog
from todo.db import init_db
from todo.tasks import create_project, create_task, mark_done
from todo.time_tracking import start_timer, stop_timer


class _Recorder(BaseHTTPRequestHandler):
    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        srv = self.server
        srv.requests.append({"path": self.path, "auth": self.headers.get("Authorization"),
                             "json": json.loads(body or b"null")})
        if srv.delay:
            time.sleep(srv.delay)
        self.send_response(srv.status)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(b'{"ok": true}')

    def log_message(self, *a):
        pass


@pytest.fixture
def server(monkeypatch, tmp_path):
    srv = HTTPServer(("127.0.0.1", 0), _Recorder)
    srv.requests, srv.status, srv.delay = [], 200, 0
    threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
    token = tmp_path / "api-token"
    token.write_text("  tok123\n")
    monkeypatch.setenv("TODO_TIMELOG_URL", f"http://127.0.0.1:{srv.server_port}/timelog/")
    monkeypatch.setenv("TODO_TIMELOG_TOKEN_FILE", str(token))
    yield srv
    srv.shutdown()
    srv.server_close()


def _conn():
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys = ON")
    init_db(c)
    return c


def _ms(iso: str) -> int:
    return int(datetime.fromisoformat(iso).replace(tzinfo=timezone.utc).timestamp() * 1000)


# --- module -------------------------------------------------------------------

def test_notify_start_posts_title_project_and_epoch_ms(server):
    timelog.notify_start("Read paper", "AI", "2026-11-24T10:00:00.500000")
    (req,) = server.requests
    assert req["path"] == "/timelog/api/timer/start"
    assert req["auth"] == "Bearer tok123"
    assert req["json"] == {"title": "Read paper", "project": "AI",
                           "start": _ms("2026-11-24T10:00:00.500000")}


def test_notify_stop_posts_end(server):
    timelog.notify_stop("2026-11-24 10:30:00")
    (req,) = server.requests
    assert req["path"] == "/timelog/api/timer/stop"
    assert req["json"] == {"end": _ms("2026-11-24 10:30:00")}


def test_disabled_by_empty_url(server, monkeypatch):
    monkeypatch.setenv("TODO_TIMELOG_URL", "")
    timelog.notify_start("x", None, "2026-11-24T10:00:00")
    assert server.requests == []


def test_disabled_without_token_file(server, monkeypatch, tmp_path):
    monkeypatch.setenv("TODO_TIMELOG_TOKEN_FILE", str(tmp_path / "missing"))
    timelog.notify_stop("2026-11-24T10:00:00")
    assert server.requests == []


def test_server_down_is_silent(monkeypatch, tmp_path, capsys):
    token = tmp_path / "t"
    token.write_text("tok")
    monkeypatch.setenv("TODO_TIMELOG_TOKEN_FILE", str(token))
    monkeypatch.setenv("TODO_TIMELOG_URL", "http://127.0.0.1:9/timelog")  # discard port: refused
    timelog.notify_start("x", None, "2026-11-24T10:00:00")
    timelog.notify_stop("2026-11-24T10:00:00")
    out = capsys.readouterr()
    assert out.out == "" and out.err == ""


def test_http_error_is_silent(server, capsys):
    server.status = 409
    timelog.notify_stop("2026-11-24T10:00:00")
    assert len(server.requests) == 1
    out = capsys.readouterr()
    assert out.out == "" and out.err == ""


def test_slow_server_times_out(server, monkeypatch):
    monkeypatch.setattr(timelog, "TIMEOUT_S", 0.2)
    server.delay = 0.6
    t0 = time.monotonic()
    timelog.notify_stop("2026-11-24T10:00:00")
    assert time.monotonic() - t0 < 0.5


def test_bad_timestamp_is_silent(server):
    timelog.notify_stop("not a time")
    assert server.requests == []


# --- hooks --------------------------------------------------------------------

def test_start_timer_reports_task_and_project(server):
    c = _conn()
    p = create_project(c, "AI")
    create_task(c, title="Read paper", project_id=p.id)
    start_timer(c, 1)
    started = c.execute("SELECT started_at FROM time_entries").fetchone()[0]
    (req,) = server.requests
    assert req["json"] == {"title": "Read paper", "project": "AI", "start": _ms(started)}


def test_start_timer_without_project_and_auto_stop_sends_only_start(server):
    c = _conn()
    create_task(c, title="A")
    create_task(c, title="B")
    start_timer(c, 1)
    start_timer(c, 2)  # auto-stops A; timelog's start handles that itself
    assert [r["path"] for r in server.requests] == ["/timelog/api/timer/start"] * 2
    assert server.requests[1]["json"]["project"] is None


def test_stop_timer_reports_same_stop_time(server):
    c = _conn()
    create_task(c, title="A")
    start_timer(c, 1)
    stop_timer(c)
    stopped = c.execute("SELECT stopped_at FROM time_entries").fetchone()[0]
    assert server.requests[-1] == {"path": "/timelog/api/timer/stop", "auth": "Bearer tok123",
                                   "json": {"end": _ms(stopped)}}


def test_completing_running_recurrent_task_reports_stop(server):
    c = _conn()
    create_task(c, title="Daily", recur_pattern="daily")
    start_timer(c, 1)
    mark_done(c, 1)
    assert server.requests[-1]["path"] == "/timelog/api/timer/stop"


def test_completing_recurrent_task_without_running_timer_sends_nothing(server):
    c = _conn()
    create_task(c, title="Daily", recur_pattern="daily")
    mark_done(c, 1)
    assert server.requests == []


def test_timer_still_works_when_timelog_is_down(monkeypatch, tmp_path):
    token = tmp_path / "t"
    token.write_text("tok")
    monkeypatch.setenv("TODO_TIMELOG_TOKEN_FILE", str(token))
    monkeypatch.setenv("TODO_TIMELOG_URL", "http://127.0.0.1:9/timelog")
    c = _conn()
    create_task(c, title="A")
    start_timer(c, 1)
    task_id, _ = stop_timer(c)
    assert task_id == 1


def test_off_by_default_without_configuration(server, monkeypatch):
    monkeypatch.delenv("TODO_TIMELOG_URL", raising=False)
    timelog.notify_stop("2026-11-24T10:00:00")
    assert server.requests == []


def test_token_file_is_required(server, monkeypatch):
    monkeypatch.delenv("TODO_TIMELOG_TOKEN_FILE", raising=False)
    timelog.notify_stop("2026-11-24T10:00:00")
    assert server.requests == []
