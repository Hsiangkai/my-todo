"""Read-only Textual dashboard combining tasks and study progress."""

from __future__ import annotations

import sqlite3
from datetime import date
from typing import Optional

from rich.text import Text
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.widgets import DataTable, Footer, Header, Static

from .dashboard import (
    get_active_timer,
    get_focused_tasks,
    get_in_progress_topics,
    get_subject_summaries,
)
from .study.loader import default_plans_dir, load_all_subjects
from .study.models import Subject
from .study.progress import update_status as study_update_status
from .study.todo_link import push_topic
from .tasks import auto_focus_overdue, mark_done, toggle_focus
from .time_tracking import format_duration, start_timer, stop_timer

TASK_TABLES = {"focus-table"}
STUDY_TABLE = "study-table"
SUBJECTS_TABLE = "subjects-table"


def _bar(percent: int, width: int = 8) -> str:
    filled = round(percent / 100 * width)
    return "█" * filled + "░" * (width - filled)


def _due_cell(task) -> Text:
    if not task.due_date:
        return Text("-", style="dim")
    today_iso = date.today().isoformat()
    if task.due_date < today_iso:
        return Text(f"{task.due_date} [OVERDUE]", style="bold bright_red")
    if task.due_date == today_iso:
        return Text(task.due_date, style="yellow")
    return Text(task.due_date)


class DashboardApp(App):
    """Single-screen overview: tasks + focus + study + subjects."""

    CSS = """
    Screen { layout: vertical; }

    #timer-bar {
        height: 1;
        padding: 0 1;
        background: $primary 30%;
    }

    #grid {
        layout: horizontal;
        height: 1fr;
    }

    .col {
        layout: vertical;
        width: 1fr;
        padding: 1;
    }

    .panel-title {
        text-style: bold;
        color: $accent;
        padding: 0;
        margin-top: 1;
    }
    .panel-title-first {
        text-style: bold;
        color: $accent;
        padding: 0;
    }

    DataTable {
        height: auto;
        max-height: 12;
    }
    """

    BINDINGS = [
        Binding("f1", "go_dashboard", "dashboard", show=False),
        Binding("f2", "go_tasks", "tasks-tui", show=True),
        Binding("f3", "go_study", "study-tui", show=True),
        # NB: Enter on a row-cursor DataTable fires DataTable.RowSelected
        # rather than this binding — see on_data_table_row_selected. The
        # binding is kept so the footer advertises the key.
        Binding("enter", "open_subject", "open subject", show=True),
        Binding("d", "do_done", "done", show=True),
        Binding("s", "do_start_timer", "start", show=True),
        Binding("S", "do_stop_timer", "stop", show=True),
        Binding("f", "do_toggle_focus", "focus", show=True),
        Binding("p", "do_push_topic", "push→todo", show=True),
        Binding("j", "cursor_down", "down", show=False),
        Binding("k", "cursor_up", "up", show=False),
        Binding("r", "refresh", "refresh", show=True),
        Binding("q", "quit", "quit", show=True),
    ]

    def __init__(
        self,
        conn: sqlite3.Connection,
        subjects: list[Subject],
    ) -> None:
        super().__init__()
        self._conn = conn
        self._subjects = subjects

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        yield Static(id="timer-bar")
        with Horizontal(id="grid"):
            with Vertical(classes="col"):
                yield Static(id="focus-title", classes="panel-title-first")
                yield DataTable(id="focus-table", cursor_type="row", zebra_stripes=True)
            with Vertical(classes="col"):
                yield Static(id="study-title", classes="panel-title-first")
                yield DataTable(id="study-table", cursor_type="row", zebra_stripes=True)
                yield Static(id="subjects-title", classes="panel-title")
                yield DataTable(id="subjects-table", cursor_type="row", zebra_stripes=True)
        yield Footer()

    def on_mount(self) -> None:
        self.title = "my-todo Dashboard"
        self.sub_title = date.today().isoformat()
        # Promote overdue → focused so the FOCUSED panel is the source
        # of truth for "what needs my attention".
        auto_focus_overdue(self._conn)
        self._render_all()
        self.set_interval(1.0, self._render_timer_only)

    # --- rendering -----------------------------------------------------------

    def _render_all(self) -> None:
        # Refresh-time policy: any task that became overdue since last
        # render should also get auto-focused.
        auto_focus_overdue(self._conn)
        self._render_timer_only()
        self._render_focus()
        self._render_study()
        self._render_subjects()

    def _render_timer_only(self) -> None:
        info = get_active_timer(self._conn)
        bar = self.query_one("#timer-bar", Static)
        if info is None:
            bar.update("[dim]⏱  No timer running[/dim]")
        else:
            bar.update(
                f"[bold yellow]⏱  Timer:[/bold yellow] "
                f"{info.task_title}  →  {format_duration(info.duration_s)}"
            )

    def _render_focus(self) -> None:
        rows = get_focused_tasks(self._conn)
        self.query_one("#focus-title", Static).update(
            f"[bold]FOCUSED[/bold]  ({len(rows)})"
        )
        table = self.query_one("#focus-table", DataTable)
        table.clear(columns=True)
        table.add_columns("", "TITLE", "DUE", "PROJECT")
        if not rows:
            table.add_row(
                "", Text("Nothing starred.", style="dim"), "", "",
            )
            return
        proj_map = self._project_map()
        for t in rows:
            marker = (
                Text("! ", style="bold red") + Text("★", style="yellow")
                if t.priority == 1
                else Text("★", style="yellow")
            )
            table.add_row(
                marker,
                t.title,
                _due_cell(t),
                proj_map.get(t.project_id, "-") if t.project_id else "-",
                key=str(t.id),
            )

    def _render_study(self) -> None:
        rows = get_in_progress_topics(self._conn, self._subjects)
        self.query_one("#study-title", Static).update(
            f"[bold]STUDY — IN PROGRESS[/bold]  ({len(rows)})"
        )
        table = self.query_one("#study-table", DataTable)
        table.clear(columns=True)
        table.add_columns("", "TOPIC", "PROGRESS")
        if not rows:
            table.add_row("", Text("No topics in progress.", style="dim"), "")
            return
        for r in rows:
            over = r.current_session_days > r.estimated_days
            elapsed_str = (
                f"[red]{r.current_session_days:.1f}d[/red]"
                if over else f"{r.current_session_days:.1f}d"
            )
            est_str = f"[dim]/ {r.estimated_days}d est[/dim]"
            table.add_row(
                Text("◐", style="yellow"),
                Text.from_markup(
                    f"{r.topic_title}  [dim]({r.subject_title})[/dim]"
                ),
                Text.from_markup(f"{elapsed_str} {est_str}"),
                key=r.topic_id,
            )

    def _render_subjects(self) -> None:
        rows = get_subject_summaries(self._conn, self._subjects)
        self.query_one("#subjects-title", Static).update("[bold]SUBJECTS[/bold]")
        table = self.query_one("#subjects-table", DataTable)
        table.clear(columns=True)
        table.add_columns("SUBJECT", "PROGRESS", "DONE")
        if not rows:
            table.add_row(Text("No curricula loaded.", style="dim"), "", "")
            return
        for s in rows:
            table.add_row(
                s.title,
                Text.from_markup(f"[cyan]{_bar(s.percent)}[/cyan] {s.percent}%"),
                f"{s.done}/{s.total}",
                key=s.id,
            )

    def _project_map(self) -> dict[int, str]:
        rows = self._conn.execute("SELECT id, name FROM projects").fetchall()
        return {r["id"]: r["name"] for r in rows}

    # --- focus / selection helpers ------------------------------------------

    def _focused_table_id(self) -> Optional[str]:
        f = self.focused
        if isinstance(f, DataTable):
            return f.id
        return None

    def _selected_row_key(self, table_id: str) -> Optional[str]:
        table = self.query_one(f"#{table_id}", DataTable)
        if table.row_count == 0:
            return None
        coord = table.cursor_coordinate
        if coord is None:
            return None
        try:
            row_key, _ = table.coordinate_to_cell_key(coord)
        except Exception:
            return None
        return row_key.value if row_key.value is not None else None

    def _selected_task_id(self) -> Optional[int]:
        tid = self._focused_table_id()
        if tid not in TASK_TABLES:
            return None
        key = self._selected_row_key(tid)
        return int(key) if key is not None else None

    def _selected_topic_id(self) -> Optional[str]:
        if self._focused_table_id() != STUDY_TABLE:
            return None
        return self._selected_row_key(STUDY_TABLE)

    # --- actions -------------------------------------------------------------

    def action_cursor_down(self) -> None:
        f = self.focused
        if isinstance(f, DataTable):
            f.action_cursor_down()

    def action_cursor_up(self) -> None:
        f = self.focused
        if isinstance(f, DataTable):
            f.action_cursor_up()

    def action_do_done(self) -> None:
        task_id = self._selected_task_id()
        if task_id is not None:
            try:
                mark_done(self._conn, task_id)
                self.notify(f"Marked task #{task_id} done")
            except Exception as e:
                self.notify(str(e), severity="error")
            self._render_all()
            return

        topic_id = self._selected_topic_id()
        if topic_id is not None:
            study_update_status(self._conn, topic_id, "done")
            self.notify(f"Study round done: {topic_id}")
            self._render_all()
            return

        self.notify("Tab into a panel first", severity="warning")

    def action_do_start_timer(self) -> None:
        task_id = self._selected_task_id()
        if task_id is None:
            self.notify("Select a task in TODAY or FOCUSED", severity="warning")
            return
        try:
            start_timer(self._conn, task_id)
            self.notify(f"Timer started on #{task_id}")
        except Exception as e:
            self.notify(str(e), severity="error")
        self._render_all()

    def action_do_stop_timer(self) -> None:
        try:
            tid, dur = stop_timer(self._conn)
            self.notify(f"Stopped #{tid}  ({format_duration(dur)})")
        except ValueError as e:
            self.notify(str(e), severity="warning")
        self._render_all()

    def action_do_toggle_focus(self) -> None:
        task_id = self._selected_task_id()
        if task_id is None:
            self.notify("Select a task first", severity="warning")
            return
        toggle_focus(self._conn, task_id)
        self._render_all()

    def action_do_push_topic(self) -> None:
        topic_id = self._selected_topic_id()
        if topic_id is None:
            self.notify("Select a study topic first", severity="warning")
            return
        # Look up topic title + estimated_days from the loaded subjects.
        title, est = self._lookup_topic(topic_id)
        if title is None:
            self.notify(f"Topic {topic_id} not found in YAML", severity="error")
            return
        try:
            msg = push_topic(self._conn, title, est)
            self.notify(msg)
        except RuntimeError as e:
            self.notify(str(e), severity="error")
        self._render_all()

    def _lookup_topic(self, topic_id: str) -> tuple[Optional[str], int]:
        for s in self._subjects:
            stack = list(s.topics)
            while stack:
                t = stack.pop()
                if t.id == topic_id:
                    return t.title, t.estimated_days
                stack.extend(t.subtopics)
        return None, 0

    def action_open_subject(self) -> None:
        self._open_subject_under_cursor()

    def on_data_table_row_selected(self, event) -> None:
        """Enter on a DataTable row goes through here, not the binding."""
        if event.data_table.id == SUBJECTS_TABLE:
            self._open_subject_under_cursor()

    def _open_subject_under_cursor(self) -> None:
        if self._focused_table_id() != SUBJECTS_TABLE:
            return
        sid = self._selected_row_key(SUBJECTS_TABLE)
        if not sid:
            return
        subject = next((s for s in self._subjects if s.id == sid), None)
        if subject is None:
            self.notify(f"Subject {sid!r} not loaded", severity="error")
            return
        # Reuse the study-tui screens so navigation matches `todo study tui`.
        from .study.tui import TopicScreen
        self.push_screen(
            TopicScreen(subject, self._conn),
            lambda _result: self._render_all(),
        )

    def action_refresh(self) -> None:
        self._render_all()

    def action_quit(self) -> None:
        self.exit()

    def action_go_dashboard(self) -> None:
        self._render_all()  # already here — just refresh

    def action_go_tasks(self) -> None:
        self.exit("tasks")

    def action_go_study(self) -> None:
        self.exit("study")


def run_dashboard(conn: sqlite3.Connection, plans_dir=None) -> None:
    if plans_dir is None:
        plans_dir = default_plans_dir()
    subjects = load_all_subjects(plans_dir)
    DashboardApp(conn=conn, subjects=subjects).run()
