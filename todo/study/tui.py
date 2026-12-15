"""Textual TUI for the study tracker.

Four screens: Subject list → Topic list → Subtopic list → Detail view.
Launched via ``todo study tui``.
"""

from __future__ import annotations

import sqlite3
from typing import Optional

from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import VerticalScroll
from textual.screen import Screen
from textual.widgets import DataTable, Footer, Header, Rule, Static

from .loader import get_all_topic_ids
from .models import (
    Subject,
    Topic,
    TopicWithProgress,
    TopicStats,
    StudyHistory,
)
from .progress import (
    count_done,
    get_or_create_progress,
    get_subject_progress,
    get_topic_history,
    get_topic_stats,
    update_status,
)
from .todo_link import push_topic


STATUS_ICONS = {
    "pending": ("○", "dim"),
    "in_progress": ("◐", "yellow"),
    "done": ("●", "green"),
}
STATUS_CYCLE = {
    "pending": "in_progress",
    "in_progress": "done",
    "done": "pending",
}


def _progress_bar(done: int, total: int, width: int = 8) -> str:
    if total == 0:
        return "░" * width
    filled = round(done / total * width)
    return "█" * filled + "░" * (width - filled)


def _fmt_date(iso: Optional[str]) -> str:
    if not iso:
        return "—"
    return iso[:10]


class SubjectScreen(Screen):
    BINDINGS = [
        Binding("enter,l", "open_subject", "open", show=True),
        Binding("j", "cursor_down", "down", show=False),
        Binding("k", "cursor_up", "up", show=False),
        Binding("r", "refresh_table", "refresh", show=True),
        Binding("q", "quit", "quit", show=True),
    ]

    def __init__(
        self, subjects: list[Subject], conn: sqlite3.Connection
    ) -> None:
        super().__init__()
        self._subjects = subjects
        self._conn = conn

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        yield DataTable(id="subject-table", cursor_type="row", zebra_stripes=True)
        yield Footer()

    def on_mount(self) -> None:
        self.title = "Study Tracker"
        self._build_table()

    def _build_table(self) -> None:
        table: DataTable = self.query_one("#subject-table")
        table.clear(columns=True)
        table.add_columns("SUBJECT", "TOPICS", "DONE", "PROGRESS", "EST. DAYS")
        for subject in self._subjects:
            all_ids = get_all_topic_ids(subject)
            done, _known = count_done(self._conn, subject.id)
            total_topics = len(subject.topics)
            total_days = sum(t.estimated_days for t in subject.topics)
            bar = _progress_bar(done, len(all_ids))
            pct = (
                f"{round(done / len(all_ids) * 100)}%"
                if all_ids else "0%"
            )
            table.add_row(
                subject.title,
                str(total_topics),
                str(done),
                f"{bar} {pct}",
                f"{total_days}d",
                key=subject.id,
            )

    def action_cursor_down(self) -> None:
        self.query_one(DataTable).action_cursor_down()

    def action_cursor_up(self) -> None:
        self.query_one(DataTable).action_cursor_up()

    def action_open_subject(self) -> None:
        table: DataTable = self.query_one("#subject-table")
        if table.row_count == 0:
            return
        row_key, _ = table.coordinate_to_cell_key(table.cursor_coordinate)
        subject = next(
            (s for s in self._subjects if s.id == row_key.value), None
        )
        if subject:
            self.app.push_screen(TopicScreen(subject, self._conn))

    def action_refresh_table(self) -> None:
        self._build_table()

    def action_quit(self) -> None:
        self.app.exit()

    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        self.action_open_subject()


class TopicScreen(Screen):
    BINDINGS = [
        Binding("enter,l", "open_topic", "subtopics", show=True),
        Binding("j", "cursor_down", "down", show=False),
        Binding("k", "cursor_up", "up", show=False),
        Binding("m", "mark_status", "mark", show=True),
        Binding("t", "add_todo", "add to todo", show=True),
        Binding("h,b", "go_back", "back", show=True),
        Binding("escape", "go_back", "back", show=False),
        Binding("q", "quit", "quit", show=True),
    ]

    def __init__(
        self, subject: Subject, conn: sqlite3.Connection
    ) -> None:
        super().__init__()
        self._subject = subject
        self._conn = conn
        self._topics_wp: list[TopicWithProgress] = []

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        yield DataTable(id="topic-table", cursor_type="row", zebra_stripes=True)
        yield Footer()

    def on_mount(self) -> None:
        self.title = self._subject.title
        self._load_and_build()

    def _load_and_build(self) -> None:
        prog_map = get_subject_progress(self._conn, self._subject.id)
        self._topics_wp = [
            TopicWithProgress.from_topic(t, prog_map.get(t.id))
            for t in self._subject.topics
        ]
        table: DataTable = self.query_one("#topic-table")
        table.clear(columns=True)
        table.add_columns(
            "STATUS", "TOPIC", "SUBTOPICS", "DONE", "EST. DAYS", "LAST STUDIED"
        )
        for twp in self._topics_wp:
            icon, color = STATUS_ICONS[twp.status]
            n_sub = len(twp.subtopics)
            if n_sub > 0:
                done_sub = sum(
                    1 for sub in twp.subtopics
                    if prog_map.get(sub.id) and prog_map[sub.id].status == "done"
                )
                sub_str = f"{done_sub}/{n_sub}"
            else:
                sub_str = "—"
            table.add_row(
                f"[{color}]{icon}[/{color}]",
                twp.title,
                sub_str,
                "",
                f"{twp.estimated_days}d",
                _fmt_date(twp.last_studied_at),
                key=twp.id,
            )

    def action_cursor_down(self) -> None:
        self.query_one(DataTable).action_cursor_down()

    def action_cursor_up(self) -> None:
        self.query_one(DataTable).action_cursor_up()

    def _current_topic_wp(self) -> Optional[TopicWithProgress]:
        table: DataTable = self.query_one("#topic-table")
        if table.row_count == 0:
            return None
        row_key, _ = table.coordinate_to_cell_key(table.cursor_coordinate)
        return next(
            (t for t in self._topics_wp if t.id == row_key.value), None
        )

    def action_open_topic(self) -> None:
        twp = self._current_topic_wp()
        if twp is None:
            return
        if twp.is_leaf:
            self.notify("No subtopics — use m to mark done")
            return
        topic = next(t for t in self._subject.topics if t.id == twp.id)
        self.app.push_screen(SubtopicScreen(self._subject, topic, self._conn))

    def action_mark_status(self) -> None:
        twp = self._current_topic_wp()
        if twp is None:
            return
        get_or_create_progress(self._conn, twp.id, self._subject.id)
        new_status = STATUS_CYCLE[twp.status]
        update_status(self._conn, twp.id, new_status)
        self._load_and_build()

    def action_add_todo(self) -> None:
        twp = self._current_topic_wp()
        if twp is None:
            return
        try:
            msg = push_topic(self._conn, twp.title, twp.estimated_days)
            self.notify(msg)
        except RuntimeError as e:
            self.notify(str(e), severity="error")

    def action_go_back(self) -> None:
        self.app.pop_screen()

    def action_quit(self) -> None:
        self.app.exit()

    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        self.action_open_topic()


class SubtopicScreen(Screen):
    BINDINGS = [
        Binding("enter,l", "open_detail", "details", show=True),
        Binding("j", "cursor_down", "down", show=False),
        Binding("k", "cursor_up", "up", show=False),
        Binding("m", "mark_status", "mark", show=True),
        Binding("t", "add_todo", "add to todo", show=True),
        Binding("h,b", "go_back", "back", show=True),
        Binding("escape", "go_back", "back", show=False),
        Binding("q", "quit", "quit", show=True),
    ]

    def __init__(
        self,
        subject: Subject,
        topic: Topic,
        conn: sqlite3.Connection,
    ) -> None:
        super().__init__()
        self._subject = subject
        self._topic = topic
        self._conn = conn
        self._subtopics_wp: list[TopicWithProgress] = []

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        yield DataTable(id="subtopic-table", cursor_type="row", zebra_stripes=True)
        yield Footer()

    def on_mount(self) -> None:
        self.title = f"{self._subject.title} › {self._topic.title}"
        self._load_and_build()

    def _load_and_build(self) -> None:
        prog_map = get_subject_progress(self._conn, self._subject.id)
        self._subtopics_wp = [
            TopicWithProgress.from_topic(sub, prog_map.get(sub.id))
            for sub in self._topic.subtopics
        ]
        table: DataTable = self.query_one("#subtopic-table")
        table.clear(columns=True)
        table.add_columns("STATUS", "SUBTOPIC", "EST. DAYS", "LAST STUDIED")
        for twp in self._subtopics_wp:
            icon, color = STATUS_ICONS[twp.status]
            table.add_row(
                f"[{color}]{icon}[/{color}]",
                twp.title,
                f"{twp.estimated_days}d",
                _fmt_date(twp.last_studied_at),
                key=twp.id,
            )

    def action_cursor_down(self) -> None:
        self.query_one(DataTable).action_cursor_down()

    def action_cursor_up(self) -> None:
        self.query_one(DataTable).action_cursor_up()

    def _current_subtopic_wp(self) -> Optional[TopicWithProgress]:
        table: DataTable = self.query_one("#subtopic-table")
        if table.row_count == 0:
            return None
        row_key, _ = table.coordinate_to_cell_key(table.cursor_coordinate)
        return next(
            (t for t in self._subtopics_wp if t.id == row_key.value), None
        )

    def action_mark_status(self) -> None:
        twp = self._current_subtopic_wp()
        if twp is None:
            return
        get_or_create_progress(self._conn, twp.id, self._subject.id)
        new_status = STATUS_CYCLE[twp.status]
        update_status(self._conn, twp.id, new_status)
        self._load_and_build()

    def action_add_todo(self) -> None:
        twp = self._current_subtopic_wp()
        if twp is None:
            return
        try:
            msg = push_topic(self._conn, twp.title, twp.estimated_days)
            self.notify(msg)
        except RuntimeError as e:
            self.notify(str(e), severity="error")

    def action_open_detail(self) -> None:
        twp = self._current_subtopic_wp()
        if twp is None:
            return
        topic_obj = next(
            (s for s in self._topic.subtopics if s.id == twp.id), None
        )
        if topic_obj is None:
            return
        stats = get_topic_stats(self._conn, twp.id, twp.estimated_days)
        history = get_topic_history(self._conn, twp.id)
        self.app.push_screen(
            DetailScreen(
                self._subject, self._topic, topic_obj, stats, history, self._conn
            )
        )

    def action_go_back(self) -> None:
        self.app.pop_screen()

    def action_quit(self) -> None:
        self.app.exit()

    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        self.action_open_detail()


class DetailScreen(Screen):
    BINDINGS = [
        Binding("m", "mark_status", "mark", show=True),
        Binding("t", "add_todo", "add to todo", show=True),
        Binding("h,b", "go_back", "back", show=True),
        Binding("escape", "go_back", "back", show=False),
        Binding("q", "quit", "quit", show=True),
    ]

    def __init__(
        self,
        subject: Subject,
        parent_topic: Topic,
        topic: Topic,
        stats: TopicStats,
        history: list[StudyHistory],
        conn: sqlite3.Connection,
    ) -> None:
        super().__init__()
        self._subject = subject
        self._parent_topic = parent_topic
        self._topic = topic
        self._stats = stats
        self._history = history
        self._conn = conn

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        with VerticalScroll():
            yield Static(id="detail-breadcrumb")
            yield Static(id="detail-status")
            yield Rule()
            yield Static("[bold]WHAT TO STUDY[/bold]", id="detail-desc-header")
            yield Static(id="detail-description")
            yield Rule()
            yield Static("[bold]STUDY HISTORY[/bold]", id="detail-history-header")
            yield DataTable(id="history-table", cursor_type="row", zebra_stripes=True)
            yield Rule()
            yield Static("[bold]STATISTICS[/bold]", id="detail-stats-header")
            yield Static(id="detail-stats")
        yield Footer()

    def on_mount(self) -> None:
        self.title = self._topic.title
        self._render_all()

    def _render_all(self) -> None:
        s = self._stats
        icon, color = STATUS_ICONS[s.status]

        self.query_one("#detail-breadcrumb", Static).update(
            f"[dim]{self._subject.title} › {self._parent_topic.title} › "
            f"[bold]{self._topic.title}[/bold][/dim]"
        )

        status_label = s.status.replace("_", " ").title()
        if s.status == "in_progress" and s.last_started_at:
            started = s.last_started_at[:10]
            status_line = (
                f"[{color}]{icon} {status_label}[/{color}]"
                f"  |  Started: {started}"
                f"  |  In progress: {s.current_session_days:.1f}d"
            )
        elif s.status == "done" and s.last_finished_at:
            status_line = (
                f"[{color}]{icon} {status_label}[/{color}]"
                f"  |  Last finished: {s.last_finished_at[:10]}"
            )
        else:
            status_line = f"[{color}]{icon} {status_label}[/{color}]"
        self.query_one("#detail-status", Static).update(status_line)

        desc_widget = self.query_one("#detail-description", Static)
        if self._topic.description:
            bullets = "\n".join(f"  • {line}" for line in self._topic.description)
            desc_widget.update(bullets)
        else:
            desc_widget.update("  [dim]No description available.[/dim]")

        table = self.query_one("#history-table", DataTable)
        table.clear(columns=True)
        if self._history:
            table.add_columns(
                "ROUND", "STARTED", "FINISHED", "DAYS SPENT", "vs. ESTIMATE"
            )
            for h in self._history:
                diff = h.days_spent - self._topic.estimated_days
                diff_str = (
                    f"[red]+{diff:.1f}d[/red]" if diff > 0
                    else f"[green]{diff:.1f}d[/green]" if diff < 0
                    else "[dim]0.0d[/dim]"
                )
                table.add_row(
                    f"#{h.round_num}",
                    h.started_at[:10],
                    h.finished_at[:10],
                    f"{h.days_spent:.1f}d",
                    diff_str,
                    key=str(h.id),
                )
        else:
            table.add_columns("INFO")
            table.add_row("No completed rounds yet.")

        lines = [
            f"Rounds completed:  {s.rounds_completed}",
            f"Estimated time:    {s.estimated_days}d",
            f"Total time spent:  {s.total_days_spent:.1f}d",
            (
                f"Avg per round:     {s.avg_days_per_round:.1f}d"
                if s.rounds_completed else "Avg per round:     —"
            ),
            (
                f"Efficiency:        {s.efficiency_ratio:.1f}x"
                if s.efficiency_ratio else "Efficiency:        —"
            ),
            (
                f"Last studied:      "
                f"{s.last_finished_at[:10] if s.last_finished_at else 'Never'}"
            ),
        ]
        if s.status == "in_progress":
            lines.append(f"Current session:   {s.current_session_days:.1f}d")
        self.query_one("#detail-stats", Static).update(
            "\n".join(f"  {l}" for l in lines)
        )

    def _reload(self) -> None:
        self._stats = get_topic_stats(
            self._conn, self._topic.id, self._topic.estimated_days
        )
        self._history = get_topic_history(self._conn, self._topic.id)
        self._render_all()

    def action_mark_status(self) -> None:
        get_or_create_progress(self._conn, self._topic.id, self._subject.id)
        new_status = STATUS_CYCLE[self._stats.status]
        update_status(self._conn, self._topic.id, new_status)
        self._reload()

    def action_add_todo(self) -> None:
        try:
            msg = push_topic(
                self._conn, self._topic.title, self._topic.estimated_days
            )
            self.notify(msg)
        except RuntimeError as e:
            self.notify(str(e), severity="error")

    def action_go_back(self) -> None:
        self.app.pop_screen()

    def action_quit(self) -> None:
        self.app.exit()


class StudyApp(App):
    CSS = """
    Screen {
        layout: vertical;
    }
    DataTable {
        height: 1fr;
    }
    """

    BINDINGS = [
        Binding("f1", "go_dashboard", "dashboard", show=True),
        Binding("f2", "go_tasks", "tasks-tui", show=True),
        Binding("f3", "go_study", "study", show=False),
    ]

    def __init__(
        self,
        subjects: list[Subject],
        conn: sqlite3.Connection,
    ) -> None:
        super().__init__()
        self._subjects = subjects
        self._conn = conn

    async def on_mount(self) -> None:
        await self.push_screen(SubjectScreen(self._subjects, self._conn))

    def action_go_dashboard(self) -> None:
        self.exit("dashboard")

    def action_go_tasks(self) -> None:
        self.exit("tasks")

    def action_go_study(self) -> None:
        # already in study — no-op
        pass


def run_tui(conn: sqlite3.Connection, plans_dir=None) -> None:
    """Launch the study TUI. plans_dir defaults to the bundled plans/ folder."""
    from .loader import default_plans_dir, load_all_subjects

    if plans_dir is None:
        plans_dir = default_plans_dir()
    subjects = load_all_subjects(plans_dir)
    app = StudyApp(subjects=subjects, conn=conn)
    app.run()
