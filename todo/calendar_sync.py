import os
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

from .models import Task
from .recurrence import pattern_to_rrule
from .tasks import update_task

SCOPES = ["https://www.googleapis.com/auth/calendar"]


def credentials_dir() -> Path:
    """Where oauth_client.json and token.json live: TODO_GCAL_CREDENTIALS_DIR,
    else $XDG_CONFIG_HOME/my-todo/credentials (default ~/.config/...)."""
    if os.environ.get("TODO_GCAL_CREDENTIALS_DIR"):
        return Path(os.environ["TODO_GCAL_CREDENTIALS_DIR"]).expanduser()
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "my-todo" / "credentials"


def _get_service():
    try:
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials
        from google_auth_oauthlib.flow import InstalledAppFlow
        from googleapiclient.discovery import build
    except ImportError as e:
        raise RuntimeError(
            "Google Calendar libraries not installed. Run: pip install google-api-python-client google-auth-oauthlib"
        ) from e

    creds_dir = credentials_dir()
    client_file, token_file = creds_dir / "oauth_client.json", creds_dir / "token.json"
    if not client_file.exists():
        raise RuntimeError(
            f"OAuth client file not found at {client_file}.\n"
            "Download it from Google Cloud Console → APIs & Services → Credentials."
        )

    creds: Optional[Credentials] = None
    if token_file.exists():
        creds = Credentials.from_authorized_user_file(str(token_file), SCOPES)

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            flow = InstalledAppFlow.from_client_secrets_file(str(client_file), SCOPES)
            creds = flow.run_local_server(port=0)
        token_file.write_text(creds.to_json())
        token_file.chmod(0o600)

    return build("calendar", "v3", credentials=creds)


def _parse_datetime(dt_str: str) -> datetime:
    """Parse 'YYYY-MM-DD HH:MM' or ISO8601."""
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M"):
        try:
            return datetime.strptime(dt_str, fmt)
        except ValueError:
            continue
    raise ValueError(f"Cannot parse datetime: {dt_str!r}. Use 'YYYY-MM-DD HH:MM'.")


def create_calendar_event(
    conn: sqlite3.Connection,
    task: Task,
    datetime_str: str,
    recur: bool = False,
) -> tuple[str, str]:
    """
    Create a Google Calendar event for the task.
    Returns (event_id, html_link).
    """
    service = _get_service()
    dt = _parse_datetime(datetime_str)
    dt_end = dt + timedelta(minutes=30)

    # Format as RFC3339
    start_iso = dt.strftime("%Y-%m-%dT%H:%M:%S")
    end_iso = dt_end.strftime("%Y-%m-%dT%H:%M:%S")

    body = {
        "summary": task.title,
        "description": task.notes or "",
        "start": {"dateTime": start_iso, "timeZone": "UTC"},
        "end": {"dateTime": end_iso, "timeZone": "UTC"},
        "reminders": {"useDefault": True},
    }

    if recur and task.recur_pattern:
        body["recurrence"] = [pattern_to_rrule(task.recur_pattern)]

    result = service.events().insert(calendarId="primary", body=body).execute()
    event_id = result["id"]
    link = result.get("htmlLink", "")

    update_task(conn, task.id, gcal_event_id=event_id)
    return event_id, link
