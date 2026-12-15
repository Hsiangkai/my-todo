"""Google Calendar OAuth files live in the user's config directory, not the repo."""

from todo import calendar_sync


def test_credentials_dir_defaults_to_config_dir(monkeypatch, tmp_path):
    monkeypatch.delenv("TODO_GCAL_CREDENTIALS_DIR", raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    assert calendar_sync.credentials_dir() == tmp_path / "my-todo" / "credentials"


def test_credentials_dir_override(monkeypatch, tmp_path):
    monkeypatch.setenv("TODO_GCAL_CREDENTIALS_DIR", str(tmp_path / "creds"))
    assert calendar_sync.credentials_dir() == tmp_path / "creds"
