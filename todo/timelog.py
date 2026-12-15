"""Optional, best-effort reporting of timer start/stop to an external time
tracker over HTTP, so another app can record the same sessions.

Off unless both are configured (environment or config.env):
    TODO_TIMELOG_URL         base URL, e.g. http://127.0.0.1:9000/timelog
    TODO_TIMELOG_TOKEN_FILE  file holding the bearer token

Requests: POST {url}/api/timer/start {"title", "project", "start": epoch ms}
and POST {url}/api/timer/stop {"end": epoch ms}.

Never raises and never prints (stdout output would garble the Textual
TUIs); failures are logged at WARNING on this module's logger, which has
a NullHandler so nothing reaches stderr unless the app configures logging.
"""

from __future__ import annotations

import json
import logging
import os
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

log = logging.getLogger(__name__)
log.addHandler(logging.NullHandler())

TIMEOUT_S = 2.0


def _config() -> Optional[tuple[str, str]]:
    url = os.environ.get("TODO_TIMELOG_URL", "").strip().rstrip("/")
    token_path = os.environ.get("TODO_TIMELOG_TOKEN_FILE", "").strip()
    if not url or not token_path:
        return None
    token_file = Path(token_path).expanduser()
    try:
        token = token_file.read_text().strip()
    except OSError:
        return None
    return (url, token) if token else None


def _epoch_ms(iso_utc: str) -> int:
    """my-todo stores naive UTC ISO strings."""
    return int(datetime.fromisoformat(iso_utc).replace(tzinfo=timezone.utc).timestamp() * 1000)


def _post(path: str, body: dict) -> None:
    cfg = _config()
    if cfg is None:
        return
    url, token = cfg
    req = urllib.request.Request(
        url + path,
        data=json.dumps(body).encode(),
        method="POST",
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}"},
    )
    with urllib.request.urlopen(req, timeout=TIMEOUT_S) as resp:
        resp.read()


def notify_start(title: str, project: Optional[str], started_at: str) -> None:
    """Report a timer start; timelog stops whatever it had running."""
    try:
        _post("/api/timer/start",
              {"title": title, "project": project, "start": _epoch_ms(started_at)})
    except Exception as e:  # best effort: never break the timer
        log.warning("timelog start failed: %s", e)


def notify_stop(stopped_at: str) -> None:
    """Report a timer stop; timelog only stops a session my-todo started."""
    try:
        _post("/api/timer/stop", {"end": _epoch_ms(stopped_at)})
    except Exception as e:
        log.warning("timelog stop failed: %s", e)
