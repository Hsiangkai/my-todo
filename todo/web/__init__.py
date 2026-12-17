"""Flask web UI for my-todo ('todo web').

A thin presentation layer over tasks.py / time_tracking.py / stats.py —
no business logic lives here, only route wiring and templates. Mounted
under /todo so the app's URL space matches the public path behind the
cloudflared tunnel (which does not strip the prefix).

When ``allowed_email`` is set, every request must carry the
Cf-Access-Authenticated-User-Email header with that address — defence in
depth behind Cloudflare Access, mirroring note-viewer.
"""

from __future__ import annotations

import hashlib
import json
import hmac
import sqlite3
from datetime import date
from pathlib import Path
from typing import Optional
from urllib.parse import urlsplit

from flask import (
    Blueprint, Flask, abort, current_app, g, redirect, render_template,
    request, send_from_directory, url_for,
)

from .. import db as dbmod
from ..importer import ImportFailed, run_import
from ..dashboard import get_active_timer
from ..models import Task
from ..recurrence import parse_pattern
from ..stats import get_overall_stats, get_project_stats, get_streak_stats
from ..tasks import (
    auto_focus_overdue, clear_task_fields, create_project, create_task, delete_task, get_children,
    get_project_by_name, get_task, list_projects, list_projects_ordered, list_tasks,
    mark_done, reorder_projects, search_tasks,
    mark_undone, toggle_focus, update_task, _row_to_task,
)
from ..time_tracking import format_duration, get_log, start_timer, stop_timer
from .markdown import render_markdown

PREFIX = "/todo"
API_PREFIX = PREFIX + "/api"
AUTH_HEADER = "Cf-Access-Authenticated-User-Email"
STATIC_DIR = Path(__file__).parent / "static"

bp = Blueprint("todo", __name__, url_prefix=PREFIX)


# ---------------------------------------------------------------------------
# Request plumbing
# ---------------------------------------------------------------------------

def get_db() -> sqlite3.Connection:
    if "conn" not in g:
        conn = sqlite3.connect(str(current_app.config["DB_PATH"]))
        conn.execute("PRAGMA foreign_keys = ON")
        conn.row_factory = sqlite3.Row
        g.conn = conn
    return g.conn


def _close_db(_exc) -> None:
    conn = g.pop("conn", None)
    if conn is not None:
        conn.close()


def _check_request() -> None:
    if request.path.startswith(API_PREFIX + "/"):
        # Agents authenticate with the bearer token; the email header does not count.
        token = current_app.config["API_TOKEN"]
        if not token:
            abort(404)
        auth = request.headers.get("Authorization", "")
        given = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
        if not hmac.compare_digest(hashlib.sha256(given.encode()).digest(),
                                   hashlib.sha256(token.encode()).digest()):
            return current_app.response_class(
                '{"error": "missing or invalid bearer token"}', status=401,
                mimetype="application/json", headers={"WWW-Authenticate": "Bearer"})
        return None
    allowed = current_app.config["ALLOWED_EMAIL"]
    if allowed:
        provided = request.headers.get(AUTH_HEADER, "").strip().lower()
        if provided != allowed:
            abort(403)
    if request.method == "POST":
        origin = request.headers.get("Origin")
        if origin and urlsplit(origin).netloc != request.host:
            abort(403)


def _safe_next(default: str) -> str:
    nxt = request.form.get("next") or request.args.get("next") or ""
    if nxt.startswith(PREFIX + "/") and not nxt.startswith("//"):
        return nxt
    return default


def _back(default_endpoint: str = "todo.index", **kw):
    return redirect(_safe_next(url_for(default_endpoint, **kw)))


def _task_or_404(task_id: int) -> Task:
    task = get_task(get_db(), task_id)
    if task is None:
        abort(404)
    return task


def _opt_int(raw: Optional[str]) -> Optional[int]:
    raw = (raw or "").strip()
    if not raw:
        return None
    try:
        return int(raw)
    except ValueError:
        abort(400, f"Not a number: {raw!r}")


def _opt_date(raw: Optional[str]) -> Optional[str]:
    raw = (raw or "").strip()
    if not raw:
        return None
    try:
        return date.fromisoformat(raw).isoformat()
    except ValueError:
        abort(400, f"Bad date {raw!r}; use YYYY-MM-DD")


def _opt_url(raw: Optional[str]) -> Optional[str]:
    raw = (raw or "").strip()
    if not raw:
        return None
    parts = urlsplit(raw)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        abort(400, f"URL must start with http:// or https://: {raw!r}")
    return raw


def _priority(raw: Optional[str]) -> int:
    p = _opt_int(raw) or 2
    if p not in (1, 2, 3):
        abort(400, "Priority must be 1, 2 or 3")
    return p


def _project_id(raw: Optional[str]) -> Optional[int]:
    pid = _opt_int(raw)
    if pid is not None and not any(p.id == pid for p in list_projects(get_db())):
        abort(400, f"Unknown project {pid}")
    return pid


# ---------------------------------------------------------------------------
# Template helpers
# ---------------------------------------------------------------------------

def _due_info(task: Task) -> tuple[Optional[str], bool]:
    """(date shown as 'due', overdue?) — recurrent tasks use period_end."""
    due = task.period_end if task.recur_pattern else task.due_date
    if not due or task.status != "pending":
        return due, False
    return due, date.fromisoformat(due) < date.today()


def _due_label(due: str, today: Optional[date] = None) -> str:
    """Short, relative due date for task rows: 'Today', '3 days ago', 'Fri', '18 Dec'."""
    today = today or date.today()
    d = date.fromisoformat(due)
    days = (d - today).days
    if days == 0:
        return "Today"
    if days == 1:
        return "Tomorrow"
    if days == -1:
        return "Yesterday"
    if days < 0:
        return f"{-days} days ago"
    if days < 7:
        return d.strftime("%a")
    return f"{d.day} {d.strftime('%b')}" + ("" if d.year == today.year else f" {d.year}")


def _static_version() -> str:
    data = (STATIC_DIR / "style.css").read_bytes() + (STATIC_DIR / "app.js").read_bytes()
    return hashlib.sha1(data).hexdigest()[:10]


def _opt_minutes(raw: Optional[str]) -> Optional[int]:
    mins = _opt_int(raw)
    if mins is not None and not 0 < mins <= 24 * 60:
        abort(400, "Estimated minutes must be between 1 and 1440")
    return mins


def _opt_type(raw: Optional[str]) -> Optional[str]:
    kind = (raw or "").strip().lower()
    if len(kind) > 30:
        abort(400, "Type is too long")
    return kind or None


def _url_host(url: str) -> str:
    host = urlsplit(url).netloc
    return host[4:] if host.startswith("www.") else host


def _subtask_progress(task_id: int) -> Optional[tuple[int, int]]:
    """(done, total) over a task's direct sub-tasks, or None if it has none.
    Counts for every parent are loaded with one query per request."""
    if "progress" not in g:
        g.progress = {
            r[0]: (r[1], r[2]) for r in get_db().execute(
                "SELECT parent_id, SUM(status = 'done'), COUNT(*) FROM tasks "
                "WHERE parent_id IS NOT NULL GROUP BY parent_id")
        }
    return g.progress.get(task_id)


PROJECT_COLORS = 8  # .c0 ... .c7 in style.css


def _sidebar() -> dict:
    """Counts and mini calendar for the sidebar on every page (one set of
    queries per request). Counts are pending tasks at any depth; 'late'
    is the overdue subset."""
    from datetime import timedelta
    from ..agenda import agenda_between

    if "sidebar" in g:
        return g.sidebar
    conn = get_db()
    today = date.today()
    late_sql = ("(recur_pattern IS NOT NULL AND period_end < :t) OR "
                "(recur_pattern IS NULL AND due_date < :t)")
    per_project = {
        r[0]: (r[1], r[2]) for r in conn.execute(
            f"SELECT project_id, COUNT(*), SUM({late_sql}) FROM tasks "
            "WHERE status = 'pending' GROUP BY project_id", {"t": today.isoformat()})
    }
    todays = agenda_between(conn, today, today + timedelta(1), today).get(today, [])
    first = today.replace(day=1)
    grid_start = first - timedelta(days=first.weekday())
    # Colour by id so it survives reordering.
    projects = [(p, p.id % PROJECT_COLORS, *per_project.get(p.id, (0, 0)))
                for p in list_projects_ordered(conn)]
    g.sidebar = {
        "total": sum(n for n, _ in per_project.values()),
        "total_late": sum(late or 0 for _, late in per_project.values()),
        "today": len(todays),
        "today_late": sum(e.overdue for e in todays),
        "focus": conn.execute("SELECT COUNT(*) FROM tasks WHERE status = 'pending' "
                              "AND focused = 1").fetchone()[0],
        "projects": projects,
        "colors": {p.id: color for p, color, *_ in projects},
        "today_date": today,
        "month": first,
        "days": [grid_start + timedelta(d) for d in range(42)],
    }
    return g.sidebar


def _day_plan(day: date) -> Optional[dict]:
    """The stored plan for ``day`` with its items resolved, or None."""
    from ..plan import get_plan, resolve_items
    conn = get_db()
    plan = get_plan(conn, day)
    return {**plan, "rows": resolve_items(conn, plan)} if plan else None


@bp.app_context_processor
def _inject():
    return {
        "sidebar": _sidebar,
        "endpoint": request.endpoint if request else None,
        "progress": _subtask_progress,
        "markdown": render_markdown,
        "url_host": _url_host,
        "due_info": _due_info,
        "due_label": _due_label,
        "fmt_duration": format_duration,
        "static_v": current_app.config["STATIC_VERSION"],
        "current_path": request.full_path.rstrip("?") if request else PREFIX + "/",
    }


# ---------------------------------------------------------------------------
# Pages
# ---------------------------------------------------------------------------

@bp.route("/manifest.webmanifest")
def manifest():
    icon = lambda size: {"src": url_for("todo.static_file", name=f"icon-{size}.png"),
                         "sizes": f"{size}x{size}", "type": "image/png", "purpose": "any maskable"}
    body = {
        "name": "Todo", "short_name": "Todo",
        "start_url": url_for("todo.index"), "scope": url_for("todo.index"),
        "display": "standalone", "background_color": "#f6f6f3", "theme_color": "#2f6f5e",
        "icons": [icon(192), icon(512)],
    }
    return current_app.response_class(json.dumps(body), mimetype="application/manifest+json")


@bp.route("/static/<path:name>")
def static_file(name: str):
    return send_from_directory(STATIC_DIR, name)


TASK_TYPES = ("read", "video", "code", "paper", "podcast")
MINUTE_STEPS = (10, 20, 30, 60)


@bp.route("/")
def index():
    conn = get_db()
    q = (request.args.get("q") or "").strip()
    # A search looks at done tasks too unless a status is picked.
    status = request.args.get("status", "all" if q else "pending")
    if status not in ("pending", "done", "all"):
        status = "pending"
    project_filter = _opt_int(request.args.get("project"))
    # Only "high" is offered for priority.
    high_only = request.args.get("priority") == "1"
    type_filter = (request.args.get("type") or "").strip().lower() or None
    max_min = _opt_int(request.args.get("max_min"))
    # Attribute filters list matching tasks at any depth, flat.
    flat = high_only or type_filter is not None or max_min is not None or bool(q)
    filters = {"q": q or None, "status": status, "project": project_filter,
               "priority": 1 if high_only else None, "type": type_filter,
               "max_min": max_min}

    auto_focus_overdue(conn)  # same sweep as the dashboard: overdue/due-by-tomorrow → Focus
    projects = list_projects_ordered(conn)
    pmap = {p.id: p.name for p in projects}
    tops = list_tasks(
        conn,
        project_id=project_filter,
        status=None if status == "all" else status,
        parent_id=None if flat else -1,
    )
    if not flat and status != "all":
        # Sub-tasks whose status differs from their parent's would otherwise be
        # hidden (the parent isn't listed in this view), so list them on their own.
        sql = ("SELECT c.* FROM tasks c JOIN tasks p ON p.id = c.parent_id "
               "WHERE c.status = ? AND p.status != ?")
        params: list = [status, status]
        if project_filter is not None:
            sql += " AND c.project_id = ?"
            params.append(project_filter)
        tops += [_row_to_task(r) for r in conn.execute(sql, params)]
        tops.sort(key=lambda t: (t.priority, t.due_date or "9999-99-99", t.id))
    if q:
        matched = {t.id for t in search_tasks(conn, q)}
        tops = [t for t in tops if t.id in matched]
    if high_only:
        tops = [t for t in tops if t.priority == 1]
    if type_filter:
        tops = [t for t in tops if t.task_type == type_filter]
    if max_min is not None:
        tops = [t for t in tops if t.est_minutes is not None and t.est_minutes <= max_min]

    groups: dict[Optional[int], list[Task]] = {}
    for t in tops:
        groups.setdefault(t.project_id, []).append(t)
    rank = {p.id: i for i, p in enumerate(projects)}
    ordered = [(pid, pmap.get(pid, "(no project)"), groups[pid])
               for pid in sorted(groups, key=lambda k: (k is None, rank.get(k, 0)))]

    def children(task_id: int) -> list[Task]:
        kids = get_children(conn, task_id)
        if status == "all":
            return kids
        return [k for k in kids if k.status == status]

    focus = [] if project_filter or flat or status != "pending" else list_tasks(
        conn, status="pending", parent_id=None, focused=True)
    day_plan = None if project_filter or flat or status != "pending" else _day_plan(date.today())

    parent_ids = {t.parent_id for t in tops if t.parent_id}
    parent_titles = {pid: get_task(conn, pid).title for pid in parent_ids}

    used_types = [r[0] for r in conn.execute(
        "SELECT DISTINCT task_type FROM tasks WHERE task_type IS NOT NULL ORDER BY task_type")]

    def filter_url(**overrides) -> str:
        args = {k: v for k, v in {**filters, **overrides}.items() if v is not None}
        return url_for("todo.index", **args)

    return render_template(
        "index.html",
        groups=ordered, children=None if flat else children, focus=focus, day_plan=day_plan,
        projects=projects, pmap=pmap, status=status, project_filter=project_filter,
        high_only=high_only, type_filter=type_filter, max_min=max_min, flat=flat, q=q,
        type_options=sorted(set(TASK_TYPES) | set(used_types)),
        minute_steps=MINUTE_STEPS, filter_url=filter_url, parent_titles=parent_titles,
        timer=get_active_timer(conn),
    )


@bp.route("/task/<int:task_id>")
def task_detail(task_id: int):
    conn = get_db()
    task = _task_or_404(task_id)
    projects = list_projects(conn)
    return render_template(
        "task.html",
        task=task,
        parent=get_task(conn, task.parent_id) if task.parent_id else None,
        subtasks=get_children(conn, task_id),
        projects=projects,
        pmap={p.id: p.name for p in projects},
        log=get_log(conn, task_id),
        type_options=TASK_TYPES,
        timer=get_active_timer(conn),
    )


@bp.route("/history")
def history_page():
    from collections import Counter
    from datetime import timedelta
    from ..history import PERIODS, get_history, shift_ref

    conn = get_db()
    period = request.args.get("period", "week")
    if period not in PERIODS:
        abort(400, f"period must be one of {', '.join(PERIODS)}")
    ref = date.fromisoformat(_opt_date(request.args.get("date")) or date.today().isoformat())
    project_filter = _opt_int(request.args.get("project"))
    h = get_history(conn, period, ref, project_filter)

    # One bar per day (week/month) or per month (year).
    if period == "year":
        counts = Counter(i.when.month for i in h.items)
        bars = [(date(h.start.year, m, 1).strftime("%b"), counts[m], date(h.start.year, m, 1), "month")
                for m in range(1, 13)]
    elif period == "day":
        bars = []
    else:
        days = (h.end - h.start).days
        # Month view labels only every 5th day so 30 bars stay legible on a phone.
        label = lambda d: d.strftime("%a") if period == "week" else (
            str(d.day) if d.day == 1 or d.day % 5 == 0 else "")
        bars = [(label(h.start + timedelta(d)),
                 h.by_day[h.start + timedelta(d)], h.start + timedelta(d), "day")
                for d in range(days)]

    def link(**kw) -> str:
        args = {"period": period, "date": ref.isoformat(), "project": project_filter, **kw}
        return url_for("todo.history_page", **{k: v for k, v in args.items() if v is not None})

    return render_template(
        "history.html", h=h, period=period, periods=PERIODS, ref=ref,
        prev_url=link(date=shift_ref(period, ref, -1).isoformat()),
        next_url=link(date=shift_ref(period, ref, 1).isoformat()),
        today_url=link(date=None), link=link, bars=bars,
        bar_max=max([b[1] for b in bars] + [1]), is_current=h.start <= date.today() < h.end,
        projects=list_projects_ordered(conn), project_filter=project_filter,
        timer=get_active_timer(conn),
    )


@bp.route("/calendar")
def calendar_page():
    from datetime import timedelta
    from ..agenda import agenda_between
    from ..history import completed_between, shift_ref

    conn = get_db()
    today = date.today()
    sel = date.fromisoformat(_opt_date(request.args.get("date")) or today.isoformat())
    project_filter = _opt_int(request.args.get("project"))

    # Six Monday-first weeks around the selected day's month.
    first = sel.replace(day=1)
    grid_start = first - timedelta(days=first.weekday())
    days = [grid_start + timedelta(d) for d in range(42)]
    agenda = agenda_between(conn, grid_start, days[-1] + timedelta(1), today, project_filter)
    done = sorted(completed_between(conn, sel, sel + timedelta(1), project_filter),
                  key=lambda i: i.when)

    projects = list_projects_ordered(conn)

    def link(**kw) -> str:
        args = {"date": sel.isoformat(), "project": project_filter, **kw}
        return url_for("todo.calendar_page", **{k: v for k, v in args.items() if v is not None})

    return render_template(
        "calendar.html", sel=sel, today=today, first=first, days=days, agenda=agenda,
        entries=agenda.get(sel, []), done=done, link=link, day_plan=_day_plan(sel),
        prev_url=link(date=shift_ref("month", sel, -1).isoformat()),
        next_url=link(date=shift_ref("month", sel, 1).isoformat()),
        projects=projects, pmap={p.id: p.name for p in projects},
        project_filter=project_filter, timer=get_active_timer(conn),
    )


_PERIOD_RE = __import__("re").compile(r"\d{4}-\d{2}")


def _report_charts(d: dict) -> dict:
    """Template-ready chart rows for a stored report snapshot."""
    start = date.fromisoformat(d["start"])
    best = max(d["by_day"], default=0)
    daily = [(str(k + 1) if k == 0 or (k + 1) % 5 == 0 else "", n,
              f"{(start.replace(day=k + 1)):%a %-d %b}: {n} done", n == best and n > 0)
             for k, n in enumerate(d["by_day"])]

    def rows(pairs, fmt=str):
        total = sum(v for _, v in pairs) or 1
        return [(name, v, fmt(v), round(100 * v / total)) for name, v in pairs if v]

    return {
        "daily": daily, "daily_max": best,
        "done_by_project": rows([(p["name"], p["done"]) for p in d["by_project"]]),
        "time_by_project": rows(sorted(((p["name"], p["time_s"]) for p in d["by_project"]),
                                       key=lambda kv: -kv[1]), fmt=format_duration),
        "by_type": rows([(k, n) for k, n in d["by_type"]]),
    }


@bp.route("/reports")
def reports_page():
    from ..reports import list_reports, months_with_activity, previous_month
    conn = get_db()
    reps = list_reports(conn)
    have = {r["period"] for r in reps}
    candidates = set(months_with_activity(conn, before=date.today().replace(day=1)))
    candidates.add(previous_month())
    missing = [f"{y}-{m:02d}" for y, m in sorted(candidates, reverse=True) if f"{y}-{m:02d}" not in have]
    return render_template("reports.html", reports=reps, missing=missing,
                           timer=get_active_timer(conn))


@bp.route("/reports/current")
def report_current():
    """Live preview of the month in progress (not archived)."""
    from ..reports import build_month_report
    conn = get_db()
    today = date.today()
    d = build_month_report(conn, today.year, today.month)
    return render_template("report.html", d=d, charts=_report_charts(d), preview=True,
                           timer=get_active_timer(conn))


@bp.route("/reports/<period>.md")
def report_markdown(period: str):
    from ..reports import get_report
    rep = get_report(get_db(), period) if _PERIOD_RE.fullmatch(period) else None
    if rep is None:
        abort(404)
    return current_app.response_class(
        rep["markdown"], mimetype="text/markdown",
        headers={"Content-Disposition": f'attachment; filename="todo-report-{period}.md"'})


@bp.route("/reports/<period>")
def report_page(period: str):
    from ..reports import get_report
    conn = get_db()
    rep = get_report(conn, period) if _PERIOD_RE.fullmatch(period) else None
    if rep is None:
        abort(404)
    d = rep["data"]
    return render_template("report.html", d=d, charts=_report_charts(d), preview=False,
                           timer=get_active_timer(conn))


@bp.route("/reports/generate", methods=["POST"])
def report_generate():
    from ..reports import ReportExists, generate_month_report, parse_period
    try:
        year, month = parse_period(request.form.get("month", ""))
    except ValueError as e:
        abort(400, str(e))
    try:
        generate_month_report(get_db(), year, month, force=bool(request.form.get("force")))
    except ReportExists:
        pass  # already archived: just show it
    return redirect(url_for("todo.report_page", period=f"{year}-{month:02d}"))


@bp.route("/stats")
def stats():
    conn = get_db()
    from datetime import timedelta
    from ..stats import get_achievement_stats

    a = get_achievement_stats(conn)
    # 26-week activity heatmap: columns are weeks (Mon..Sun), oldest first.
    today = date.today()
    first = today - timedelta(days=today.weekday(), weeks=25)
    hm = a["patterns"]["heatmap"]
    top = max(hm.values(), default=0)
    level = lambda n: 0 if not n else min(4, -(-4 * n // top))
    weeks = [[(d, hm.get(d, 0), level(hm.get(d, 0)), d > today)
              for d in (first + timedelta(weeks=w, days=k) for k in range(7))]
             for w in range(26)]
    ch = a["charts"]
    weekly = [(m.strftime("%-d %b"), n, f"Week of {m:%-d %b}: {n} done", i == len(ch["weekly"]) - 1)
              for i, (m, n) in enumerate(ch["weekly"])]
    best_wd = max(range(7), key=lambda d: ch["by_weekday"][d]) if any(ch["by_weekday"]) else None
    weekday = [(name, n, f"{name}: {n} done", d == best_wd)
               for d, (name, n) in enumerate(zip(("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"),
                                                 ch["by_weekday"]))]
    peak = a["patterns"]["peak_hour"]
    hourly = [(f"{h:02d}", n, f"{h:02d}:00-{h:02d}:59: {n} done", h == peak)
              for h, n in enumerate(ch["by_hour"])]

    def share_rows(pairs, fmt=str, limit=8):
        """Top ``limit`` rows by value, the rest folded into Other, with share %."""
        pairs = list(pairs)
        if len(pairs) > limit:
            pairs = pairs[:limit - 1] + [("Other", sum(v for _, v in pairs[limit - 1:]))]
        total = sum(v for _, v in pairs) or 1
        return [(label, v, fmt(v), round(100 * v / total)) for label, v in pairs]

    charts = {
        "weekly": weekly, "weekly_max": max([n for _, n, _, _ in weekly] + [0]),
        "weekday": weekday, "weekday_max": max(ch["by_weekday"] + [0]),
        "hourly": hourly, "hourly_max": max(ch["by_hour"] + [0]),
        "by_project": share_rows(ch["by_project"]),
        "time_by_project": share_rows(ch["time_by_project"], fmt=format_duration),
        "by_type": share_rows(ch["by_type"]),
    }
    return render_template(
        "stats.html",
        a=a, weeks=weeks, charts=charts,
        overall=get_overall_stats(conn),
        projects=get_project_stats(conn),
        streaks=get_streak_stats(conn),
        timer=get_active_timer(conn),
    )


# ---------------------------------------------------------------------------
# Mutations (POST → redirect)
# ---------------------------------------------------------------------------

@bp.route("/add", methods=["GET", "POST"])
def add_task():
    conn = get_db()
    if request.method == "GET":
        added = _opt_int(request.args.get("added"))
        return render_template(
            "add.html",
            projects=list_projects_ordered(conn),
            project_id=_opt_int(request.args.get("project")),
            back=_safe_next(url_for("todo.index")),
            added=get_task(conn, added) if added else None,
            type_options=TASK_TYPES,
            timer=get_active_timer(conn),
        )
    title = request.form.get("title", "").strip()
    if not title:
        abort(400, "Title is required")
    recur = request.form.get("recur", "").strip() or None
    if recur:
        try:
            parse_pattern(recur)
        except ValueError as e:
            abort(400, str(e))
    parent_id = _opt_int(request.form.get("parent_id"))
    project_id = _project_id(request.form.get("project_id"))
    if parent_id is not None:
        parent = _task_or_404(parent_id)
        if project_id is None:
            project_id = parent.project_id
    task = create_task(
        conn,
        title=title,
        project_id=project_id,
        parent_id=parent_id,
        notes=request.form.get("notes", "").strip() or None,
        priority=_priority(request.form.get("priority")),
        due_date=_opt_date(request.form.get("due_date")),
        recur_pattern=recur,
        url=_opt_url(request.form.get("url")),
        task_type=_opt_type(request.form.get("task_type")),
        est_minutes=_opt_minutes(request.form.get("est_minutes")),
    )
    if request.form.get("again"):
        return redirect(url_for("todo.add_task", project=project_id, added=task.id,
                                next=_safe_next(url_for("todo.index"))))
    return _back()


@bp.route("/task/<int:task_id>/done", methods=["POST"])
def done(task_id: int):
    _task_or_404(task_id)
    mark_done(get_db(), task_id)
    return _back()


@bp.route("/task/<int:task_id>/undone", methods=["POST"])
def undone(task_id: int):
    _task_or_404(task_id)
    mark_undone(get_db(), task_id)
    return _back()


@bp.route("/task/<int:task_id>/priority", methods=["POST"])
def priority(task_id: int):
    _task_or_404(task_id)
    update_task(get_db(), task_id, priority=_priority(request.form.get("priority")))
    return _back()


@bp.route("/task/<int:task_id>/focus", methods=["POST"])
def focus(task_id: int):
    _task_or_404(task_id)
    toggle_focus(get_db(), task_id)
    return _back()


@bp.route("/task/<int:task_id>/start", methods=["POST"])
def start(task_id: int):
    _task_or_404(task_id)
    start_timer(get_db(), task_id)
    return _back()


@bp.route("/stop", methods=["POST"])
def stop():
    try:
        stop_timer(get_db())
    except ValueError:
        pass  # no timer running — nothing to do
    return _back()


@bp.route("/task/<int:task_id>/edit", methods=["POST"])
def edit(task_id: int):
    conn = get_db()
    _task_or_404(task_id)
    title = request.form.get("title", "").strip()
    if not title:
        abort(400, "Title is required")
    notes = request.form.get("notes", "").strip() or None
    due = _opt_date(request.form.get("due_date"))
    project_id = _project_id(request.form.get("project_id"))
    url = _opt_url(request.form.get("url"))
    kind = _opt_type(request.form.get("task_type"))
    mins = _opt_minutes(request.form.get("est_minutes"))
    update_task(conn, task_id, title=title, notes=notes, due_date=due,
                priority=_priority(request.form.get("priority")),
                project_id=project_id, url=url, task_type=kind, est_minutes=mins)
    cleared = [name for name, val in
               (("notes", notes), ("due_date", due), ("project_id", project_id),
                ("url", url), ("task_type", kind), ("est_minutes", mins))
               if val is None]
    clear_task_fields(conn, task_id, cleared)
    return _back("todo.task_detail", task_id=task_id)


@bp.route("/task/<int:task_id>/delete", methods=["POST"])
def delete(task_id: int):
    _task_or_404(task_id)
    delete_task(get_db(), task_id)
    return _back()


@bp.route("/import", methods=["GET", "POST"])
def import_tasks():
    conn = get_db()
    projects = list_projects(conn)
    if request.method == "GET":
        return render_template("import.html", projects=projects, text="", project="",
                               result=None, errors=None, timer=get_active_timer(conn))
    text = request.form.get("text", "")
    project = request.form.get("project", "").strip() or None
    try:
        result = run_import(conn, text, default_project=project)
    except ImportFailed as e:
        return render_template("import.html", projects=projects, text=text,
                               project=project or "", result=None, errors=e.errors,
                               timer=get_active_timer(conn)), 400
    return render_template("import.html", projects=list_projects(conn), text="",
                           project=project or "", result=result, errors=None,
                           timer=get_active_timer(conn))


@bp.route("/projects/order", methods=["POST"])
def save_project_order():
    body = request.get_json(silent=True) or {}
    order = body.get("order")
    if not isinstance(order, list) or not all(isinstance(i, int) for i in order):
        abort(400, "order must be a list of project ids")
    reorder_projects(get_db(), order)
    return "", 204


@bp.route("/project/add", methods=["POST"])
def add_project():
    conn = get_db()
    name = request.form.get("name", "").strip()
    if not name:
        abort(400, "Project name is required")
    if get_project_by_name(conn, name) is None:
        create_project(conn, name, request.form.get("desc", "").strip() or None)
    return _back()


# ---------------------------------------------------------------------------
# App factory
# ---------------------------------------------------------------------------

def create_app(db_path: Optional[Path] = None, allowed_email: str = "",
               api_token: str = "") -> Flask:
    # static_folder=None: everything, including assets, lives under /todo.
    app = Flask(__name__, static_folder=None)
    app.config["DB_PATH"] = Path(db_path) if db_path else dbmod.db_path()
    app.config["ALLOWED_EMAIL"] = allowed_email.strip().lower()
    app.config["API_TOKEN"] = api_token.strip()
    app.config["STATIC_VERSION"] = _static_version()
    app.config["MAX_CONTENT_LENGTH"] = 4 * 1024 * 1024

    app.config["DB_PATH"].parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(app.config["DB_PATH"]))
    dbmod.init_db(conn)
    conn.close()

    app.before_request(_check_request)
    app.teardown_appcontext(_close_db)
    app.register_blueprint(bp)
    from .api import api
    app.register_blueprint(api)

    @app.route(PREFIX)
    def _bare_prefix():
        return redirect(PREFIX + "/")

    return app
