"""Send the focus list to a Telegram chat via Bot API.

Required environment variables:
    TELEGRAM_BOT_TOKEN   — bot token from @BotFather
    TELEGRAM_CHAT_ID     — numeric chat / user ID
"""

import json
import os
import sqlite3
import urllib.request
from datetime import date
from typing import Optional

from .models import Task
from .tasks import list_projects, list_tasks

_API_BASE = "https://api.telegram.org/bot{token}/sendMessage"

_PRI_LABEL = {1: "high", 2: "normal", 3: "low"}


def format_focus_message(tasks: list[Task], pmap: dict[int, str]) -> str:
    """Return a plain-text message body for the focus list."""
    today = date.today().strftime("%a, %b %-d")
    header = f"Focus List \u2014 {today}"

    if not tasks:
        return f"{header}\n\nNo focused tasks."

    lines = [header, ""]
    for task in tasks:
        pri = _PRI_LABEL.get(task.priority, "normal")

        due_str = ""
        if task.recur_pattern:
            d = task.period_end or ""
            if d:
                label = "OVERDUE" if date.fromisoformat(d) < date.today() else ""
                due_str = f" \u2014 due {d}" + (f" [{label}]" if label else "")
        elif task.due_date:
            label = "OVERDUE" if date.fromisoformat(task.due_date) < date.today() else ""
            due_str = f" \u2014 due {task.due_date}" + (f" [{label}]" if label else "")

        proj_str = ""
        if task.project_id and task.project_id in pmap:
            proj_str = f" ({pmap[task.project_id]})"

        recur_str = f" [{task.recur_pattern}]" if task.recur_pattern else ""

        lines.append(f"\u2022 [{pri}] {task.title}{proj_str}{recur_str}{due_str}")

    return "\n".join(lines)


def send_message(token: str, chat_id: str, text: str) -> None:
    """POST a message to the Telegram Bot API."""
    url = _API_BASE.format(token=token)
    payload = json.dumps({"chat_id": chat_id, "text": text}).encode()
    req = urllib.request.Request(
        url,
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req) as resp:
        body = json.loads(resp.read())
    if not body.get("ok"):
        raise RuntimeError(body.get("description", "Telegram API error"))


def send_focus_list(conn: sqlite3.Connection) -> None:
    """Fetch focused pending tasks and send them to the configured Telegram chat."""
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "")
    if not token:
        raise RuntimeError("TELEGRAM_BOT_TOKEN environment variable is not set")
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "")
    if not chat_id:
        raise RuntimeError("TELEGRAM_CHAT_ID environment variable is not set")

    tasks = list_tasks(conn, status="pending", parent_id=-1, focused=True)
    pmap = {p.id: p.name for p in list_projects(conn)}
    text = format_focus_message(tasks, pmap)
    send_message(token, chat_id, text)
