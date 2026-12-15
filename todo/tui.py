"""
TUI for my-todo — launch with `todo tui`.

Layout:
  ┌─ Header (title + timer) ─────────────────────────────┐
  ├─ Projects (22) ─┬─ Task table (rest) ─────────────────┤
  │                 │                                      │
  ├─────────────────┴──────────────────────────────────────┤
  │ Detail panel (4 lines)                                 │
  ├────────────────────────────────────────────────────────┤
  │ Footer (key bindings)                                  │
  └────────────────────────────────────────────────────────┘

Keys: n=new  d=done  e=edit  s=start  t=stop  x=delete  a=toggle-all  r=refresh  q=quit
"""

from datetime import date, datetime
from typing import Optional

from rich.text import Text
from textual import on
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import (
    Button, DataTable, Footer, Header,
    Input, Label, ListItem, ListView, Select, Static, TextArea,
)

from .date_picker import DatePickerScreen
from .db import get_connection, init_db
from .models import Project, Task
from .stats import get_overall_stats, get_project_stats, get_streak_stats
from .tasks import (
    create_project, create_task, delete_task, get_project_by_name, get_task,
    list_projects, list_tasks, mark_done, mark_undone, toggle_focus, update_task,
)
from .time_tracking import format_duration, get_active_session, get_log, start_timer, stop_timer


# ---------------------------------------------------------------------------
# Rich Text helpers for DataTable cells
# ---------------------------------------------------------------------------

def _pri_cell(pri: str) -> Text:
    if pri == "high":
        return Text("high", style="bold red")
    if pri == "low":
        return Text("low", style="dim")
    return Text("normal")


def _status_cell(status: str) -> Text:
    if status == "done":
        return Text("done", style="green")
    return Text(status)


def _due_cell(due: str) -> Text:
    if "OVERDUE" in due:
        return Text(due, style="bold bright_red")
    if due == "-":
        return Text("-", style="dim")
    return Text(due, style="bright_white")


def _title_cell(task: Task, active_task_id: Optional[int] = None) -> Text:
    t = Text(task.title)
    if task.focused:
        t.append("  ★", style="bold yellow")
    if task.recur_pattern:
        t.append(f"  [{task.recur_pattern}]", style="magenta")
    if active_task_id is not None and task.id == active_task_id:
        t.append("  ⏱", style="bold yellow")
    return t


def _due_str(task: Task) -> str:
    """Plain string version for detail panel."""
    if task.recur_pattern:
        d = task.period_end or ""
        if d and date.fromisoformat(d) < date.today():
            return f"{d} OVERDUE"
        return d or "-"
    if task.due_date:
        if date.fromisoformat(task.due_date) < date.today():
            return f"{task.due_date} OVERDUE"
        return task.due_date
    return "-"


# ---------------------------------------------------------------------------
# Modal: Task form (New / Edit)
# ---------------------------------------------------------------------------

class TaskFormScreen(ModalScreen):
    """Create or edit a task."""

    DEFAULT_CSS = """
    TaskFormScreen {
        align: center middle;
    }
    #form-dialog {
        width: 64;
        height: auto;
        background: $surface;
        border: double $accent;
        padding: 1 2;
    }
    #form-title {
        text-align: center;
        text-style: bold;
        color: $accent;
        margin-bottom: 1;
    }
    .field-label {
        color: $text-muted;
        margin-top: 1;
    }
    #form-buttons {
        margin-top: 2;
        height: 3;
        align: center middle;
    }
    #form-buttons Button {
        margin: 0 1;
    }
    .due-row {
        height: 3;
    }
    .due-row Input {
        width: 1fr;
    }
    .due-row Button {
        width: 8;
        min-width: 8;
        margin-left: 1;
    }
    #inp-notes {
        height: 8;
    }
    """

    def __init__(
        self,
        task: Optional[Task] = None,
        projects: Optional[list[Project]] = None,
        project_name: Optional[str] = None,
        **kwargs,
    ):
        super().__init__(**kwargs)
        self._edit_task = task
        self._projects = projects or []
        self._project_name = project_name

    def compose(self) -> ComposeResult:
        t = self._edit_task
        heading = f"Edit Task [{t.id}]" if t else "New Task"

        # Build project options: (display, value) pairs; value is the name string
        proj_options = [(p.name, p.name) for p in self._projects]

        with Vertical(id="form-dialog"):
            yield Label(heading, id="form-title")

            yield Label("Title *", classes="field-label")
            yield Input(value=t.title if t else "", placeholder="Task title", id="inp-title")

            yield Label("Project", classes="field-label")
            yield Select(
                proj_options,
                prompt="(none)",
                allow_blank=True,
                value=self._project_name if self._project_name else Select.NULL,
                id="inp-project",
            )

            yield Label("Priority  1=high  2=normal  3=low", classes="field-label")
            yield Input(
                value=str(t.priority if t else 2),
                placeholder="2",
                id="inp-priority",
            )

            yield Label("Due date  YYYY-MM-DD  (F4 = calendar)", classes="field-label")
            with Horizontal(classes="due-row"):
                yield Input(
                    value=t.due_date or "" if t else "",
                    placeholder="2026-03-29",
                    id="inp-due",
                )
                yield Button("📅", id="btn-pick-due")

            yield Label("Recur  daily / weekly / Nd  (optional)", classes="field-label")
            yield Input(
                value=t.recur_pattern or "" if t else "",
                placeholder="daily",
                id="inp-recur",
            )

            yield Label("Notes (optional)  —  Enter inserts newline; Tab moves focus", classes="field-label")
            yield TextArea(
                text=(t.notes or "") if t else "",
                id="inp-notes",
                tab_behavior="focus",
                soft_wrap=True,
            )

            with Horizontal(id="form-buttons"):
                yield Button("Save", variant="primary", id="btn-save")
                yield Button("Cancel", id="btn-cancel")

    @on(Button.Pressed, "#btn-save")
    def _save(self) -> None:
        title = self.query_one("#inp-title", Input).value.strip()
        if not title:
            self.notify("Title is required", severity="error")
            return
        try:
            priority = int(self.query_one("#inp-priority", Input).value.strip() or "2")
            if priority not in (1, 2, 3):
                raise ValueError
        except ValueError:
            self.notify("Priority must be 1, 2, or 3", severity="error")
            return

        proj_val = self.query_one("#inp-project", Select).value
        project = proj_val if proj_val is not Select.NULL else None

        self.dismiss({
            "title":    title,
            "project":  project,
            "priority": priority,
            "due":      self.query_one("#inp-due", Input).value.strip() or None,
            "recur":    self.query_one("#inp-recur", Input).value.strip() or None,
            "notes":    self.query_one("#inp-notes", TextArea).text.strip() or None,
        })

    @on(Button.Pressed, "#btn-cancel")
    def _cancel(self) -> None:
        self.dismiss(None)

    @on(Button.Pressed, "#btn-pick-due")
    def _on_pick_due(self) -> None:
        self._open_date_picker()

    def _open_date_picker(self) -> None:
        text = self.query_one("#inp-due", Input).value.strip()
        seed: Optional[date] = None
        if text:
            try:
                seed = date.fromisoformat(text)
            except ValueError:
                pass

        def _on_pick(result):
            if result is None:
                return  # cancelled — leave Input untouched
            self.query_one("#inp-due", Input).value = result

        self.app.push_screen(DatePickerScreen(initial=seed), _on_pick)

    def on_key(self, event) -> None:
        if event.key == "escape":
            self.dismiss(None)
        elif event.key == "f4":
            self._open_date_picker()


# ---------------------------------------------------------------------------
# Modal: Confirm dialog
# ---------------------------------------------------------------------------

class ConfirmScreen(ModalScreen):
    """Yes / No confirmation."""

    DEFAULT_CSS = """
    ConfirmScreen {
        align: center middle;
    }
    #confirm-dialog {
        width: 54;
        height: auto;
        background: $surface;
        border: double $error;
        padding: 1 2;
        align: center middle;
    }
    #confirm-msg {
        text-align: center;
        margin-bottom: 1;
    }
    #confirm-buttons {
        height: 3;
        align: center middle;
    }
    #confirm-buttons Button {
        margin: 0 1;
    }
    """

    def __init__(self, message: str, **kwargs):
        super().__init__(**kwargs)
        self._message = message

    def compose(self) -> ComposeResult:
        with Vertical(id="confirm-dialog"):
            yield Label(self._message, id="confirm-msg")
            with Horizontal(id="confirm-buttons"):
                yield Button("Yes", variant="error", id="btn-yes")
                yield Button("No", id="btn-no")

    @on(Button.Pressed, "#btn-yes")
    def _yes(self) -> None:
        self.dismiss(True)

    @on(Button.Pressed, "#btn-no")
    def _no(self) -> None:
        self.dismiss(False)

    def on_key(self, event) -> None:
        if event.key == "escape":
            self.dismiss(False)


# ---------------------------------------------------------------------------
# Modal: New project form
# ---------------------------------------------------------------------------

class ProjectFormScreen(ModalScreen):
    """Create a new project."""

    DEFAULT_CSS = """
    ProjectFormScreen {
        align: center middle;
    }
    #proj-dialog {
        width: 56;
        height: auto;
        background: $surface;
        border: double $accent;
        padding: 1 2;
    }
    #proj-title {
        text-align: center;
        text-style: bold;
        color: $accent;
        margin-bottom: 1;
    }
    .field-label {
        color: $text-muted;
        margin-top: 1;
    }
    #proj-buttons {
        margin-top: 2;
        height: 3;
        align: center middle;
    }
    #proj-buttons Button {
        margin: 0 1;
    }
    """

    def compose(self) -> ComposeResult:
        with Vertical(id="proj-dialog"):
            yield Label("New Project", id="proj-title")
            yield Label("Name *", classes="field-label")
            yield Input(placeholder="Project name", id="inp-proj-name")
            yield Label("Description (optional)", classes="field-label")
            yield Input(placeholder="Short description", id="inp-proj-desc")
            with Horizontal(id="proj-buttons"):
                yield Button("Save", variant="primary", id="btn-proj-save")
                yield Button("Cancel", id="btn-proj-cancel")

    @on(Button.Pressed, "#btn-proj-save")
    def _save(self) -> None:
        name = self.query_one("#inp-proj-name", Input).value.strip()
        if not name:
            self.notify("Name is required", severity="error")
            return
        desc = self.query_one("#inp-proj-desc", Input).value.strip() or None
        self.dismiss({"name": name, "desc": desc})

    @on(Button.Pressed, "#btn-proj-cancel")
    def _cancel(self) -> None:
        self.dismiss(None)

    def on_key(self, event) -> None:
        if event.key == "escape":
            self.dismiss(None)


# ---------------------------------------------------------------------------
# Stats screen
# ---------------------------------------------------------------------------

class StatsScreen(ModalScreen):
    """Full-screen statistics overlay."""

    DEFAULT_CSS = """
    StatsScreen {
        align: center middle;
    }
    #stats-dialog {
        width: 80;
        height: auto;
        max-height: 90vh;
        background: $surface;
        border: double $accent;
        padding: 1 2;
    }
    #stats-title {
        text-align: center;
        text-style: bold;
        color: $accent;
        margin-bottom: 1;
    }
    #stats-body {
        height: auto;
    }
    #stats-close {
        margin-top: 1;
        width: 100%;
        align: center middle;
        height: 3;
    }
    """

    def __init__(self, conn, **kwargs):
        super().__init__(**kwargs)
        self._conn = conn

    @staticmethod
    def _rpad(markup: str, plain_val: str, width: int, align: str = "<") -> str:
        """Pad markup string to `width` based on plain_val display length."""
        pad = max(0, width - len(plain_val))
        spaces = " " * pad
        if align == ">":
            return spaces + markup
        return markup + spaces

    def _build_content(self) -> str:
        overall = get_overall_stats(self._conn)
        proj_rows = get_project_stats(self._conn)
        streaks = get_streak_stats(self._conn)

        lines: list[str] = []

        # Overall
        lines.append("[bold blue]=== Overall ===[/bold blue]")
        overdue = overall["overdue"]
        overdue_s = f"[bright_red]{overdue}[/bright_red]" if overdue else str(overdue)
        lines.append(
            f"  Tasks: {overall['total']}  "
            f"(pending: {overall['pending']}, done: [green]{overall['done']}[/green])"
        )
        lines.append(f"  Overdue: {overdue_s}")
        lines.append(f"  Time logged: {format_duration(overall['total_time_s'])}")
        lines.append("")

        # By project
        if proj_rows:
            lines.append("[bold blue]=== By Project ===[/bold blue]")
            col_w = max(len(r["name"]) for r in proj_rows)
            header = f"  {'PROJECT':<{col_w}}  {'PENDING':>7}  {'DONE':>6}  {'OVERDUE':>7}  TIME"
            lines.append(f"[bold]{header}[/bold]")
            lines.append("  " + "-" * (col_w + 36))
            for r in proj_rows:
                plain_od   = str(r["overdue"])
                plain_done = str(r["done"])
                od     = f"[bright_red]{plain_od}[/bright_red]"   if r["overdue"] else plain_od
                done_s = f"[green]{plain_done}[/green]"           if r["done"]    else plain_done
                lines.append(
                    f"  [cyan]{r['name']:<{col_w}}[/cyan]"
                    f"  {r['pending']:>7}"
                    f"  {self._rpad(done_s, plain_done, 6, '>')}"
                    f"  {self._rpad(od, plain_od, 7, '>')}"
                    f"  {format_duration(r['time_s'])}"
                )
            lines.append("")

        # Streaks
        if streaks:
            lines.append("[bold blue]=== Recurrent Streaks ===[/bold blue]")
            t_w = max(len(s["title"]) for s in streaks)
            header = f"  {'TASK':<{t_w}}  {'PATTERN':>8}  {'STREAK':>6}  {'BEST':>4}  {'TOTAL':>5}  LAST DONE"
            lines.append(f"[bold]{header}[/bold]")
            lines.append("  " + "-" * (t_w + 42))
            for s in streaks:
                cur = s["current_streak"]
                plain_cur = str(cur)
                if cur >= 7:
                    streak_s = f"[bold green]{cur}[/bold green]"
                elif cur > 0:
                    streak_s = f"[yellow]{cur}[/yellow]"
                else:
                    streak_s = f"[dim]{cur}[/dim]"

                best = s["best_streak"]
                plain_best = str(best)
                best_s = f"[bold green]{best}[/bold green]" if best >= 7 else plain_best

                last = s["last_completed"] or "-"
                lines.append(
                    f"  {s['title']:<{t_w}}"
                    f"  [magenta]{s['pattern']:>8}[/magenta]"
                    f"  {self._rpad(streak_s, plain_cur, 6, '>')}"
                    f"  {self._rpad(best_s, plain_best, 4, '>')}"
                    f"  {s['total_completions']:>5}"
                    f"  [dim]{last}[/dim]"
                )

        return "\n".join(lines)

    def compose(self) -> ComposeResult:
        with Vertical(id="stats-dialog"):
            yield Label("Statistics", id="stats-title")
            yield Static(self._build_content(), id="stats-body", markup=True)
            with Horizontal(id="stats-close"):
                yield Button("Close", variant="primary", id="btn-close")

    @on(Button.Pressed, "#btn-close")
    def _close(self) -> None:
        self.dismiss(None)

    def on_key(self, event) -> None:
        if event.key in ("escape", "q", "S"):
            self.dismiss(None)


# ---------------------------------------------------------------------------
# Main TUI App
# ---------------------------------------------------------------------------

class TodoApp(App):
    """my-todo TUI"""

    TITLE = "my-todo"
    SUB_TITLE = ""

    CSS = """
    Screen {
        layout: vertical;
    }
    #main-area {
        layout: horizontal;
        height: 1fr;
    }
    #project-list {
        width: 22;
        border: solid $primary-darken-2;
        padding: 0;
    }
    #task-table {
        width: 1fr;
        border: solid $primary-darken-2;
    }
    #detail {
        height: 12;
        border: solid $primary-darken-2;
        padding: 0 1;
        background: $boost;
    }
    """

    BINDINGS = [
        Binding("n", "new_task",       "New",     show=True),
        Binding("d", "mark_done",      "Done",    show=True),
        Binding("u", "mark_undone",    "Un-done", show=True),
        Binding("e", "edit_task",      "Edit",    show=True),
        Binding("f", "toggle_focus",   "Focus ★", show=True),
        Binding("s", "start_timer",    "Start ⏱", show=True),
        Binding("t", "stop_timer",     "Stop ⏱",  show=True),
        Binding("x", "delete_task",    "Delete",  show=True),
        Binding("a", "toggle_all",     "All",     show=True),
        Binding("S", "show_stats",     "Stats",   show=True),
        Binding("r", "refresh",        "Refresh", show=False),
        Binding("q", "quit",           "Quit",    show=True),
        Binding("h", "focus_projects", "←",          show=False),
        Binding("l", "focus_tasks",    "→",          show=False),
        Binding("j", "cursor_down",    "↓",          show=False),
        Binding("k", "cursor_up",      "↑",          show=False),
        Binding("P", "new_project",    "New project", show=True),
        Binding("f1", "go_dashboard",  "dashboard",  show=True),
        Binding("f2", "go_tasks",      "tasks",      show=False),
        Binding("f3", "go_study",      "study",      show=True),
    ]

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self._conn = None
        self._tasks: list[Task] = []
        self._projects: list[Project] = []
        self._selected_project_id: Optional[int] = None
        self._focus_view: bool = False
        self._show_all: bool = False

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        with Horizontal(id="main-area"):
            yield ListView(id="project-list")
            yield DataTable(id="task-table", cursor_type="row", zebra_stripes=True)
        yield Static("", id="detail", markup=True)
        yield Footer()

    async def on_mount(self) -> None:
        self._conn = get_connection()
        init_db(self._conn)

        table = self.query_one("#task-table", DataTable)
        table.add_column("ID",      width=4,  key="id")
        table.add_column("PRI",     width=7,  key="pri")
        table.add_column("STATUS",  width=8,  key="status")
        table.add_column("DUE",     width=18, key="due")
        table.add_column("PROJECT", width=12, key="project")
        table.add_column("TITLE",             key="title")

        await self._refresh_projects()
        self._refresh_tasks()
        self.set_interval(1.0, self._tick)

    # ------------------------------------------------------------------
    # Data refresh
    # ------------------------------------------------------------------

    async def _refresh_projects(self) -> None:
        self._projects = list_projects(self._conn)
        lv = self.query_one("#project-list", ListView)
        await lv.clear()
        lv.append(ListItem(Label("★ All projects"), id="proj-all"))
        lv.append(ListItem(Label("★ Focus"), id="proj-focus"))
        for p in self._projects:
            lv.append(ListItem(Label(p.name), id=f"proj-{p.id}"))

    def _refresh_tasks(self) -> None:
        status_filter = None if self._show_all else "pending"
        self._tasks = list_tasks(
            self._conn,
            project_id=self._selected_project_id,
            status=status_filter,
            parent_id=-1,
            focused=True if self._focus_view else None,
        )
        table = self.query_one("#task-table", DataTable)
        prev_row = table.cursor_row

        table.clear()
        pmap = {p.id: p.name for p in self._projects}
        session = get_active_session(self._conn)
        active_id = session.task_id if session else None

        for task in self._tasks:
            due = _due_str(task)
            proj = pmap.get(task.project_id, "-") if task.project_id else "-"
            pri_label = {1: "high", 2: "normal", 3: "low"}.get(task.priority, "normal")
            table.add_row(
                Text(str(task.id), style="dim bold"),
                _pri_cell(pri_label),
                _status_cell(task.status),
                _due_cell(due),
                Text(proj, style="cyan"),
                _title_cell(task, active_id),
                key=str(task.id),
            )

        if self._tasks:
            table.move_cursor(row=min(prev_row, len(self._tasks) - 1))
        self._update_detail()

    # ------------------------------------------------------------------
    # Detail panel
    # ------------------------------------------------------------------

    def _get_selected_task(self) -> Optional[Task]:
        table = self.query_one("#task-table", DataTable)
        row = table.cursor_row
        if not self._tasks or row < 0 or row >= len(self._tasks):
            return None
        return self._tasks[row]

    def _update_detail(self) -> None:
        task = self._get_selected_task()
        panel = self.query_one("#detail", Static)
        if not task:
            panel.update("[dim]No tasks[/dim]")
            return

        pmap = {p.id: p.name for p in self._projects}
        proj = pmap.get(task.project_id, "-") if task.project_id else "-"
        due  = _due_str(task)

        pri_markup = {
            1: "[bold red]high[/bold red]",
            2: "normal",
            3: "[dim]low[/dim]",
        }.get(task.priority, "normal")

        due_markup = (
            f"[bold bright_red]{due}[/bold bright_red]"
            if "OVERDUE" in due
            else f"[bright_white]{due}[/bright_white]"
        )

        status_markup = (
            "[green]done[/green]" if task.status == "done" else task.status
        )

        recur_markup = (
            f"  [magenta]\\[{task.recur_pattern}][/magenta]"
            if task.recur_pattern else ""
        )

        lines = [
            f"[bold]\\[{task.id}][/bold] {task.title}{recur_markup}",
            f"Project: [cyan]{proj}[/cyan]  │  Priority: {pri_markup}  │  Status: {status_markup}  │  Due: {due_markup}",
        ]
        total_s = get_log(self._conn, task.id)["total_s"]
        if total_s > 0:
            lines.append(
                f"Time logged: [bold yellow]{format_duration(total_s)}[/bold yellow]"
            )
        if task.notes:
            lines.append(f"[dim]{task.notes}[/dim]")

        panel.update("\n".join(lines))

    # ------------------------------------------------------------------
    # Timer tick
    # ------------------------------------------------------------------

    def _tick(self) -> None:
        session = get_active_session(self._conn)
        new_active_id = session.task_id if session else None

        if session:
            started = datetime.fromisoformat(session.started_at)
            elapsed = int((datetime.utcnow() - started).total_seconds())
            h = elapsed // 3600
            m = (elapsed % 3600) // 60
            s = elapsed % 60
            task = get_task(self._conn, session.task_id)
            label = task.title if task else f"task {session.task_id}"
            self.sub_title = f"⏱ {h:02d}:{m:02d}:{s:02d}  —  {label}"
        else:
            self.sub_title = ""

        # Refresh table when active session changes so ⏱ indicator appears/disappears
        if new_active_id != getattr(self, "_last_active_id", -1):
            self._last_active_id = new_active_id
            self._refresh_tasks()

    # ------------------------------------------------------------------
    # Event handlers
    # ------------------------------------------------------------------

    @on(ListView.Highlighted)
    def _on_project_highlighted(self, event: ListView.Highlighted) -> None:
        if event.item is None:
            return
        item_id = event.item.id or ""
        if item_id == "proj-focus":
            self._focus_view = True
            self._selected_project_id = None
        elif item_id == "proj-all":
            self._focus_view = False
            self._selected_project_id = None
        elif item_id.startswith("proj-"):
            self._focus_view = False
            try:
                self._selected_project_id = int(item_id.removeprefix("proj-"))
            except ValueError:
                pass
        self._refresh_tasks()

    @on(DataTable.RowHighlighted)
    def _on_row_highlighted(self, event: DataTable.RowHighlighted) -> None:
        self._update_detail()

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------

    def action_focus_projects(self) -> None:
        self.query_one("#project-list", ListView).focus()

    def action_focus_tasks(self) -> None:
        self.query_one("#task-table", DataTable).focus()

    def action_cursor_down(self) -> None:
        focused = self.focused
        if isinstance(focused, (DataTable, ListView)):
            focused.action_cursor_down()

    def action_cursor_up(self) -> None:
        focused = self.focused
        if isinstance(focused, (DataTable, ListView)):
            focused.action_cursor_up()

    def action_new_project(self) -> None:
        async def handle(data: Optional[dict]) -> None:
            if not data:
                return
            try:
                proj = create_project(self._conn, name=data["name"], desc=data["desc"])
                self.notify(f"Created project '{proj.name}'")
                await self._refresh_projects()
            except Exception as e:
                self.notify(str(e), severity="error")

        self.push_screen(ProjectFormScreen(), handle)

    def action_show_stats(self) -> None:
        self.push_screen(StatsScreen(self._conn))

    async def action_refresh(self) -> None:
        await self._refresh_projects()
        self._refresh_tasks()
        self.notify("Refreshed")

    def action_go_dashboard(self) -> None:
        self.exit("dashboard")

    def action_go_tasks(self) -> None:
        # already here — no-op
        pass

    def action_go_study(self) -> None:
        self.exit("study")

    def action_toggle_all(self) -> None:
        self._show_all = not self._show_all
        self._refresh_tasks()
        self.notify("Showing all tasks" if self._show_all else "Showing pending only")

    def action_toggle_focus(self) -> None:
        task = self._get_selected_task()
        if not task:
            self.notify("No task selected", severity="warning")
            return
        updated = toggle_focus(self._conn, task.id)
        if updated.focused:
            self.notify(f"'{task.title}' added to focus")
        else:
            self.notify(f"'{task.title}' removed from focus")
        self._refresh_tasks()

    def action_mark_done(self) -> None:
        task = self._get_selected_task()
        if not task:
            self.notify("No task selected", severity="warning")
            return
        next_task = mark_done(self._conn, task.id)
        if next_task:
            self.notify(f"Done! Next: {next_task.period_start} → {next_task.period_end}")
        else:
            self.notify(f"'{task.title}' marked done")
        self._refresh_tasks()

    def action_mark_undone(self) -> None:
        task = self._get_selected_task()
        if not task:
            self.notify("No task selected", severity="warning")
            return
        if task.status == "pending":
            self.notify(f"'{task.title}' is already pending")
            return
        mark_undone(self._conn, task.id)
        self.notify(f"'{task.title}' reverted to pending")
        self._refresh_tasks()

    def action_start_timer(self) -> None:
        task = self._get_selected_task()
        if not task:
            self.notify("No task selected", severity="warning")
            return
        stopped_id = start_timer(self._conn, task.id)
        if stopped_id is not None:
            stopped = get_task(self._conn, stopped_id)
            if stopped:
                self.notify(f"Auto-stopped '{stopped.title}'")
        self.notify(f"Timer started for '{task.title}'")

    def action_stop_timer(self) -> None:
        try:
            task_id, duration_s = stop_timer(self._conn)
            task = get_task(self._conn, task_id)
            title = task.title if task else f"task {task_id}"
            self.notify(f"Stopped '{title}': {format_duration(duration_s)}")
        except ValueError as e:
            self.notify(str(e), severity="warning")

    def action_new_task(self) -> None:
        def handle(data: Optional[dict]) -> None:
            if not data:
                return
            proj_id = None
            if data["project"]:
                p = get_project_by_name(self._conn, data["project"])
                if p is None:
                    self.notify(f"Project '{data['project']}' not found", severity="error")
                    return
                proj_id = p.id
            try:
                task = create_task(
                    self._conn,
                    title=data["title"],
                    project_id=proj_id,
                    priority=data["priority"],
                    due_date=data["due"],
                    recur_pattern=data["recur"],
                    notes=data["notes"],
                )
                self.notify(f"Created [{task.id}] '{task.title}'")
                self._refresh_tasks()
            except ValueError as e:
                self.notify(str(e), severity="error")

        pmap = {p.id: p.name for p in self._projects}
        default_project = pmap.get(self._selected_project_id) if self._selected_project_id else None
        self.push_screen(
            TaskFormScreen(projects=self._projects, project_name=default_project),
            handle,
        )

    def action_edit_task(self) -> None:
        task = self._get_selected_task()
        if not task:
            self.notify("No task selected", severity="warning")
            return
        pmap = {p.id: p.name for p in self._projects}

        def handle(data: Optional[dict]) -> None:
            if not data:
                return
            fields: dict = {}
            if data["title"]:
                fields["title"] = data["title"]
            if data["notes"] is not None:
                fields["notes"] = data["notes"]
            if data["due"] is not None:
                fields["due_date"] = data["due"]
            if data["priority"]:
                fields["priority"] = data["priority"]
            if data["project"] is not None:
                p = get_project_by_name(self._conn, data["project"])
                if p:
                    fields["project_id"] = p.id
                elif data["project"]:
                    self.notify(f"Project '{data['project']}' not found", severity="error")
                    return
            if fields:
                update_task(self._conn, task.id, **fields)
                self.notify(f"Updated [{task.id}] '{task.title}'")
                self._refresh_tasks()

        self.push_screen(
            TaskFormScreen(
                task=task,
                projects=self._projects,
                project_name=pmap.get(task.project_id),
            ),
            handle,
        )

    def action_delete_task(self) -> None:
        task = self._get_selected_task()
        if not task:
            self.notify("No task selected", severity="warning")
            return

        def handle(confirmed: bool) -> None:
            if confirmed:
                delete_task(self._conn, task.id)
                self.notify(f"Deleted '{task.title}'")
                self._refresh_tasks()

        self.push_screen(
            ConfirmScreen(f"Delete [{task.id}] '{task.title}'?"),
            handle,
        )


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def run_tui() -> None:
    app = TodoApp()
    app.run()
