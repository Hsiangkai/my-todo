import sys
from datetime import date
from typing import Optional

from .models import Project, Task
from .time_tracking import format_duration, get_log


# ---------------------------------------------------------------------------
# ANSI color helpers — disabled automatically when stdout is not a TTY
# ---------------------------------------------------------------------------

def _use_color() -> bool:
    return sys.stdout.isatty()


class C:
    RESET       = "\033[0m"
    BOLD        = "\033[1m"
    DIM         = "\033[2m"
    RED         = "\033[31m"
    GREEN       = "\033[32m"
    YELLOW      = "\033[33m"
    CYAN        = "\033[36m"
    BRIGHT_RED  = "\033[91m"
    BRIGHT_WHITE= "\033[97m"
    MAGENTA     = "\033[35m"
    BLUE        = "\033[34m"


def _c(code: str, text: str) -> str:
    """Wrap text in ANSI code + reset, only when color is enabled."""
    if not _use_color():
        return text
    return f"{code}{text}{C.RESET}"


def _plain(text: str) -> str:
    """Strip ANSI codes to measure true display width."""
    import re
    return re.sub(r"\033\[[0-9;]*m", "", text)


def _pad(colored_text: str, width: int) -> str:
    """Left-pad a potentially colored string to display width."""
    display_len = len(_plain(colored_text))
    return colored_text + " " * max(0, width - display_len)


# ---------------------------------------------------------------------------
# Color rules
# ---------------------------------------------------------------------------

def _color_id(id_val: str) -> str:
    return _c(C.DIM + C.BOLD, id_val)

def _color_priority(pri: str) -> str:
    if pri == "high":
        return _c(C.BOLD + C.RED, pri)
    if pri == "low":
        return _c(C.DIM, pri)
    return pri  # normal — no color

def _color_status(status: str) -> str:
    if status == "done":
        return _c(C.GREEN, status)
    return status

def _color_due(due: str) -> str:
    if "[OVERDUE]" in due:
        date_part, _, tag = due.partition(" [")
        return _c(C.BRIGHT_WHITE, date_part) + " " + _c(C.BOLD + C.BRIGHT_RED, "[OVERDUE]")
    if due == "-":
        return _c(C.DIM, due)
    return _c(C.BRIGHT_WHITE, due)

def _color_project(name: str) -> str:
    if name == "-":
        return _c(C.DIM, name)
    return _c(C.CYAN, name)

def _color_recur(tag: str) -> str:
    return _c(C.MAGENTA, tag)

def _color_title(title: str, recur_tag: str) -> str:
    if recur_tag:
        return title + "  " + _color_recur(recur_tag)
    return title

def _color_header(text: str) -> str:
    return _c(C.BOLD, text)

def _color_section(text: str) -> str:
    return _c(C.BOLD + C.BLUE, text)

def _color_streak(n: int) -> str:
    s = str(n)
    if n == 0:
        return _c(C.DIM, s)
    if n >= 7:
        return _c(C.BOLD + C.GREEN, s)
    return _c(C.YELLOW, s)


# ---------------------------------------------------------------------------
# Layout
# ---------------------------------------------------------------------------

PRIORITY_LABEL = {1: "high", 2: "normal", 3: "low"}


def _is_overdue(task: Task) -> bool:
    if task.period_end:
        return date.fromisoformat(task.period_end) < date.today()
    if task.due_date:
        return date.fromisoformat(task.due_date) < date.today()
    return False


def _due_display(task: Task) -> str:
    if task.recur_pattern:
        period_end = task.period_end or ""
        if _is_overdue(task):
            return f"{period_end} [OVERDUE]"
        return period_end
    if task.due_date:
        if _is_overdue(task):
            return f"{task.due_date} [OVERDUE]"
        return task.due_date
    return "-"


def _recur_tag(task: Task) -> str:
    return f"[{task.recur_pattern}]" if task.recur_pattern else ""


def _col_widths(*columns: list[str]) -> list[int]:
    return [max(len(v) for v in col) for col in columns]


# ---------------------------------------------------------------------------
# Project list
# ---------------------------------------------------------------------------

def print_project_list(projects: list[Project]) -> None:
    if not projects:
        print("No projects.")
        return
    id_col   = ["ID"]   + [str(p.id)    for p in projects]
    name_col = ["NAME"] + [p.name       for p in projects]
    desc_col = ["DESC"] + [p.desc or "" for p in projects]
    widths = _col_widths(id_col, name_col, desc_col)
    fmt = f"{{:<{widths[0]}}}  {{:<{widths[1]}}}  {{:<{widths[2]}}}"
    print(_color_header(fmt.format("ID", "NAME", "DESC")))
    print(fmt.format("-" * widths[0], "-" * widths[1], "-" * widths[2]))
    for p in projects:
        print(fmt.format(str(p.id), _c(C.CYAN, p.name), p.desc or ""))


# ---------------------------------------------------------------------------
# Task list (table)
# ---------------------------------------------------------------------------

def _plain_row(task: Task, project_name: Optional[str]) -> list[str]:
    """Uncolored row for width calculation."""
    return [
        str(task.id),
        PRIORITY_LABEL.get(task.priority, "normal"),
        task.status,
        _due_display(task),
        project_name or "-",
        task.title + ("  " + _recur_tag(task) if task.recur_pattern else ""),
    ]


def print_task_list(tasks: list[Task], project_map: dict[int, str]) -> None:
    if not tasks:
        print("No tasks.")
        return

    headers = ["ID", "PRI", "STATUS", "DUE", "PROJECT", "TITLE"]
    plain_rows = [
        _plain_row(t, project_map.get(t.project_id) if t.project_id else None)
        for t in tasks
    ]
    all_plain = [headers] + plain_rows
    widths = [max(len(r[i]) for r in all_plain) for i in range(len(headers))]

    # Print header
    header_cells = [_pad(_color_header(h), widths[i]) for i, h in enumerate(headers)]
    print("  ".join(header_cells))
    print("  ".join("-" * w for w in widths))

    # Print rows with color
    for task, plain in zip(tasks, plain_rows):
        proj_name = project_map.get(task.project_id) if task.project_id else None
        cells = [
            _pad(_color_id(plain[0]),                widths[0]),
            _pad(_color_priority(plain[1]),           widths[1]),
            _pad(_color_status(plain[2]),             widths[2]),
            _pad(_color_due(plain[3]),                widths[3]),
            _pad(_color_project(plain[4]),            widths[4]),
            _color_title(task.title, _recur_tag(task)),  # title is last — no pad needed
        ]
        print("  ".join(cells))


# ---------------------------------------------------------------------------
# Task tree
# ---------------------------------------------------------------------------

def print_task_tree(
    tasks: list[Task],
    project_map: dict[int, str],
    conn,
    indent: int = 0,
) -> None:
    from .tasks import get_children
    for task in tasks:
        prefix = "  " * indent
        due    = _due_display(task)
        pri    = PRIORITY_LABEL.get(task.priority, "normal")
        proj   = project_map.get(task.project_id, "-") if task.project_id else "-"
        recur  = _recur_tag(task)

        id_part    = _color_id(f"[{task.id}]")
        pri_part   = _color_priority(pri)
        sta_part   = _color_status(task.status)
        due_part   = _color_due(due)
        proj_part  = _color_project(proj)
        title_part = _color_title(task.title, recur)

        print(f"{prefix}{id_part} ({pri_part}/{sta_part}) {title_part}  due:{due_part}  project:{proj_part}")

        children = get_children(conn, task.id)
        if children:
            print_task_tree(children, project_map, conn, indent + 1)


# ---------------------------------------------------------------------------
# Task detail
# ---------------------------------------------------------------------------

def print_task_detail(task: Task, project_name: Optional[str], conn) -> None:
    from .tasks import get_children
    from .time_tracking import get_log
    pri = PRIORITY_LABEL.get(task.priority, "normal")
    print(f"ID:       {_color_id(str(task.id))}")
    print(f"Title:    {task.title}")
    print(f"Status:   {_color_status(task.status)}")
    print(f"Priority: {_color_priority(pri)}")
    print(f"Project:  {_color_project(project_name or '-')}")
    print(f"Due:      {_color_due(_due_display(task))}")
    if task.recur_pattern:
        print(f"Recur:    {_color_recur(_recur_tag(task))}  (period {task.period_start} → {task.period_end})")
    if task.notes:
        print(f"Notes:    {task.notes}")
    if task.gcal_event_id:
        print(f"GCal:     {task.gcal_event_id}")
    total_s = get_log(conn, task.id)["total_s"]
    if total_s > 0:
        print(f"Time logged: {format_duration(total_s)}  (todo log {task.id} for sessions)")
    print(f"Created:  {_c(C.DIM, task.created_at)}")

    children = get_children(conn, task.id)
    if children:
        print(f"\nSub-tasks ({len(children)}):")
        for c in children:
            cpri = PRIORITY_LABEL.get(c.priority, "normal")
            print(f"  {_color_id(f'[{c.id}]')} ({_color_priority(cpri)}/{_color_status(c.status)}) {c.title}")


# ---------------------------------------------------------------------------
# Stats
# ---------------------------------------------------------------------------

_SPARK = " ▁▂▃▄▅▆▇█"


def _spark(values: list[int]) -> str:
    top = max(values) if values else 0
    if not top:
        return _SPARK[1] * len(values)
    return "".join(_SPARK[max(1, round(8 * v / top))] if v else _SPARK[1] for v in values)


def _trend(now: int, before: int) -> str:
    d = now - before
    if d > 0:
        return _c(C.GREEN, f"+{d}")
    if d < 0:
        return _c(C.BRIGHT_RED, str(d))
    return _c(C.DIM, "±0")


def _pct(x) -> str:
    return "-" if x is None else f"{round(100 * x)}%"


def print_achievements(a: dict) -> None:
    c, st, p, q, b, t = (a["completed"], a["streak"], a["patterns"], a["quality"],
                         a["backlog"], a["time"])
    label = lambda s: _c(C.DIM, s.ljust(16))
    print(_color_section("=== Achievements ==="))
    print(f"  {label('Completed')}today {_c(C.GREEN, str(c['today']))}   "
          f"week {c['week']} ({_trend(c['week'], c['last_week'])} vs last)   "
          f"month {c['month']} ({_trend(c['month'], c['last_month'])} vs last)   "
          f"year {c['year']}   all time {c['all_time']}")
    print(f"  {label('Daily average')}{c['avg_per_day_7']:.1f} (7 days)   {c['avg_per_day_30']:.1f} (30 days)")
    print(f"  {label('Last 30 days')}{_c(C.GREEN, _spark(p['last_30']))}  "
          f"{p['active_days_30']}/30 active days")
    print()
    print(_color_section("=== Streak ==="))
    longest = f"{st['longest']} days" + (f" (ended {st['longest_end']:%-d %b %Y})" if st["longest_end"] else "")
    print(f"  {label('Current')}{_color_streak(st['current'])} days in a row with something done")
    print(f"  {label('Longest')}{longest}")
    if p["best_day"]:
        print(f"  {label('Best day')}{p['best_day'][1]} done on {p['best_day'][0]:%a %-d %b %Y}")
    if p["best_weekday"]:
        print(f"  {label('Best weekday')}{p['best_weekday'][0]}   "
              f"peak hour {p['peak_hour']:02d}:00-{(p['peak_hour'] + 1) % 24:02d}:00")
    print()
    print(_color_section("=== Quality ==="))
    on_time = f"{_pct(q['on_time'] / q['with_due']) if q['with_due'] else '-'} ({q['on_time']}/{q['with_due']} with a due date)"
    lead = "-" if q["median_lead_days"] is None else f"{q['median_lead_days']:.1f} days"
    print(f"  {label('Completion rate')}{_pct(q['completion_rate'])} of one-off tasks")
    print(f"  {label('On time')}{on_time}")
    print(f"  {label('Created -> done')}{lead} (median)")
    net = q["created_30"] - q["completed_30"]
    print(f"  {label('Last 30 days')}{q['created_30']} created, {q['completed_30']} completed "
          f"(backlog {'+' if net > 0 else ''}{net}),   {q['high_priority_done_30']} high-priority done")
    print()
    print(_color_section("=== Backlog ==="))
    overdue = _c(C.BRIGHT_RED, str(b["overdue"])) if b["overdue"] else "0"
    print(f"  {label('Open')}{b['pending']} pending, {overdue} overdue")
    if b["oldest"]:
        print(f"  {label('Oldest open')}{b['oldest'][0]} ({b['oldest'][1]} days)")
    print()
    print(_color_section("=== Time ==="))
    print(f"  {label('Tracked')}today {format_duration(t['today'])}   week {format_duration(t['week'])}   "
          f"month {format_duration(t['month'])}   avg/day {format_duration(round(t['avg_per_day_30']))} (30 days)")
    if t["sessions"]:
        print(f"  {label('Sessions')}{t['sessions']}, average {format_duration(t['avg_session'])}, "
              f"longest {format_duration(t['longest_session'][1])} ({t['longest_session'][0]})")
    if t["estimate_n"]:
        print(f"  {label('Estimates')}actual time is {t['estimate_ratio']:.1f}x the estimate "
              f"(median of {t['estimate_n']} tasks)")
    if t["top_tasks"]:
        print(f"  {label('Most time')}" + ",  ".join(f"{title} {format_duration(s)}" for title, s in t["top_tasks"][:3]))
    print()


def print_stats(conn, project_name: Optional[str] = None) -> None:
    from .stats import (
        get_achievement_stats, get_overall_stats, get_project_stats, get_streak_stats,
    )

    overall = get_overall_stats(conn)
    proj_rows = get_project_stats(conn)
    streaks = get_streak_stats(conn)

    if project_name:
        proj_rows = [r for r in proj_rows if r["name"] == project_name]

    from .tasks import get_project_by_name
    project = get_project_by_name(conn, project_name) if project_name else None
    print_achievements(get_achievement_stats(conn, project_id=project.id if project else None))

    # Overall
    print(_color_section("=== Overall ==="))
    overdue_str = _c(C.BRIGHT_RED, str(overall["overdue"])) if overall["overdue"] else str(overall["overdue"])
    print(f"  Tasks:      {overall['total']}  (pending: {overall['pending']}, done: {_c(C.GREEN, str(overall['done']))})")
    print(f"  Overdue:    {overdue_str}")
    print(f"  Time logged:{format_duration(overall['total_time_s']).rjust(10)}")
    print()

    # By project
    if proj_rows:
        print(_color_section("=== By Project ==="))
        headers = ["PROJECT", "PENDING", "DONE", "OVERDUE", "TIME"]
        plain_rows = [
            [r["name"], str(r["pending"]), str(r["done"]), str(r["overdue"]), format_duration(r["time_s"])]
            for r in proj_rows
        ]
        all_plain = [headers] + plain_rows
        widths = [max(len(row[i]) for row in all_plain) for i in range(len(headers))]

        header_cells = [_pad(_color_header(h), widths[i]) for i, h in enumerate(headers)]
        print("  ".join(header_cells))
        print("  ".join("-" * w for w in widths))
        for r, plain in zip(proj_rows, plain_rows):
            overdue_cell = _c(C.BRIGHT_RED, plain[3]) if r["overdue"] else plain[3]
            cells = [
                _pad(_color_project(plain[0]), widths[0]),
                _pad(plain[1],                 widths[1]),
                _pad(_c(C.GREEN, plain[2]) if r["done"] else plain[2], widths[2]),
                _pad(overdue_cell,             widths[3]),
                plain[4],
            ]
            print("  ".join(cells))
        print()

    # Streaks
    if streaks and (project_name is None or any(s["current_streak"] > 0 or s["total_completions"] > 0 for s in streaks)):
        print(_color_section("=== Recurrent Streaks ==="))
        headers = ["TASK", "PATTERN", "STREAK", "BEST", "TOTAL", "LAST DONE"]
        plain_rows = [
            [s["title"], s["pattern"], str(s["current_streak"]),
             str(s["best_streak"]), str(s["total_completions"]), s["last_completed"] or "-"]
            for s in streaks
        ]
        all_plain = [headers] + plain_rows
        widths = [max(len(row[i]) for row in all_plain) for i in range(len(headers))]

        header_cells = [_pad(_color_header(h), widths[i]) for i, h in enumerate(headers)]
        print("  ".join(header_cells))
        print("  ".join("-" * w for w in widths))
        for s, plain in zip(streaks, plain_rows):
            cells = [
                _pad(plain[0],                          widths[0]),
                _pad(_color_recur(plain[1]),             widths[1]),
                _pad(_color_streak(s["current_streak"]), widths[2]),
                _pad(_color_streak(s["best_streak"]),    widths[3]),
                _pad(plain[4],                          widths[4]),
                _c(C.DIM, plain[5]),
            ]
            print("  ".join(cells))
        print()


# ---------------------------------------------------------------------------
# Search results
# ---------------------------------------------------------------------------

def print_query_results(tasks: list, conn) -> None:
    from .tasks import get_task, list_projects
    if not tasks:
        print("No tasks match.")
        return
    pmap = {p.id: p.name for p in list_projects(conn)}
    parents: dict = {}
    for t in tasks:
        status = _c(C.GREEN, "done") if t.status == "done" else "    "
        extras = []
        if t.project_id:
            extras.append(_color_project(pmap.get(t.project_id, "")))
        if t.parent_id:
            if t.parent_id not in parents:
                parent = get_task(conn, t.parent_id)
                parents[t.parent_id] = parent.title if parent else ""
            extras.append(_c(C.DIM, f"in {parents[t.parent_id]}"))
        due = t.period_end if t.recur_pattern else t.due_date
        if due:
            extras.append(_c(C.DIM, f"due {due}"))
        if t.task_type:
            extras.append(_c(C.MAGENTA, t.task_type))
        title = _c(C.BOLD, t.title) if t.priority == 1 else t.title
        print(f"  {_color_id(str(t.id).rjust(4))}  {status}  {title}"
              + ("  " + "  ".join(extras) if extras else ""))
    print(_c(C.DIM, f"\n  {len(tasks)} match{'es' if len(tasks) != 1 else ''}"))


# ---------------------------------------------------------------------------
# History (what was done in a period)
# ---------------------------------------------------------------------------

def print_history(h, show_items: bool = True) -> None:
    from collections import Counter
    n, prev = len(h.items), h.previous_count
    delta = n - prev
    trend = f"{'+' if delta > 0 else ''}{delta} vs previous {h.period}" if prev or n else ""
    print(_color_section(f"=== {h.label} ==="))
    print(f"  {_c(C.GREEN, f'{n} done')}"
          + (f"  ({_c(C.DIM, trend)})" if trend else "")
          + f"   tracked {_c(C.BRIGHT_WHITE, format_duration(h.tracked_s))}")
    if not h.items:
        return

    if h.period == "year":
        by_month = Counter(i.when.month for i in h.items)
        top = max(by_month.values())
        print()
        for m in range(1, 13):
            if by_month[m]:
                bar = "#" * max(1, round(20 * by_month[m] / top))
                label = h.items[0].when.replace(month=m, day=1).strftime("%b")
                print(f"  {label}  {str(by_month[m]).rjust(4)}  {_c(C.GREEN, bar)}")
    by_project = Counter(i.project or "(no project)" for i in h.items)
    if len(by_project) > 1:
        print("  " + _c(C.DIM, "by project: ") + ", ".join(
            f"{_color_project(name)} {count}" for name, count in by_project.most_common()))
    if not show_items:
        return

    day = None
    for i in h.items:
        if i.when.date() != day:
            day = i.when.date()
            print()
            print(_c(C.BOLD, i.when.strftime("%a %-d %b")))
        extras = []
        if i.project:
            extras.append(_color_project(i.project))
        if i.kind == "recurrent":
            extras.append(_color_recur("recurrent"))
        if i.parent_title:
            extras.append(_c(C.DIM, f"in {i.parent_title}"))
        if i.time_s:
            extras.append(_c(C.DIM, format_duration(i.time_s)))
        tid = _color_id(f"#{i.task_id}") + " " if i.task_id else ""
        print(f"  {_c(C.DIM, i.when.strftime('%H:%M'))}  {tid}{i.title}"
              + ("  " + "  ".join(extras) if extras else ""))


# ---------------------------------------------------------------------------
# Time log
# ---------------------------------------------------------------------------

def print_log(task_id: int, conn) -> None:
    log = get_log(conn, task_id)
    from .tasks import get_task
    task = get_task(conn, task_id)
    print(f"Task {_color_id(str(task_id))}: {task.title if task else '?'}")
    print(f"Total time: {_c(C.BOLD + C.BRIGHT_WHITE, format_duration(log['total_s']))}  ({len(log['by_task'])} task(s) tracked)\n")
    for entry in log["by_task"]:
        print(f"  Task {_color_id(str(entry['task_id']))}: {entry['title']}")
        print(f"    Total: {_c(C.BRIGHT_WHITE, format_duration(entry['total_s']))}  ({len(entry['sessions'])} session(s))")
        for s in entry["sessions"]:
            dur = format_duration(s.duration_s or 0)
            print(f"      {_c(C.DIM, s.started_at[:19])}  ->  {_c(C.DIM, (s.stopped_at or '?')[:19])}  ({dur})")
        print()


def print_plan(plan: dict) -> None:
    """A stored daily plan (plan.py): summary, then the items in order."""
    print(f"Plan for {plan['day']}" + (f" ({plan['model']})" if plan.get("model") else ""))
    if plan.get("summary"):
        print(f"  {plan['summary']}")
    if not plan["items"]:
        print("  (no suggestions)")
    for n, it in enumerate(plan["items"], 1):
        print(f"  {n}. [{it['task_id']}] {it['title']}" + (f" - {it['reason']}" if it.get("reason") else ""))
