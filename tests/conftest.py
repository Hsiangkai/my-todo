import pytest


@pytest.fixture(autouse=True)
def _isolate_from_personal_setup(monkeypatch, tmp_path):
    """Tests never read the user's config file or reach their real services."""
    monkeypatch.setenv("TODO_CONFIG", str(tmp_path / "no-config.env"))
    for var in ("TODO_DB", "TODO_WEB_ALLOWED_EMAIL", "TODO_WEB_API_TOKEN", "TODO_WEB_API_TOKEN_FILE",
                "TODO_TIMELOG_TOKEN_FILE", "TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("TODO_TIMELOG_URL", "")
