"""Daily plan: ask Claude which pending tasks to do today.

``todo plan generate`` (run by a 07:00 launchd job) builds a compact JSON
snapshot of the pending tasks, sends it to the local ``claude`` CLI in
print mode with every tool disabled, and stores the validated answer in
``day_plans``. Suggestions only: nothing in ``tasks`` is changed. The web
UI shows the stored plan for a day.

Environment:
    TODO_PLAN_CLAUDE   claude executable (default: 'claude' on PATH)
    TODO_PLAN_MODEL    optional --model for the call
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import subprocess
import tempfile
from datetime import date, datetime, timedelta, timezone
from typing import Callable, Optional

NOTES_CHARS = 120
MAX_ITEMS = 10
TIMEOUT_S = 600

_PRI = {1: "high", 2: "normal", 3: "low"}

SYSTEM_PROMPT = (
    "You are a personal planning assistant. You get a JSON snapshot of someone's "
    "todo list and pick what they should finish today. Reply with JSON only."
)

INSTRUCTIONS = """\
Pick the tasks I should finish today from the snapshot below.

How to choose:
- Overdue tasks, tasks due today or tomorrow, and recurrent tasks whose window covers today come first.
- Then focused and high-priority tasks, then steady progress on bigger goals.
- A task with open_subtasks is a container: suggest its next concrete sub-task, not the container.
- For a study plan split into sections, suggest the next unfinished items of the earliest section.
- Keep the day realistic: use "minutes" where given and my recent pace
  (completed_last_14_days) to size the list. Usually 3 to 8 items.
- Only use task ids that appear in the snapshot.

Reply with exactly this JSON shape and nothing else:
{"summary": "<one or two sentences about the day>",
 "items": [{"task_id": <id>, "reason": "<why today, at most 15 words>"}]}
Order items in the order I should do them.

Snapshot:
"""


class PlanError(RuntimeError):
    pass


# ---------------------------------------------------------------------------
# Context
# ---------------------------------------------------------------------------

def build_context(conn: sqlite3.Connection, today: date) -> dict:
    """A compact snapshot of pending tasks and recent progress for the prompt."""
    from .agenda import agenda_between
    from .history import completed_between

    projects = {r["id"]: r["name"] for r in conn.execute("SELECT id, name FROM projects")}
    rows = conn.execute("SELECT * FROM tasks WHERE status = 'pending' ORDER BY id").fetchall()
    titles = {r["id"]: r["title"] for r in conn.execute("SELECT id, title FROM tasks")}
    open_kids: dict[int, int] = {}
    for r in rows:
        if r["parent_id"] is not None:
            open_kids[r["parent_id"]] = open_kids.get(r["parent_id"], 0) + 1

    tasks = []
    for r in rows:
        due = r["period_end"] if r["recur_pattern"] else r["due_date"]
        t: dict = {"id": r["id"], "title": r["title"], "priority": _PRI.get(r["priority"], "normal")}
        if r["project_id"] in projects:
            t["project"] = projects[r["project_id"]]
        if r["parent_id"] is not None:
            t["parent"] = titles.get(r["parent_id"])
        if open_kids.get(r["id"]):
            t["open_subtasks"] = open_kids[r["id"]]
        if due:
            t["due"] = due
            if date.fromisoformat(due) < today:
                t["overdue"] = True
        if r["recur_pattern"]:
            t["recur"] = r["recur_pattern"]
            t["window"] = f"{r['period_start']}..{r['period_end']}"
        if r["focused"]:
            t["focused"] = True
        if r["task_type"]:
            t["type"] = r["task_type"]
        if r["est_minutes"]:
            t["minutes"] = r["est_minutes"]
        if r["notes"]:
            notes = " ".join(r["notes"].split())
            t["notes"] = notes if len(notes) <= NOTES_CHARS else notes[:NOTES_CHARS] + "…"
        tasks.append(t)

    agenda = agenda_between(conn, today, today + timedelta(1), today).get(today, [])
    recent = completed_between(conn, today - timedelta(days=14), today)
    return {
        "today": f"{today.isoformat()} ({today.strftime('%A')})",
        "scheduled_today": [e.task.id for e in agenda],
        "completed_last_14_days": len(recent),
        "recently_completed": [
            {"title": i.title, "project": i.project, "on": i.when.date().isoformat()}
            for i in sorted(recent, key=lambda i: i.when, reverse=True)[:20]
        ],
        "tasks": tasks,
    }


def build_prompt(context: dict) -> str:
    return INSTRUCTIONS + json.dumps(context, ensure_ascii=False, indent=1)


# ---------------------------------------------------------------------------
# Claude
# ---------------------------------------------------------------------------

def run_claude(prompt: str) -> str:
    """Run the local claude CLI once, with no tools, from an empty directory
    (so no project CLAUDE.md is picked up). Returns its JSON stdout."""
    cmd = [os.environ.get("TODO_PLAN_CLAUDE") or "claude", "-p",
           "--output-format", "json", "--tools", "", "--strict-mcp-config",
           "--no-session-persistence", "--system-prompt", SYSTEM_PROMPT]
    if model := os.environ.get("TODO_PLAN_MODEL"):
        cmd += ["--model", model]
    with tempfile.TemporaryDirectory(prefix="todo-plan-") as cwd:
        try:
            res = subprocess.run(cmd, input=prompt, capture_output=True, text=True,
                                 cwd=cwd, timeout=TIMEOUT_S)
        except FileNotFoundError:
            raise PlanError(f"claude CLI not found ({cmd[0]}); set TODO_PLAN_CLAUDE")
        except subprocess.TimeoutExpired:
            raise PlanError(f"claude did not answer within {TIMEOUT_S}s")
    if res.returncode != 0:
        detail = (res.stderr or res.stdout).strip()
        try:  # --output-format json puts the error message in "result"
            detail = str(json.loads(res.stdout).get("result") or detail)
        except (ValueError, AttributeError):
            pass
        raise PlanError(f"claude exited {res.returncode}: {detail[:500]}")
    return res.stdout


def _extract_json(text: str) -> dict:
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)
    candidate = fenced.group(1) if fenced else text[text.find("{"):text.rfind("}") + 1]
    try:
        data = json.loads(candidate)
    except ValueError:
        raise PlanError(f"no JSON plan in the reply: {text[:200]!r}")
    if not isinstance(data, dict):
        raise PlanError("plan is not a JSON object")
    return data


def parse_reply(raw: str, conn: sqlite3.Connection) -> dict:
    """Validate claude's --output-format json output into a stored plan."""
    try:
        wrapper = json.loads(raw)
    except ValueError:
        raise PlanError(f"unexpected claude output: {raw[:200]!r}")
    if not isinstance(wrapper, dict) or wrapper.get("is_error"):
        raise PlanError(f"claude reported an error: {str(wrapper.get('result') if isinstance(wrapper, dict) else raw)[:300]}")
    data = _extract_json(str(wrapper.get("result", "")))

    pending = {r["id"]: r for r in conn.execute(
        "SELECT id, title, recur_anchor_id FROM tasks WHERE status = 'pending'")}
    items, seen = [], set()
    for it in data.get("items") or []:
        try:
            tid = int(it.get("task_id"))
        except (TypeError, ValueError, AttributeError):
            continue
        if tid not in pending or tid in seen:
            continue
        seen.add(tid)
        row = pending[tid]
        items.append({"task_id": tid, "title": row["title"], "anchor_id": row["recur_anchor_id"],
                      "reason": str(it.get("reason") or "").strip()[:200]})
        if len(items) == MAX_ITEMS:
            break
    return {"summary": str(data.get("summary") or "").strip()[:600], "items": items,
            "model": next(iter(wrapper.get("modelUsage") or {}), None)}


# ---------------------------------------------------------------------------
# Store
# ---------------------------------------------------------------------------

def get_plan(conn: sqlite3.Connection, day: date) -> Optional[dict]:
    row = conn.execute("SELECT data, generated_at FROM day_plans WHERE day = ?",
                       (day.isoformat(),)).fetchone()
    if row is None:
        return None
    return {**json.loads(row[0]), "day": day.isoformat(), "generated_at": row[1]}


def generate_plan(conn: sqlite3.Connection, day: date,
                  runner: Callable[[str], str] = run_claude, force: bool = False) -> dict:
    """Ask Claude for ``day``'s plan and store it. An existing plan is kept
    unless ``force``. Raises PlanError (and stores nothing) on failure."""
    if not force and (existing := get_plan(conn, day)) is not None:
        return existing
    plan = parse_reply(runner(build_prompt(build_context(conn, day))), conn)
    conn.execute(
        "INSERT INTO day_plans (day, data, generated_at) VALUES (?, ?, ?) "
        "ON CONFLICT(day) DO UPDATE SET data = excluded.data, generated_at = excluded.generated_at",
        (day.isoformat(), json.dumps(plan, ensure_ascii=False),
         datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")))
    conn.commit()
    return get_plan(conn, day)


def resolve_items(conn: sqlite3.Connection, plan: dict) -> list[dict]:
    """Plan items with their current task (or None) and whether they are done.
    A recurrent instance is deleted when completed, so it counts as done when
    its chain has a completion whose window covers the plan's day."""
    from .tasks import get_task

    day = plan["day"]
    out = []
    for it in plan["items"]:
        task = get_task(conn, it["task_id"])
        if task is not None:
            done = task.status == "done"
        elif it.get("anchor_id") is not None:
            done = conn.execute(
                "SELECT 1 FROM recur_completions WHERE anchor_id = ? "
                "AND period_start <= ? AND period_end >= ?", (it["anchor_id"], day, day)).fetchone() is not None
        else:
            done = False
        out.append({**it, "task": task, "done": done})
    return out
