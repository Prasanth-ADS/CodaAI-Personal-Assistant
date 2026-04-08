"""Terminal kanban board renderers using Rich."""

from __future__ import annotations

from datetime import datetime, timedelta

from rich.console import Group
from rich.layout import Layout
from rich.panel import Panel
from rich.text import Text

from assistant.features.task_store import (
    format_duration,
    get_active_timer,
    get_projects,
    get_task,
    get_time_stats,
    load_tasks,
)


def _normalize_priority(value: str | None) -> str:
    text = str(value or "medium").strip().lower()
    return text if text in {"high", "medium", "low"} else "medium"


def _priority_style(priority: str) -> str:
    return {
        "high": "bold white on red",
        "medium": "bold black on yellow",
        "low": "bold white on blue",
    }.get(_normalize_priority(priority), "bold black on yellow")


def _priority_label(priority: str) -> str:
    return {
        "high": "HIGH",
        "medium": "MED",
        "low": "LOW",
    }.get(_normalize_priority(priority), "MED")


def _format_due_label(value) -> str:
    if not isinstance(value, datetime):
        return "-"
    return f"{value.strftime('%b')} {value.day}"


def _is_overdue(task: dict) -> bool:
    due = task.get("due_date")
    status = str(task.get("status") or "todo").lower()
    return isinstance(due, datetime) and due < datetime.now() and status != "done"


def _task_matches_filters(task: dict, project=None, priority=None) -> bool:
    if project:
        project_query = str(project).strip().lower()
        project_name = str(task.get("project") or "").strip().lower()
        if project_query not in project_name:
            return False

    if priority:
        if _normalize_priority(task.get("priority")) != _normalize_priority(priority):
            return False

    return True


def _sort_tasks(tasks: list[dict]) -> list[dict]:
    priority_rank = {"high": 0, "medium": 1, "low": 2}

    def key(task: dict):
        due = task.get("due_date") if isinstance(task.get("due_date"), datetime) else datetime.max
        return (
            0 if _is_overdue(task) else 1,
            priority_rank.get(_normalize_priority(task.get("priority")), 1),
            due,
            str(task.get("title") or "").lower(),
        )

    return sorted(tasks, key=key)


def _render_column(title: str, tasks: list[dict]) -> Panel:
    if not tasks:
        empty = Text("No tasks", style="dim")
        return Panel(empty, title=title, border_style="dim")

    cards = [render_task_card(task) for task in tasks]
    return Panel(Group(*cards), title=title, border_style="cyan")


def render_task_card(task: dict) -> Panel:
    """Return a rich Panel for a single task card."""
    priority = _normalize_priority(task.get("priority"))
    badge = Text(f" {_priority_label(priority)} ", style=_priority_style(priority))

    title = Text(str(task.get("title") or "Untitled Task"), style="bold")
    project_name = str(task.get("project") or "").strip()
    project_line = Text(f"@{project_name}" if project_name else "@no-project", style="dim")

    due_text = _format_due_label(task.get("due_date"))
    tracked_minutes = int(task.get("time_tracked") or task.get("tracked") or 0)
    tracked_text = format_duration(tracked_minutes)

    meta = Text()
    meta.append("due: ", style="dim")
    meta.append(due_text, style="white")
    meta.append("   tracked: ", style="dim")
    meta.append(tracked_text, style="white")

    tags = task.get("tags") or []
    tags_line = Text()
    if tags:
        for tag in tags:
            tags_line.append(f" {str(tag)} ", style="black on white")
            tags_line.append(" ")
    else:
        tags_line.append("no tags", style="dim")

    body = Group(badge, title, project_line, meta, tags_line)

    border_style = "red" if _is_overdue(task) else "white"
    panel_title = None

    active = get_active_timer()
    active_task_id = str((active or {}).get("task_id") or "").strip()
    if active_task_id and active_task_id == str(task.get("id") or "").strip():
        border_style = "bold green"
        panel_title = "[bold green blink]ACTIVE[/bold green blink]"

    return Panel(body, border_style=border_style, title=panel_title)


def render_time_summary() -> Panel:
    """Render one-line weekly time summary and active timer state."""
    stats = get_time_stats(days=7)
    total_minutes = int(stats.get("total_minutes") or 0)

    all_tasks = load_tasks(include_archive=True)
    tasks_with_time = len([t for t in all_tasks if int(t.get("time_tracked") or t.get("tracked") or 0) > 0])

    summary = Text(
        f"Time tracked this week: {format_duration(total_minutes)} across {tasks_with_time} tasks",
        style="bold cyan",
    )

    if active := get_active_timer():
        title = str(active.get("task_title") or "Untitled Task")
        elapsed = int(active.get("elapsed_minutes") or 0)
        summary.append("  |  ", style="dim")
        summary.append(f"Active: {title} ({format_duration(elapsed)})", style="bold green")

    return Panel(summary, border_style="cyan")


def render_kanban(project=None, priority=None):
    """Render the kanban board layout with To Do, In Progress, and Done columns."""
    tasks = [t for t in load_tasks(include_archive=True) if _task_matches_filters(t, project=project, priority=priority)]
    tasks = _sort_tasks(tasks)

    now = datetime.now()
    recent_done_cutoff = now - timedelta(days=7)

    todo_tasks = [t for t in tasks if str(t.get("status") or "todo") == "todo"]
    in_progress_tasks = [t for t in tasks if str(t.get("status") or "todo") == "in_progress"]
    done_tasks = [
        t
        for t in tasks
        if str(t.get("status") or "todo") == "done"
        and isinstance(t.get("completed_at"), datetime)
        and t.get("completed_at") >= recent_done_cutoff
    ]

    layout = Layout(name="kanban")
    layout.split_row(
        Layout(_render_column(f"TO DO ({len(todo_tasks)})", todo_tasks), name="todo"),
        Layout(_render_column(f"IN PROGRESS ({len(in_progress_tasks)})", in_progress_tasks), name="in_progress"),
        Layout(_render_column(f"DONE ({len(done_tasks)})", done_tasks), name="done"),
    )

    return Group(layout, render_time_summary())


def render_project_board(project_name: str):
    """Render kanban board filtered to one project with project summary header."""
    project_query = str(project_name or "").strip()
    projects = get_projects()

    selected = None
    for proj in projects:
        if project_query.lower() in str(proj.get("name") or "").lower():
            selected = proj
            break

    tasks = [
        t
        for t in load_tasks(include_archive=True)
        if project_query.lower() in str(t.get("project") or "").lower()
    ]

    header_lines = []
    if selected:
        header_lines.append(Text(str(selected.get("name") or project_query), style="bold cyan"))
        if selected.get("description"):
            header_lines.append(Text(str(selected.get("description")), style="dim"))
        header_lines.append(Text(f"Status: {selected.get('status')}  |  Tasks: {len(tasks)}", style="white"))
    else:
        header_lines.append(Text(project_query or "Project", style="bold cyan"))
        header_lines.append(Text(f"Tasks: {len(tasks)}", style="white"))

    header = Panel(Group(*header_lines), border_style="cyan")
    board = render_kanban(project=project_query)
    return Group(header, board)


def get_kanban_stats() -> dict:
    """Return status numbers for a compact kanban status bar."""
    tasks = load_tasks(include_archive=True)
    today = datetime.now().date()

    todo = len([t for t in tasks if str(t.get("status") or "todo") == "todo"])
    in_progress = len([t for t in tasks if str(t.get("status") or "todo") == "in_progress"])

    done_today = len(
        [
            t
            for t in tasks
            if str(t.get("status") or "todo") == "done"
            and isinstance(t.get("completed_at"), datetime)
            and t.get("completed_at").date() == today
        ]
    )

    overdue = len([t for t in tasks if _is_overdue(t)])

    active_timer = None
    if active := get_active_timer():
        active_timer = str(active.get("task_title") or "")

    return {
        "todo": todo,
        "in_progress": in_progress,
        "done_today": done_today,
        "overdue": overdue,
        "active_timer": active_timer,
    }
