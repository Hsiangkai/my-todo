"""Tests for Telegram focus-list sender."""

import json
import sqlite3
from datetime import date
from io import BytesIO
from unittest.mock import MagicMock, patch

import pytest

from todo.db import init_db
from todo.tasks import create_task, toggle_focus
from todo.telegram import format_focus_message, send_focus_list, send_message


def _make_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    init_db(conn)
    return conn


# ---------------------------------------------------------------------------
# format_focus_message
# ---------------------------------------------------------------------------

def test_format_focus_message_no_tasks():
    msg = format_focus_message([], {})
    assert "no focused tasks" in msg.lower()


def test_format_focus_message_contains_task_title():
    conn = _make_conn()
    t = create_task(conn, title="Write report")
    toggle_focus(conn, t.id)
    from todo.tasks import list_tasks
    tasks = list_tasks(conn, focused=True)
    msg = format_focus_message(tasks, {})
    assert "Write report" in msg


def test_format_focus_message_shows_priority_high():
    conn = _make_conn()
    t = create_task(conn, title="Urgent thing", priority=1)
    toggle_focus(conn, t.id)
    from todo.tasks import list_tasks
    tasks = list_tasks(conn, focused=True)
    msg = format_focus_message(tasks, {})
    assert "high" in msg.lower()


def test_format_focus_message_shows_due_date():
    conn = _make_conn()
    t = create_task(conn, title="Deadline task", due_date="2026-05-01")
    toggle_focus(conn, t.id)
    from todo.tasks import list_tasks
    tasks = list_tasks(conn, focused=True)
    msg = format_focus_message(tasks, {})
    assert "2026-05-01" in msg


def test_format_focus_message_shows_project():
    conn = _make_conn()
    from todo.tasks import create_project
    proj = create_project(conn, "Work")
    t = create_task(conn, title="Meeting prep", project_id=proj.id)
    toggle_focus(conn, t.id)
    from todo.tasks import list_tasks
    tasks = list_tasks(conn, focused=True)
    pmap = {proj.id: proj.name}
    msg = format_focus_message(tasks, pmap)
    assert "Work" in msg


def test_format_focus_message_multiple_tasks():
    conn = _make_conn()
    t1 = create_task(conn, title="Alpha")
    t2 = create_task(conn, title="Beta")
    toggle_focus(conn, t1.id)
    toggle_focus(conn, t2.id)
    from todo.tasks import list_tasks
    tasks = list_tasks(conn, focused=True)
    msg = format_focus_message(tasks, {})
    assert "Alpha" in msg
    assert "Beta" in msg


# ---------------------------------------------------------------------------
# send_message
# ---------------------------------------------------------------------------

def _mock_response(status=200, body=b'{"ok":true}'):
    resp = MagicMock()
    resp.read.return_value = body
    resp.status = status
    resp.__enter__ = lambda s: s
    resp.__exit__ = MagicMock(return_value=False)
    return resp


def test_send_message_posts_correct_url():
    with patch("urllib.request.urlopen") as mock_open:
        mock_open.return_value = _mock_response()
        send_message("mytoken", "12345", "hello")
        req = mock_open.call_args[0][0]
        assert "api.telegram.org" in req.full_url
        assert "mytoken" in req.full_url
        assert "sendMessage" in req.full_url


def test_send_message_posts_correct_payload():
    with patch("urllib.request.urlopen") as mock_open:
        mock_open.return_value = _mock_response()
        send_message("mytoken", "12345", "hello world")
        req = mock_open.call_args[0][0]
        payload = json.loads(req.data)
        assert payload["chat_id"] == "12345"
        assert payload["text"] == "hello world"


def test_send_message_raises_on_api_error():
    with patch("urllib.request.urlopen") as mock_open:
        mock_open.return_value = _mock_response(body=b'{"ok":false,"description":"Bad Request"}')
        with pytest.raises(RuntimeError, match="Bad Request"):
            send_message("mytoken", "12345", "hello")


# ---------------------------------------------------------------------------
# send_focus_list
# ---------------------------------------------------------------------------

def test_send_focus_list_uses_env_vars():
    conn = _make_conn()
    create_task(conn, title="Focus me")
    toggle_focus(conn, 1)

    with patch("todo.telegram.send_message") as mock_send, \
         patch.dict("os.environ", {"TELEGRAM_BOT_TOKEN": "tok", "TELEGRAM_CHAT_ID": "cid"}):
        send_focus_list(conn)
        mock_send.assert_called_once()
        args = mock_send.call_args[0]
        assert args[0] == "tok"
        assert args[1] == "cid"


def test_send_focus_list_raises_when_token_missing():
    conn = _make_conn()
    env = {"TELEGRAM_BOT_TOKEN": "", "TELEGRAM_CHAT_ID": "cid"}
    with patch.dict("os.environ", env, clear=False):
        import os
        os.environ.pop("TELEGRAM_BOT_TOKEN", None)
        with pytest.raises(RuntimeError, match="TELEGRAM_BOT_TOKEN"):
            send_focus_list(conn)


def test_send_focus_list_raises_when_chat_id_missing():
    conn = _make_conn()
    env = {"TELEGRAM_BOT_TOKEN": "tok"}
    with patch.dict("os.environ", env, clear=False):
        import os
        os.environ.pop("TELEGRAM_CHAT_ID", None)
        with pytest.raises(RuntimeError, match="TELEGRAM_CHAT_ID"):
            send_focus_list(conn)
