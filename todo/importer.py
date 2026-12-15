"""Bulk import of tasks from JSON, CSV or plain indented lines.

Rows are upserted by ``external_id``: a row whose external_id matches an
existing task updates it (only the fields the row provides), anything
else creates a task. Every row is validated before anything is written,
so an import either applies completely or not at all.

Row fields (JSON keys / CSV headers, case-insensitive):
    title (required), project, priority (1|2|3|high|normal|low),
    due (YYYY-MM-DD), notes, url, type, minutes, external_id,
    parent (external_id of the parent, or "#<task id>"),
    status (pending|done) or done (true/false)
"""

from __future__ import annotations

import csv
import io
import json
import re
import sqlite3
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Optional
from urllib.parse import urlsplit

from .models import Task
from .tasks import (
    create_project, create_task, get_project_by_name, get_task,
    get_task_by_external_id, mark_done, mark_undone, update_task,
)

_ALIASES = {
    "due_date": "due", "task_type": "type", "kind": "type",
    "est_minutes": "minutes", "mins": "minutes", "link": "url",
    "parent_external_id": "parent", "ext_id": "external_id",
}
_PRIORITY_WORDS = {"high": 1, "normal": 2, "medium": 2, "low": 3}
_TRUE = {"1", "true", "yes", "y", "x", "done"}
_FALSE = {"0", "false", "no", "n", "", "pending"}


class ImportFailed(Exception):
    """Raised with ``errors``: a list of {"row": n (1-based), "error": str}."""

    def __init__(self, errors: list[dict]):
        self.errors = errors
        super().__init__("; ".join(f"row {e['row']}: {e['error']}" for e in errors))


@dataclass
class ImportResult:
    created: int = 0
    updated: int = 0
    unchanged: int = 0
    items: list[dict] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {"created": self.created, "updated": self.updated,
                "unchanged": self.unchanged, "items": self.items}


# ---------------------------------------------------------------------------
# Parsing
# ---------------------------------------------------------------------------

def parse_import(text: str) -> list[dict]:
    """Detect the format and return raw row dicts (not yet validated)."""
    stripped = text.strip()
    if not stripped:
        return []
    if stripped[0] in "[{":
        try:
            data = json.loads(stripped)
        except json.JSONDecodeError as e:
            raise ImportFailed([{"row": 0, "error": f"invalid JSON: {e}"}])
        if isinstance(data, dict):
            data = data.get("tasks", [data] if "title" in data else None)
        if not isinstance(data, list) or not all(isinstance(r, dict) for r in data):
            raise ImportFailed([{"row": 0, "error": "JSON must be a list of task objects "
                                                     "or {\"tasks\": [...]}"}])
        return data
    first = stripped.splitlines()[0]
    if "," in first and "title" in [h.strip().lower() for h in first.split(",")]:
        return list(csv.DictReader(io.StringIO(stripped)))
    return _parse_lines(text)


def _parse_lines(text: str) -> list[dict]:
    """One title per line; deeper indentation makes a sub-task of the
    nearest shallower line above. Blank lines and '#' comments are skipped,
    and a leading '-', '*' or '- [ ]' bullet is dropped."""
    rows: list[dict] = []
    stack: list[tuple[int, int]] = []  # (indent, row index)
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        indent = len(line.expandtabs(4)) - len(line.expandtabs(4).lstrip())
        title = re.sub(r"^([-*+]\s+)?(\[[ xX]\]\s+)?", "", line.strip())
        while stack and stack[-1][0] >= indent:
            stack.pop()
        row: dict[str, Any] = {"title": title}
        if stack:
            row["_parent_index"] = stack[-1][1]
        rows.append(row)
        stack.append((indent, len(rows) - 1))
    return rows


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

def _str(v: Any) -> Optional[str]:
    if v is None:
        return None
    s = str(v).strip()
    return s or None


def normalise_fields(raw: dict, require_title: bool = True) -> tuple[dict, list[str]]:
    """Map aliases, coerce types. Returns (row, errors). Keys only appear
    in ``row`` when the input provided a non-empty value."""
    src = {}
    for k, v in raw.items():
        if k is None:
            continue
        key = k.strip().lower()
        src[_ALIASES.get(key, key)] = v
    row: dict[str, Any] = {}
    errs: list[str] = []

    title = _str(src.get("title"))
    if title:
        row["title"] = title
    elif require_title or "title" in src:
        errs.append("title is required")

    if (p := _str(src.get("project"))):
        row["project"] = p
    if (n := src.get("notes")) is not None and str(n).strip():
        row["notes"] = str(n).strip()
    if (ext := _str(src.get("external_id"))):
        row["external_id"] = ext
    if (par := _str(src.get("parent"))):
        row["parent"] = par
    if "_parent_index" in raw:
        row["_parent_index"] = raw["_parent_index"]

    if (pr := _str(src.get("priority"))):
        val = _PRIORITY_WORDS.get(pr.lower(), pr)
        try:
            val = int(val)
        except ValueError:
            val = None
        if val not in (1, 2, 3):
            errs.append(f"priority must be 1, 2, 3, high, normal or low (got {pr!r})")
        row["priority"] = val

    if (due := _str(src.get("due"))):
        try:
            row["due_date"] = date.fromisoformat(due).isoformat()
        except ValueError:
            errs.append(f"due must be YYYY-MM-DD (got {due!r})")

    if (url := _str(src.get("url"))):
        parts = urlsplit(url)
        if parts.scheme not in ("http", "https") or not parts.netloc:
            errs.append(f"url must start with http:// or https:// (got {url!r})")
        row["url"] = url

    if (kind := _str(src.get("type"))):
        if len(kind) > 30:
            errs.append("type is too long")
        row["task_type"] = kind.lower()

    if (mins := _str(src.get("minutes"))):
        try:
            m = int(float(mins))
            if not 0 < m <= 1440:
                raise ValueError
            row["est_minutes"] = m
        except ValueError:
            errs.append(f"minutes must be a whole number 1-1440 (got {mins!r})")

    status = src.get("status")
    if status is None and "done" in src:
        d = src["done"]
        status = "done" if (d is True or str(d).strip().lower() in _TRUE) else (
            "pending" if (d is False or d is None or str(d).strip().lower() in _FALSE) else d)
    if (st := _str(status)):
        if st.lower() not in ("pending", "done"):
            errs.append(f"status must be pending or done (got {st!r})")
        row["status"] = st.lower()
    return row, errs


def resolve_parent(conn: sqlite3.Connection, ref: str, batch: dict[str, int]) -> Optional[tuple]:
    """('batch', row index) | ('task', id) | None if unknown."""
    if ref in batch:
        return ("batch", batch[ref])
    if re.fullmatch(r"#\d+", ref):
        t = get_task(conn, int(ref[1:]))
        return ("task", t.id) if t else None
    t = get_task_by_external_id(conn, ref)
    return ("task", t.id) if t else None


def _validate(conn: sqlite3.Connection, raw_rows: list[dict]) -> list[dict]:
    errors: list[dict] = []
    rows: list[dict] = []
    batch_ext: dict[str, int] = {}
    for i, raw in enumerate(raw_rows):
        if not isinstance(raw, dict):
            errors.append({"row": i + 1, "error": "row must be an object"})
            rows.append({})
            continue
        row, errs = normalise_fields(raw)
        ext = row.get("external_id")
        if ext:
            if ext in batch_ext:
                errs.append(f"external_id {ext!r} repeats row {batch_ext[ext] + 1}")
            else:
                batch_ext[ext] = i
        rows.append(row)
        errors.extend({"row": i + 1, "error": e} for e in errs)

    for i, row in enumerate(rows):
        if "_parent_index" in row:
            row["_parent"] = ("batch", row.pop("_parent_index"))
        elif (ref := row.get("parent")):
            target = resolve_parent(conn, ref, batch_ext)
            if target is None:
                errors.append({"row": i + 1, "error": f"parent {ref!r} not found"})
            elif target == ("batch", i):
                errors.append({"row": i + 1, "error": "task cannot be its own parent"})
            else:
                row["_parent"] = target

    # Reject cycles that only exist through parents set within this batch.
    for i in range(len(rows)):
        seen, cur = {i}, rows[i].get("_parent")
        while cur and cur[0] == "batch":
            if cur[1] in seen:
                errors.append({"row": i + 1, "error": "parent chain forms a cycle"})
                break
            seen.add(cur[1])
            cur = rows[cur[1]].get("_parent")

    if errors:
        errors.sort(key=lambda e: e["row"])
        raise ImportFailed(errors)
    return rows


# ---------------------------------------------------------------------------
# Applying
# ---------------------------------------------------------------------------

_FIELDS = ("title", "notes", "priority", "due_date", "url", "task_type", "est_minutes")


def _project_id(conn: sqlite3.Connection, name: Optional[str], cache: dict) -> Optional[int]:
    if not name:
        return None
    if name not in cache:
        p = get_project_by_name(conn, name) or create_project(conn, name)
        cache[name] = p.id
    return cache[name]


def apply_import(conn: sqlite3.Connection, raw_rows: list[dict],
                 default_project: Optional[str] = None) -> ImportResult:
    rows = _validate(conn, raw_rows)
    result = ImportResult()
    projects: dict[str, int] = {}
    ids: list[int] = []
    existing: list[Optional[Task]] = []

    # Pass 1: create or update every row (parents wired in pass 2).
    for i, row in enumerate(rows):
        pid = _project_id(conn, row.get("project") or default_project, projects)
        task = get_task_by_external_id(conn, row["external_id"]) if row.get("external_id") else None
        existing.append(task)
        if task is None:
            task = create_task(
                conn, title=row["title"], project_id=pid,
                notes=row.get("notes"), priority=row.get("priority", 2),
                due_date=row.get("due_date"), url=row.get("url"),
                task_type=row.get("task_type"), est_minutes=row.get("est_minutes"),
                external_id=row.get("external_id"),
            )
            action = "created"
        else:
            changes = {f: row[f] for f in _FIELDS if f in row and getattr(task, f) != row[f]}
            if row.get("project") and pid != task.project_id:
                changes["project_id"] = pid
            if changes:
                update_task(conn, task.id, **changes)
            action = "updated" if changes else "unchanged"
        ids.append(task.id)
        result.items.append({"row": i + 1, "id": task.id,
                             "external_id": row.get("external_id"), "action": action})

    # Pass 2: parents (sub-tasks without a project inherit the parent's) and status.
    for i, row in enumerate(rows):
        item = result.items[i]
        task = get_task(conn, ids[i])
        changed = False
        if (target := row.get("_parent")):
            parent_id = ids[target[1]] if target[0] == "batch" else target[1]
            if task.parent_id != parent_id:
                update_task(conn, task.id, parent_id=parent_id)
                changed = True
            parent = get_task(conn, parent_id)
            if task.project_id is None and parent.project_id is not None:
                update_task(conn, task.id, project_id=parent.project_id)
        if (status := row.get("status")) and status != task.status:
            (mark_done if status == "done" else mark_undone)(conn, task.id)
            changed = True
        if changed and item["action"] == "unchanged":
            item["action"] = "updated"

    for item in result.items:
        setattr(result, item["action"], getattr(result, item["action"]) + 1)
    return result


def run_import(conn: sqlite3.Connection, text: str,
               default_project: Optional[str] = None) -> ImportResult:
    """Parse ``text`` (JSON, CSV or lines) and apply it."""
    return apply_import(conn, parse_import(text), default_project=default_project)
