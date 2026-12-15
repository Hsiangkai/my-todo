"""JSON API for agents, mounted at /todo/api.

Authenticated by ``Authorization: Bearer <api_token>`` (checked in the
app's before_request hook); disabled entirely when no token is set.
Timestamps (created_at, updated_at, updated_since) are UTC.
"""

from __future__ import annotations

import sqlite3
from typing import Optional

from flask import Blueprint, abort, jsonify, request
from werkzeug.exceptions import HTTPException

from ..importer import ImportFailed, apply_import, normalise_fields, parse_import, resolve_parent
from ..models import Task
from ..tasks import (
    clear_task_fields, create_project, delete_task, get_project_by_name, get_task,
    get_task_by_external_id, list_projects, mark_done, mark_undone, search_tasks, toggle_focus,
    update_task, _row_to_task,
)

api = Blueprint("api", __name__, url_prefix="/todo/api")

# PATCH body key -> column, for keys that may be set to null to clear them.
_CLEARABLE = {
    "notes": "notes", "due": "due_date", "url": "url", "type": "task_type",
    "minutes": "est_minutes", "external_id": "external_id",
    "project": "project_id", "parent": "parent_id",
}
_PATCH_KEYS = set(_CLEARABLE) | {"title", "priority", "status", "done", "focused"}
_ALIASES = {"due_date": "due", "task_type": "type", "est_minutes": "minutes"}


def _db() -> sqlite3.Connection:
    from . import get_db
    return get_db()


@api.errorhandler(HTTPException)
def _json_error(e: HTTPException):
    return jsonify({"error": e.description}), e.code


def _error(code: int, message: str, errors: Optional[list] = None):
    body = {"error": message}
    if errors is not None:
        body["errors"] = errors
    return jsonify(body), code


def task_json(conn: sqlite3.Connection, t: Task) -> dict:
    project = None
    if t.project_id is not None:
        row = conn.execute("SELECT name FROM projects WHERE id = ?", (t.project_id,)).fetchone()
        project = row["name"] if row else None
    parent_ext = None
    if t.parent_id is not None:
        parent = get_task(conn, t.parent_id)
        parent_ext = parent.external_id if parent else None
    done, total = conn.execute(
        "SELECT COALESCE(SUM(status = 'done'), 0), COUNT(*) FROM tasks WHERE parent_id = ?",
        (t.id,)).fetchone()
    return {
        "id": t.id, "external_id": t.external_id, "title": t.title, "notes": t.notes,
        "status": t.status, "priority": t.priority, "due": t.due_date, "url": t.url,
        "type": t.task_type, "minutes": t.est_minutes, "project": project,
        "project_id": t.project_id, "parent_id": t.parent_id,
        "parent_external_id": parent_ext, "focused": t.focused,
        "recur": t.recur_pattern, "period_start": t.period_start, "period_end": t.period_end,
        "subtasks": {"done": done, "total": total},
        "created_at": t.created_at, "updated_at": t.updated_at, "completed_at": t.completed_at,
    }


def _task_or_404(task_id: int) -> Task:
    t = get_task(_db(), task_id)
    if t is None:
        abort(404, f"task {task_id} not found")
    return t


def _ext_or_404(external_id: str) -> Task:
    t = get_task_by_external_id(_db(), external_id)
    if t is None:
        abort(404, f"no task with external_id {external_id!r}")
    return t


# ---------------------------------------------------------------------------
# Read
# ---------------------------------------------------------------------------

@api.get("/tasks")
def list_tasks_json():
    conn = _db()
    sql, params = "SELECT * FROM tasks WHERE 1=1", []
    if (status := request.args.get("status")):
        if status not in ("pending", "done"):
            abort(400, "status must be pending or done")
        sql += " AND status = ?"
        params.append(status)
    if (ext := request.args.get("external_id")):
        sql += " AND external_id = ?"
        params.append(ext)
    if (proj := request.args.get("project")):
        p = get_project_by_name(conn, proj)
        if p is None:
            return jsonify({"tasks": []})
        sql += " AND project_id = ?"
        params.append(p.id)
    if (parent := request.args.get("parent_id")):
        sql += " AND parent_id = ?"
        params.append(parent)
    if (q := (request.args.get("q") or "").strip()):
        ids = [t.id for t in search_tasks(conn, q)] or [-1]
        sql += f" AND id IN ({','.join('?' * len(ids))})"
        params += ids
    if (since := request.args.get("updated_since")):
        sql += " AND datetime(updated_at) >= datetime(?)"
        params.append(since)
    sql += " ORDER BY id"
    rows = conn.execute(sql, params).fetchall()
    return jsonify({"tasks": [task_json(conn, _row_to_task(r)) for r in rows]})


@api.get("/tasks/<int:task_id>")
def get_task_json(task_id: int):
    return jsonify(task_json(_db(), _task_or_404(task_id)))


@api.get("/tasks/ext/<path:external_id>")
def get_task_by_ext_json(external_id: str):
    return jsonify(task_json(_db(), _ext_or_404(external_id)))


@api.get("/projects")
def list_projects_json():
    return jsonify({"projects": [
        {"id": p.id, "name": p.name, "desc": p.desc} for p in list_projects(_db())]})


# ---------------------------------------------------------------------------
# Write
# ---------------------------------------------------------------------------

@api.post("/tasks")
def create_task_json():
    """Create one task, or update it if its external_id already exists."""
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        abort(400, "body must be a JSON object")
    conn = _db()
    try:
        result = apply_import(conn, [body])
    except ImportFailed as e:
        return _error(400, "validation failed", e.errors)
    item = result.items[0]
    code = 201 if item["action"] == "created" else 200
    return jsonify(task_json(conn, get_task(conn, item["id"]))), code


def _patch(task: Task):
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        abort(400, "body must be a JSON object")
    body = {_ALIASES.get(k, k): v for k, v in body.items()}
    unknown = sorted(set(body) - _PATCH_KEYS)
    if unknown:
        abort(400, f"unknown field(s): {', '.join(unknown)}")
    conn = _db()

    clears = [k for k, v in body.items() if v is None and k in _CLEARABLE]
    if "title" in body and body["title"] is None:
        abort(400, "title cannot be null")
    values = {k: v for k, v in body.items() if v is not None and k not in ("focused",)}
    row, errs = normalise_fields(values, require_title=False)
    if errs:
        return _error(400, "validation failed", [{"row": 1, "error": e} for e in errs])

    changes = {f: row[f] for f in ("title", "notes", "priority", "due_date", "url",
                                   "task_type", "est_minutes", "external_id") if f in row}
    if "project" in row:
        p = get_project_by_name(conn, row["project"]) or create_project(conn, row["project"])
        changes["project_id"] = p.id
    if "parent" in row:
        target = resolve_parent(conn, row["parent"], {})
        if target is None:
            abort(400, f"parent {row['parent']!r} not found")
        parent_id = target[1]
        cur: Optional[int] = parent_id
        while cur is not None:  # walk up: the new parent must not be this task or below it
            if cur == task.id:
                abort(400, "parent would create a cycle")
            p_task = get_task(conn, cur)
            cur = p_task.parent_id if p_task else None
        changes["parent_id"] = parent_id

    try:
        if changes:
            update_task(conn, task.id, **changes)
        if clears:
            clear_task_fields(conn, task.id, [_CLEARABLE[k] for k in clears])
    except sqlite3.IntegrityError:
        abort(409, "external_id already used by another task")

    if "focused" in body and bool(body["focused"]) != get_task(conn, task.id).focused:
        toggle_focus(conn, task.id)
    result = get_task(conn, task.id)
    if (status := row.get("status")) and status != result.status:
        if status == "done":
            successor = mark_done(conn, task.id)
            result = successor or get_task(conn, task.id)  # recurrent → next period's task
        else:
            result = mark_undone(conn, task.id)
    return jsonify(task_json(conn, result))


@api.patch("/tasks/<int:task_id>")
def patch_task_json(task_id: int):
    return _patch(_task_or_404(task_id))


@api.patch("/tasks/ext/<path:external_id>")
def patch_task_by_ext_json(external_id: str):
    return _patch(_ext_or_404(external_id))


@api.delete("/tasks/<int:task_id>")
def delete_task_json(task_id: int):
    _task_or_404(task_id)
    delete_task(_db(), task_id)
    return "", 204


@api.delete("/tasks/ext/<path:external_id>")
def delete_task_by_ext_json(external_id: str):
    delete_task(_db(), _ext_or_404(external_id).id)
    return "", 204


@api.post("/import")
def import_json():
    """Bulk upsert. Body: JSON (list or {"tasks": [...]}) or text (CSV / lines).
    ?project=NAME sets the default project."""
    conn = _db()
    try:
        if request.is_json:
            data = request.get_json(silent=True)
            if isinstance(data, dict):
                data = data.get("tasks")
            if not isinstance(data, list):
                abort(400, 'JSON body must be a list or {"tasks": [...]}')
            rows = data
        else:
            rows = parse_import(request.get_data(as_text=True))
        result = apply_import(conn, rows, default_project=request.args.get("project") or None)
    except ImportFailed as e:
        return _error(400, "validation failed", e.errors)
    return jsonify(result.as_dict())


@api.get("/reports")
def list_reports_json():
    from ..reports import list_reports
    return jsonify({"reports": list_reports(_db())})


@api.get("/reports/<period>")
def get_report_json(period: str):
    from ..reports import get_report
    rep = get_report(_db(), period)
    if rep is None:
        abort(404, f"no report for {period}")
    return jsonify(rep)
