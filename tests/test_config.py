"""Personal settings come from a git-ignored config file, never the repo."""

import os
import sqlite3

import pytest
from click.testing import CliRunner

from todo import config
from todo.cli import cli


def test_load_config_parses_env_file(tmp_path):
    f = tmp_path / "config.env"
    f.write_text('# comment\n\nTODO_WEB_ALLOWED_EMAIL=me@example.com\nexport TODO_DB="~/x.db"\n'
                 "TELEGRAM_CHAT_ID = '42'\nnot a setting\n")
    assert config.load_config(f) == {
        "TODO_WEB_ALLOWED_EMAIL": "me@example.com", "TODO_DB": "~/x.db", "TELEGRAM_CHAT_ID": "42"}


def test_missing_file_is_empty(tmp_path):
    assert config.load_config(tmp_path / "nope.env") == {}


def test_apply_config_never_overrides_real_environment(tmp_path, monkeypatch):
    f = tmp_path / "config.env"
    f.write_text("TODO_A=from_file\nTODO_B=from_file\n")
    monkeypatch.setenv("TODO_CONFIG", str(f))
    monkeypatch.setenv("TODO_A", "from_env")
    monkeypatch.delenv("TODO_B", raising=False)
    config.apply_config()
    assert os.environ["TODO_A"] == "from_env" and os.environ["TODO_B"] == "from_file"
    monkeypatch.delenv("TODO_B")


def test_default_path_follows_xdg(monkeypatch, tmp_path):
    monkeypatch.delenv("TODO_CONFIG", raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    assert config.config_path() == tmp_path / "my-todo" / "config.env"


def test_todo_db_overrides_database_path(tmp_path, monkeypatch):
    from todo.db import get_connection
    target = tmp_path / "sub" / "alt.db"
    monkeypatch.setenv("TODO_DB", str(target))
    get_connection().close()
    assert target.exists()


def test_cli_reads_database_path_from_config_file(tmp_path, monkeypatch):
    db = tmp_path / "from-config.db"
    f = tmp_path / "config.env"
    f.write_text(f"TODO_DB={db}\n")
    monkeypatch.setenv("TODO_CONFIG", str(f))
    monkeypatch.delenv("TODO_DB", raising=False)
    r = CliRunner().invoke(cli, ["add", "From config"])
    assert r.exit_code == 0, r.output
    c = sqlite3.connect(db)
    assert c.execute("SELECT title FROM tasks").fetchone()[0] == "From config"
    monkeypatch.delenv("TODO_DB", raising=False)


# --- web: auth required off localhost, token from a file ---------------------

class _FakeApp:
    def __init__(self, seen):
        self.seen = seen

    def run(self, host, port, **kw):
        self.seen.update(host=host, port=port)


@pytest.fixture
def fake_web(monkeypatch):
    import todo.web as web
    seen = {}

    def fake_create_app(db_path=None, allowed_email="", api_token=""):
        seen.update(allowed_email=allowed_email, api_token=api_token)
        return _FakeApp(seen)

    monkeypatch.setattr(web, "create_app", fake_create_app)
    return seen


def test_web_refuses_public_bind_without_auth(fake_web):
    r = CliRunner().invoke(cli, ["web", "--host", "0.0.0.0"])
    assert r.exit_code != 0 and "allowed-email" in r.output
    assert "host" not in fake_web


def test_web_allows_public_bind_with_auth(fake_web):
    r = CliRunner().invoke(cli, ["web", "--host", "0.0.0.0", "--allowed-email", "me@example.com"])
    assert r.exit_code == 0, r.output
    assert fake_web["host"] == "0.0.0.0"


def test_web_reads_api_token_file(fake_web, tmp_path, monkeypatch):
    tok = tmp_path / "token"
    tok.write_text("  s3cret\n")
    monkeypatch.setenv("TODO_WEB_API_TOKEN_FILE", str(tok))
    r = CliRunner().invoke(cli, ["web"])
    assert r.exit_code == 0, r.output
    assert fake_web["api_token"] == "s3cret"


def test_web_app_uses_todo_db(tmp_path, monkeypatch):
    from todo.web import create_app
    target = tmp_path / "web.db"
    monkeypatch.setenv("TODO_DB", str(target))
    app = create_app()
    assert app.config["DB_PATH"] == target and target.exists()
