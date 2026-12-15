"""Personal settings from a git-ignored config file.

Settings are environment variables (TODO_DB, TODO_WEB_ALLOWED_EMAIL,
TODO_WEB_API_TOKEN_FILE, TELEGRAM_BOT_TOKEN, ...). Besides the real
environment they can live in ``$XDG_CONFIG_HOME/my-todo/config.env``
(default ``~/.config/my-todo/config.env``; override with TODO_CONFIG), one
``KEY=value`` per line. Real environment variables always win.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Optional

_LINE = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*?)\s*$")


def config_path() -> Path:
    if os.environ.get("TODO_CONFIG"):
        return Path(os.environ["TODO_CONFIG"]).expanduser()
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "my-todo" / "config.env"


def load_config(path: Optional[Path] = None) -> dict[str, str]:
    path = path or config_path()
    try:
        text = path.read_text()
    except OSError:
        return {}
    out: dict[str, str] = {}
    for line in text.splitlines():
        if line.lstrip().startswith("#"):
            continue
        m = _LINE.match(line)
        if not m:
            continue
        value = m.group(2)
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        out[m.group(1)] = value
    return out


def apply_config() -> None:
    """Copy config-file settings into os.environ without overriding real env vars."""
    for key, value in load_config().items():
        os.environ.setdefault(key, value)
