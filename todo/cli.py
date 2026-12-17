import sys
from typing import Optional

import click

from .db import get_connection, init_db
from .formatting import (
    print_log,
    print_project_list,
    print_stats,
    print_task_detail,
    print_task_list,
    print_task_tree,
)
from .tasks import (
    create_project,
    create_task,
    delete_project,
    delete_task,
    get_project_by_name,
    get_task,
    list_projects,
    list_tasks,
    mark_done,
    mark_undone,
    update_task,
)
from .time_tracking import format_duration, start_timer, stop_timer


def _get_conn():
    conn = get_connection()
    init_db(conn)
    return conn


def _project_map(conn) -> dict[int, str]:
    return {p.id: p.name for p in list_projects(conn)}


# ---------------------------------------------------------------------------
# Root group
# ---------------------------------------------------------------------------

@click.group()
def cli():
    """my-todo: a CLI task manager with time tracking and Google Calendar integration."""
    from .config import apply_config
    apply_config()


# ---------------------------------------------------------------------------
# Project commands
# ---------------------------------------------------------------------------

@cli.group("project")
def project_group():
    """Manage projects."""


@project_group.command("add")
@click.argument("name")
@click.option("--desc", default=None, help="Project description")
def project_add(name: str, desc: Optional[str]):
    """Add a new project."""
    conn = _get_conn()
    try:
        p = create_project(conn, name, desc)
        print(f"Project created: [{p.id}] {p.name}")
    except Exception as e:
        click.echo(f"Error: {e}", err=True)
        sys.exit(1)


@project_group.command("list")
def project_list():
    """List all projects."""
    conn = _get_conn()
    print_project_list(list_projects(conn))


@project_group.command("rm")
@click.argument("name")
@click.option("--force", is_flag=True, default=False, help="Remove even if tasks exist (tasks lose their project)")
def project_rm(name: str, force: bool):
    """Remove a project."""
    conn = _get_conn()
    p = get_project_by_name(conn, name)
    if p is None:
        click.echo(f"Error: Project '{name}' not found.", err=True)
        sys.exit(1)
    try:
        delete_project(conn, p.id, force=force)
        print(f"Project '{name}' removed.")
    except ValueError as e:
        click.echo(f"Error: {e}", err=True)
        sys.exit(1)


# ---------------------------------------------------------------------------
# Task commands
# ---------------------------------------------------------------------------

@cli.command("add")
@click.argument("title")
@click.option("--project", "-p", default=None, help="Project name")
@click.option("--parent", default=None, type=int, help="Parent task ID (for sub-tasks)")
@click.option("--recur", default=None, help="Recurrence pattern: daily | weekly | <N>d")
@click.option("--priority", default=2, type=click.Choice(["1", "2", "3"]), show_default=True,
              help="Priority: 1=high 2=normal 3=low")
@click.option("--due", default=None, help="Due date YYYY-MM-DD")
@click.option("--notes", default=None, help="Additional notes")
def task_add(title, project, parent, recur, priority, due, notes):
    """Add a new task."""
    conn = _get_conn()
    project_id = None
    if project:
        p = get_project_by_name(conn, project)
        if p is None:
            click.echo(f"Error: Project '{project}' not found.", err=True)
            sys.exit(1)
        project_id = p.id

    if parent is not None and get_task(conn, parent) is None:
        click.echo(f"Error: Parent task {parent} not found.", err=True)
        sys.exit(1)

    try:
        task = create_task(
            conn,
            title=title,
            project_id=project_id,
            parent_id=parent,
            notes=notes,
            priority=int(priority),
            due_date=due,
            recur_pattern=recur,
        )
        print(f"Task created: [{task.id}] {task.title}")
        if recur:
            print(f"  Period: {task.period_start} → {task.period_end}  [{recur}]")
    except ValueError as e:
        click.echo(f"Error: {e}", err=True)
        sys.exit(1)


@cli.command("list")
@click.option("--project", "-p", default=None, help="Filter by project name")
@click.option("--tree", is_flag=True, default=False, help="Show subtask hierarchy")
@click.option("--all", "show_all", is_flag=True, default=False, help="Include done tasks")
@click.option("--status", default=None, type=click.Choice(["pending", "done", "all"]),
              help="Filter by status (default: pending)")
def task_list(project, tree, show_all, status):
    """List tasks."""
    conn = _get_conn()
    pmap = _project_map(conn)

    project_id = None
    if project:
        p = get_project_by_name(conn, project)
        if p is None:
            click.echo(f"Error: Project '{project}' not found.", err=True)
            sys.exit(1)
        project_id = p.id

    # Resolve status filter
    if show_all or status == "all":
        status_filter = None
    elif status:
        status_filter = status
    else:
        status_filter = "pending"

    tasks = list_tasks(conn, project_id=project_id, status=status_filter, parent_id=-1)

    if tree:
        print_task_tree(tasks, pmap, conn)
    else:
        print_task_list(tasks, pmap)


@cli.command("show")
@click.argument("task_id", type=int)
def task_show(task_id):
    """Show task details."""
    conn = _get_conn()
    task = get_task(conn, task_id)
    if task is None:
        click.echo(f"Error: Task {task_id} not found.", err=True)
        sys.exit(1)
    pmap = _project_map(conn)
    print_task_detail(task, pmap.get(task.project_id) if task.project_id else None, conn)


@cli.command("done")
@click.argument("task_id", type=int)
def task_done(task_id):
    """Mark a task as done."""
    conn = _get_conn()
    task = get_task(conn, task_id)
    if task is None:
        click.echo(f"Error: Task {task_id} not found.", err=True)
        sys.exit(1)
    next_task = mark_done(conn, task_id)
    if next_task is None:
        print(f"Task [{task_id}] '{task.title}' marked done.")
    else:
        print(f"Task [{task_id}] '{task.title}' done.")
        print(f"Next recurrence: [{next_task.id}] period {next_task.period_start} → {next_task.period_end}")


@cli.command("undone")
@click.argument("task_id", type=int)
def task_undone(task_id):
    """Revert a done task back to pending."""
    conn = _get_conn()
    task = get_task(conn, task_id)
    if task is None:
        click.echo(f"Error: Task {task_id} not found.", err=True)
        sys.exit(1)
    if task.status == "pending":
        print(f"Task [{task_id}] '{task.title}' is already pending.")
        return
    mark_undone(conn, task_id)
    print(f"Task [{task_id}] '{task.title}' reverted to pending.")


@cli.command("delete")
@click.argument("task_id", type=int)
@click.confirmation_option(prompt="Are you sure you want to delete this task?")
def task_delete(task_id):
    """Delete a task (and its sub-tasks)."""
    conn = _get_conn()
    task = get_task(conn, task_id)
    if task is None:
        click.echo(f"Error: Task {task_id} not found.", err=True)
        sys.exit(1)
    delete_task(conn, task_id)
    print(f"Task [{task_id}] '{task.title}' deleted.")


@cli.command("edit")
@click.argument("task_id", type=int)
@click.option("--title", default=None)
@click.option("--notes", default=None)
@click.option("--due", default=None, help="YYYY-MM-DD")
@click.option("--priority", default=None, type=click.Choice(["1", "2", "3"]))
@click.option("--project", default=None, help="Project name (use 'none' to remove)")
def task_edit(task_id, title, notes, due, priority, project):
    """Edit a task's fields."""
    conn = _get_conn()
    task = get_task(conn, task_id)
    if task is None:
        click.echo(f"Error: Task {task_id} not found.", err=True)
        sys.exit(1)

    fields = {}
    if title:
        fields["title"] = title
    if notes:
        fields["notes"] = notes
    if due:
        fields["due_date"] = due
    if priority:
        fields["priority"] = int(priority)
    if project:
        if project.lower() == "none":
            fields["project_id"] = None
        else:
            p = get_project_by_name(conn, project)
            if p is None:
                click.echo(f"Error: Project '{project}' not found.", err=True)
                sys.exit(1)
            fields["project_id"] = p.id

    if not fields:
        click.echo("No changes specified.", err=True)
        sys.exit(1)

    updated = update_task(conn, task_id, **fields)
    print(f"Task [{task_id}] updated: {updated.title}")


# ---------------------------------------------------------------------------
# Time tracking commands
# ---------------------------------------------------------------------------

@cli.command("start")
@click.argument("task_id", type=int)
def timer_start(task_id):
    """Start the timer for a task (auto-stops any running session)."""
    conn = _get_conn()
    try:
        stopped_id = start_timer(conn, task_id)
        if stopped_id is not None:
            stopped_task = get_task(conn, stopped_id)
            stopped_title = stopped_task.title if stopped_task else f"task {stopped_id}"
            print(f"Auto-stopped timer for '{stopped_title}'.")
        task = get_task(conn, task_id)
        print(f"Timer started for [{task_id}] '{task.title}'.")
    except ValueError as e:
        click.echo(f"Error: {e}", err=True)
        sys.exit(1)


@cli.command("stop")
def timer_stop():
    """Stop the running timer."""
    conn = _get_conn()
    try:
        task_id, duration_s = stop_timer(conn)
        task = get_task(conn, task_id)
        title = task.title if task else f"task {task_id}"
        print(f"Timer stopped for '{title}': {format_duration(duration_s)}")
    except ValueError as e:
        click.echo(f"Error: {e}", err=True)
        sys.exit(1)


@cli.command("log")
@click.argument("task_id", type=int)
def timer_log(task_id):
    """Show time log for a task (includes sub-tasks)."""
    conn = _get_conn()
    if get_task(conn, task_id) is None:
        click.echo(f"Error: Task {task_id} not found.", err=True)
        sys.exit(1)
    print_log(task_id, conn)


# ---------------------------------------------------------------------------
# Stats
# ---------------------------------------------------------------------------

@cli.command("stats")
@click.option("--project", "-p", default=None, help="Filter to a specific project")
def task_stats(project):
    """Show statistics: task counts, time by project, recurrent streaks."""
    conn = _get_conn()
    if project:
        p = get_project_by_name(conn, project)
        if p is None:
            click.echo(f"Error: Project '{project}' not found.", err=True)
            sys.exit(1)
    print_stats(conn, project_name=project)


@cli.command("import")
@click.argument("path", type=click.Path(exists=True, dir_okay=False, allow_dash=True))
@click.option("--project", "-p", default=None, help="Default project for rows without one.")
def import_cmd(path, project):
    """Import tasks from a JSON, CSV or indented-lines file ('-' for stdin).

    Rows with an external_id update the existing task, so re-importing is safe.
    """
    from .importer import ImportFailed, run_import
    with click.open_file(path) as f:
        text = f.read()
    try:
        res = run_import(_get_conn(), text, default_project=project)
    except ImportFailed as e:
        click.echo("Nothing imported:", err=True)
        for err in e.errors:
            click.echo(f"  row {err['row']}: {err['error']}", err=True)
        sys.exit(1)
    click.echo(f"{res.created} created, {res.updated} updated, {res.unchanged} unchanged.")


@cli.command("query")
@click.argument("words", nargs=-1)
@click.option("--project", "-p", default=None, help="Only this project.")
@click.option("--status", type=click.Choice(["pending", "done", "all"]), default="all", show_default=True)
@click.option("--type", "task_type", default=None, help="Only this type (read, video, ...).")
@click.option("--priority", type=click.IntRange(1, 3), default=None)
@click.option("--limit", "-n", type=int, default=None, help="Show at most N results.")
def query(words, project, status, task_type, priority, limit):
    """Find tasks whose title, notes, link or external id contain all WORDS.

    Case-insensitive; quote a phrase to match it as a whole, e.g.
    todo query '"torch compile"' --status pending
    """
    from .formatting import print_query_results
    from .tasks import search_tasks
    conn = _get_conn()
    project_id = None
    if project:
        p = get_project_by_name(conn, project)
        if p is None:
            click.echo(f"Error: Project '{project}' not found.", err=True)
            sys.exit(1)
        project_id = p.id
    results = search_tasks(conn, " ".join(words), project_id=project_id,
                           status=None if status == "all" else status,
                           task_type=task_type.lower() if task_type else None,
                           priority=priority, limit=limit)
    print_query_results(results, conn)


@cli.group("plan")
def plan_group():
    """Daily plan: Claude's suggestions for what to finish today."""


@plan_group.command("generate")
@click.option("--date", "date_text", default=None, help="YYYY-MM-DD (default: today).")
@click.option("--force", is_flag=True, help="Ask again even if the day already has a plan.")
def plan_generate(date_text, force):
    """Ask the local claude CLI which tasks to finish today and store the plan."""
    from datetime import date as _date
    from . import plan as planmod
    from .formatting import print_plan
    try:
        day = _date.fromisoformat(date_text) if date_text else _date.today()
    except ValueError:
        click.echo(f"Error: bad --date {date_text!r}; use YYYY-MM-DD.", err=True)
        sys.exit(1)
    conn = _get_conn()
    if not force and planmod.get_plan(conn, day) is not None:
        click.echo(f"Plan for {day} already exists (use --force to ask again).")
        return
    try:
        plan = planmod.generate_plan(conn, day, runner=planmod.run_claude, force=force)
    except planmod.PlanError as e:
        click.echo(f"Error: {e}", err=True)
        sys.exit(1)
    print_plan(plan)


@cli.group("report")
def report_group():
    """Monthly reports: generate, list and show archived snapshots."""


@report_group.command("generate")
@click.option("--month", "month_text", default=None, help="YYYY-MM (default: last month).")
@click.option("--all", "all_months", is_flag=True, help="Every past month with activity that has no report yet.")
@click.option("--force", is_flag=True, help="Regenerate even if the report exists.")
def report_generate(month_text, all_months, force):
    """Build and archive a monthly report (default: last month)."""
    from datetime import date as _date
    from .reports import (ReportExists, generate_month_report, months_with_activity,
                          parse_period, previous_month)
    conn = _get_conn()
    if all_months:
        targets = months_with_activity(conn, before=_date.today().replace(day=1))
    else:
        try:
            targets = [parse_period(month_text) if month_text else previous_month()]
        except ValueError:
            click.echo(f"Error: bad --month {month_text!r}; use YYYY-MM.", err=True)
            sys.exit(1)
    for year, month in targets:
        try:
            data = generate_month_report(conn, year, month, force=force)
            s = data["summary"]
            click.echo(f"Archived {data['label']}: {s['done']} done, "
                       f"{format_duration(s['tracked_s'])} tracked.")
        except ReportExists:
            if not all_months:
                click.echo(f"Report {year}-{month:02d} already exists (use --force to regenerate).")


@report_group.command("list")
def report_list():
    """List archived monthly reports, newest first."""
    from .reports import list_reports
    reps = list_reports(_get_conn())
    if not reps:
        click.echo("No reports yet. Run 'todo report generate'.")
        return
    for r in reps:
        delta = r["done"] - r["prev_done"]
        click.echo(f"  {r['period']}  {r['label']:<15} {r['done']:>4} done  ({'+' if delta > 0 else ''}{delta})"
                   f"  {format_duration(r['tracked_s']):>12} tracked  {r['active_days']:>2} active days")


@report_group.command("show")
@click.argument("period", required=False)
def report_show(period):
    """Print an archived report as Markdown (default: the latest)."""
    from .reports import get_report, list_reports
    conn = _get_conn()
    if period is None:
        reps = list_reports(conn)
        if not reps:
            click.echo("No reports yet. Run 'todo report generate'.", err=True)
            sys.exit(1)
        period = reps[0]["period"]
    rep = get_report(conn, period)
    if rep is None:
        click.echo(f"Error: no report for {period}.", err=True)
        sys.exit(1)
    click.echo(rep["markdown"], nl=False)


@cli.command("history")
@click.argument("period", type=click.Choice(["day", "week", "month", "year"]), default="day")
@click.option("--date", "ref", default=None, help="Any day inside the period (YYYY-MM-DD); default today.")
@click.option("--ago", default=0, type=int, help="Go back N periods (e.g. 'week --ago 1' = last week).")
@click.option("--project", "-p", default=None, help="Only this project.")
@click.option("--list/--summary", "show_list", default=None,
              help="List every item (default: on, except for 'year').")
def history(period, ref, ago, project, show_list):
    """Show what was completed in a day, week, month or year."""
    from datetime import date as _date
    from .formatting import print_history
    from .history import get_history, shift_ref
    conn = _get_conn()
    try:
        ref_date = _date.fromisoformat(ref) if ref else _date.today()
    except ValueError:
        click.echo(f"Error: bad --date {ref!r}; use YYYY-MM-DD.", err=True)
        sys.exit(1)
    project_id = None
    if project:
        p = get_project_by_name(conn, project)
        if p is None:
            click.echo(f"Error: Project '{project}' not found.", err=True)
            sys.exit(1)
        project_id = p.id
    h = get_history(conn, period, shift_ref(period, ref_date, -ago), project_id)
    print_history(h, show_items=show_list if show_list is not None else period != "year")


# ---------------------------------------------------------------------------
# Google Calendar
# ---------------------------------------------------------------------------

@cli.command("remind")
@click.argument("task_id", type=int)
@click.argument("datetime_str")
@click.option("--recur", is_flag=True, default=False,
              help="Create recurring calendar event using task's recurrence pattern")
def task_remind(task_id, datetime_str, recur):
    """Add a Google Calendar reminder for a task.

    DATETIME_STR format: 'YYYY-MM-DD HH:MM'
    """
    conn = _get_conn()
    task = get_task(conn, task_id)
    if task is None:
        click.echo(f"Error: Task {task_id} not found.", err=True)
        sys.exit(1)
    if recur and not task.recur_pattern:
        click.echo("Error: Task has no recurrence pattern. Remove --recur flag.", err=True)
        sys.exit(1)

    try:
        from .calendar_sync import create_calendar_event
        event_id, link = create_calendar_event(conn, task, datetime_str, recur=recur)
        print(f"Calendar event created: {link}")
        print(f"Event ID stored on task [{task_id}].")
    except Exception as e:
        click.echo(f"Error: {e}", err=True)
        sys.exit(1)


# ---------------------------------------------------------------------------
# Telegram
# ---------------------------------------------------------------------------

@cli.command("focus-send")
def focus_send():
    """Send the focus list to Telegram (reads TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID)."""
    conn = _get_conn()
    try:
        from .telegram import send_focus_list
        send_focus_list(conn)
        print("Focus list sent to Telegram.")
    except RuntimeError as e:
        click.echo(f"Error: {e}", err=True)
        sys.exit(1)


# ---------------------------------------------------------------------------
# TUI
# ---------------------------------------------------------------------------

@cli.command("tui")
def task_tui():
    """Launch the interactive terminal UI (F1=dashboard, F3=study)."""
    from .launcher import run_chain
    run_chain("tasks")


@cli.command("dashboard")
def dashboard():
    """Launch the unified dashboard (F2=tasks, F3=study)."""
    from .launcher import run_chain
    run_chain("dashboard")


# ---------------------------------------------------------------------------
# Web UI
# ---------------------------------------------------------------------------

@cli.command("web")
@click.option("--host", default="127.0.0.1", show_default=True, help="Bind address.")
@click.option("--port", default=8000, show_default=True, type=int, help="Bind port.")
@click.option("--allowed-email", envvar="TODO_WEB_ALLOWED_EMAIL", default="",
              help="Require this Cf-Access-Authenticated-User-Email on every request "
                   "(env: TODO_WEB_ALLOWED_EMAIL).")
@click.option("--api-token", envvar="TODO_WEB_API_TOKEN", default="",
              help="Enable the JSON API at /todo/api with this bearer token "
                   "(env: TODO_WEB_API_TOKEN; prefer TODO_WEB_API_TOKEN_FILE).")
@click.option("--api-token-file", envvar="TODO_WEB_API_TOKEN_FILE", default="",
              help="File holding the API bearer token (env: TODO_WEB_API_TOKEN_FILE).")
def web(host, port, allowed_email, api_token, api_token_file):
    """Serve the web UI at http://HOST:PORT/todo/ (and the API at /todo/api)."""
    from pathlib import Path as _Path
    from . import web as webmod
    if host not in ("127.0.0.1", "localhost", "::1") and not allowed_email:
        click.echo("Error: refusing to listen on a non-local address without authentication. "
                   "Set --allowed-email (TODO_WEB_ALLOWED_EMAIL) behind an authenticating proxy "
                   "such as Cloudflare Access, or keep --host 127.0.0.1.", err=True)
        sys.exit(1)
    if not api_token and api_token_file:
        try:
            api_token = _Path(api_token_file).expanduser().read_text().strip()
        except OSError as e:
            click.echo(f"Error: cannot read API token file: {e}", err=True)
            sys.exit(1)
    app = webmod.create_app(allowed_email=allowed_email, api_token=api_token)
    app.run(host=host, port=port)


# ---------------------------------------------------------------------------
# Study tracking
# ---------------------------------------------------------------------------

@cli.group("study")
def study_group():
    """Track study progress through structured curricula (YAML plans)."""


@study_group.command("tui")
def study_tui():
    """Launch the study tracker TUI (F1=dashboard, F2=tasks)."""
    from .launcher import run_chain
    run_chain("study")


@study_group.command("subjects")
def study_subjects():
    """List all available study subjects with progress summary."""
    from .study.loader import default_plans_dir, load_all_subjects
    from .study.progress import count_done

    conn = _get_conn()
    subjects = load_all_subjects(default_plans_dir())
    if not subjects:
        click.echo("No subjects found.")
        return
    for s in subjects:
        done, total = count_done(conn, s.id)
        click.echo(
            f"{s.title}  ({done}/{total} tracked, {len(s.topics)} topics)"
        )


@study_group.command("import")
@click.option(
    "--from",
    "from_path",
    type=click.Path(exists=True, dir_okay=False),
    default=None,
    help="Path to legacy study_tracking study.db (defaults to "
         "~/.local/share/study_tracking/study.db)",
)
def study_import(from_path):
    """Import progress from the standalone study_tracking database."""
    from pathlib import Path
    from .study.migrate import DEFAULT_OLD_DB, migrate

    old = Path(from_path) if from_path else DEFAULT_OLD_DB
    try:
        p, h = migrate(old)
    except FileNotFoundError as e:
        click.echo(f"Error: {e}", err=True)
        sys.exit(1)
    click.echo(f"Imported {p} progress row(s) and {h} history row(s) from {old}")


@study_group.command("reset")
@click.argument("topic_id")
def study_reset(topic_id: str):
    """Reset a study topic's progress to pending."""
    from .study.progress import update_status

    conn = _get_conn()
    row = conn.execute(
        "SELECT topic_id FROM study_progress WHERE topic_id = ?", (topic_id,)
    ).fetchone()
    if row is None:
        click.echo(f"No progress record found for {topic_id!r}")
        sys.exit(1)
    update_status(conn, topic_id, "pending")
    click.echo(f"Reset {topic_id} to pending")
