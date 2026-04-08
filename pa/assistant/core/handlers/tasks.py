"""Task command handlers using local markdown backend and kanban renderer."""

from __future__ import annotations

from datetime import datetime

from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from assistant.features import kanban
from assistant.features import meeting_notes
from assistant.features import task_store
from assistant.utils.timeparser import parse_datetime, format_datetime
from assistant.utils.display import console, print_error, print_info, print_success


def _priority_style(priority: str) -> str:
    normalized = str(priority or "medium").lower()
    if normalized == "high":
        return "bold red"
    if normalized == "low":
        return "bold blue"
    return "bold yellow"


def _tracked_minutes(task: dict) -> int:
    try:
        return max(0, int(task.get("time_tracked", task.get("tracked", 0)) or 0))
    except Exception:
        return 0


def _resolve_task_with_disambiguation(task_id_or_title: str):
    result = task_store.get_task(task_id_or_title)
    if result is None:
        print_error("Task not found")
        return None

    if isinstance(result, list):
        if not result:
            print_error("Task not found")
            return None

        table = Table(title="Multiple tasks matched")
        table.add_column("#", style="dim", width=4)
        table.add_column("ID", style="cyan", width=10)
        table.add_column("Title")
        table.add_column("Project", style="magenta")
        table.add_column("Status", style="green")

        for idx, task in enumerate(result, start=1):
            table.add_row(
                str(idx),
                str(task.get("id") or ""),
                str(task.get("title") or "Untitled"),
                str(task.get("project") or "-"),
                str(task.get("status") or "todo"),
            )

        console.print(table)
        choice = input("Which one? (1/2/3): ").strip()
        try:
            selected = int(choice)
        except Exception:
            print_error("Invalid selection")
            return None

        if selected < 1 or selected > len(result):
            print_error("Invalid selection")
            return None

        return result[selected - 1]

    return result


def _render_task_table(tasks: list[dict], title: str = "Tasks"):
    table = Table(title=title)
    table.add_column("Priority", style="white", width=10)
    table.add_column("Title")
    table.add_column("Project", style="magenta", width=16)
    table.add_column("Due Date", style="cyan", width=24)
    table.add_column("Tracked", style="green", width=12)
    table.add_column("Status", style="yellow", width=12)

    now = datetime.now()
    for task in tasks:
        priority = str(task.get("priority") or "medium").lower()
        title_text = str(task.get("title") or "Untitled")
        due = task.get("due_date")
        status = str(task.get("status") or "todo")

        overdue = isinstance(due, datetime) and due < now and status != "done"
        row_style = "red" if overdue else ""

        priority_text = Text(priority.upper(), style=_priority_style(priority))
        tracked_text = task_store.format_duration(_tracked_minutes(task))

        table.add_row(
            priority_text,
            title_text,
            str(task.get("project") or "-"),
            format_datetime(due) if isinstance(due, datetime) else "-",
            tracked_text,
            status,
            style=row_style,
        )

    console.print(table)


def _parse_add_args(args: list[str]) -> dict:
    title_parts: list[str] = []
    tags: list[str] = []

    payload = {
        "due_date": None,
        "priority": "medium",
        "project": None,
        "notes": None,
    }

    for token in args:
        text = str(token or "").strip()
        lower = text.lower()

        if lower.startswith("due:"):
            payload["due_date"] = parse_datetime(text.split(":", 1)[1].strip())
            continue

        if lower.startswith("priority:"):
            payload["priority"] = text.split(":", 1)[1].strip().lower() or "medium"
            continue

        if lower.startswith("project:"):
            payload["project"] = text.split(":", 1)[1].strip() or None
            continue

        if text.startswith("#"):
            tag = text.lstrip("#").strip()
            if tag:
                tags.append(tag)
            continue

        title_parts.append(text)

    payload["title"] = " ".join([p for p in title_parts if p]).strip()
    payload["tags"] = tags
    return payload


def _read_multiline_notes(prompt_text: str) -> str:
    print_info(prompt_text)
    lines: list[str] = []
    blank_streak = 0

    while True:
        line = input()
        if not line.strip():
            blank_streak += 1
            if blank_streak >= 2:
                break
        else:
            blank_streak = 0

        lines.append(line)

    while lines and not lines[-1].strip():
        lines.pop()

    return "\n".join(lines).strip()


def handle_tasks(args: list):
    """Handle /tasks command family."""
    if not args:
        board = kanban.render_kanban()
        console.print(board)
        return

    sub = str(args[0] or "").strip().lower()

    if sub == "list":
        tasks = task_store.get_tasks()
        _render_task_table(tasks, title="Task List")
        return

    if sub == "today":
        overdue = task_store.get_overdue_tasks()
        due_today = task_store.get_due_today()

        if overdue:
            console.print(Panel(Text("Overdue tasks", style="bold red"), border_style="red"))
            _render_task_table(overdue, title="Overdue")
        else:
            console.print(Panel("No overdue tasks", border_style="green"))

        if due_today:
            console.print(Panel(Text("Due today", style="bold yellow"), border_style="yellow"))
            _render_task_table(due_today, title="Due Today")
        else:
            console.print(Panel("No tasks due today", border_style="green"))
        return

    if sub == "week":
        week_tasks = task_store.get_due_this_week()
        if not week_tasks:
            print_info("No tasks due in the next 7 days")
            return

        grouped: dict[str, list[dict]] = {}
        for task in week_tasks:
            due = task.get("due_date")
            key = due.strftime("%A, %b %d") if isinstance(due, datetime) else "No due date"
            grouped.setdefault(key, []).append(task)

        for day_label, items in grouped.items():
            console.print(Panel(day_label, border_style="cyan"))
            _render_task_table(items, title=day_label)
        return

    if sub == "project":
        if len(args) < 2:
            print_error("Usage: /tasks project <name>")
            return

        name = " ".join(args[1:]).strip()
        console.print(kanban.render_project_board(name))
        return

    if sub == "search":
        if len(args) < 2:
            print_error("Usage: /tasks search <query>")
            return

        query = " ".join(args[1:]).strip()
        results = task_store.search_tasks(query)
        if not results:
            print_info("No matching tasks found")
            return

        table = Table(title=f"Task Search: {query}")
        table.add_column("ID", style="cyan", width=10)
        table.add_column("Title")
        table.add_column("Match", style="magenta", width=12)
        table.add_column("Project", style="yellow", width=16)
        table.add_column("Status", style="green", width=12)

        for task in results:
            table.add_row(
                str(task.get("id") or ""),
                str(task.get("title") or "Untitled"),
                str(task.get("match_field") or "-"),
                str(task.get("project") or "-"),
                str(task.get("status") or "todo"),
            )

        console.print(table)
        return

    print_error("Usage: /tasks | /tasks list | /tasks today | /tasks week | /tasks project <name> | /tasks search <query>")


def handle_task(args: list):
    """Handle /task command family."""
    if not args:
        print_error("Usage: /task add|done|edit|delete|move ...")
        return

    sub = str(args[0] or "").strip().lower()

    if sub == "add":
        if len(args) < 2:
            print_error("Usage: /task add <title> [due:<time>] [priority:<p>] [project:<name>] [#tag1 #tag2]")
            return

        payload = _parse_add_args(args[1:])
        title = str(payload.get("title") or "").strip()
        if not title:
            print_error("Task title is required")
            return

        task = task_store.add_task(
            title=title,
            project=payload.get("project"),
            due_date=payload.get("due_date"),
            priority=payload.get("priority") or "medium",
            tags=payload.get("tags") or [],
            notes=payload.get("notes"),
        )

        due_text = format_datetime(task.get("due_date")) if isinstance(task.get("due_date"), datetime) else "-"
        tags_text = ", ".join(task.get("tags") or []) or "-"
        print_success(
            f"Added: {task.get('title')} | ID: {task.get('id')} | Priority: {task.get('priority')} | "
            f"Project: {task.get('project') or '-'} | Due: {due_text} | Tags: {tags_text}"
        )
        return

    if sub == "done":
        if len(args) < 2:
            print_error("Usage: /task done <id or title>")
            return

        query = " ".join(args[1:]).strip()
        target = _resolve_task_with_disambiguation(query)
        if not target:
            return

        updated = task_store.complete_task(str(target.get("id") or ""))
        if not updated:
            print_error("Could not complete task")
            return

        tracked = task_store.format_duration(_tracked_minutes(updated))
        print_success(f"Completed: {updated.get('title')} | Tracked: {tracked}")
        return

    if sub == "edit":
        if len(args) < 2:
            print_error("Usage: /task edit <id or title>")
            return

        query = " ".join(args[1:]).strip()
        target = _resolve_task_with_disambiguation(query)
        if not target:
            return

        current_title = str(target.get("title") or "")
        current_project = str(target.get("project") or "")
        current_priority = str(target.get("priority") or "medium")
        current_status = str(target.get("status") or "todo")
        current_due = target.get("due_date")
        current_due_text = current_due.isoformat() if isinstance(current_due, datetime) else ""
        current_tags = ",".join(target.get("tags") or [])
        current_notes = str(target.get("notes") or "")

        title_in = input(f"Title [{current_title}]: ").strip()
        project_in = input(f"Project [{current_project}]: ").strip()
        priority_in = input(f"Priority [{current_priority}]: ").strip()
        status_in = input(f"Status [{current_status}]: ").strip()
        due_in = input(f"Due [{current_due_text}]: ").strip()
        tags_in = input(f"Tags comma-separated [{current_tags}]: ").strip()
        notes_in = input(f"Notes [{current_notes}]: ").strip()

        updates = {}
        if title_in:
            updates["title"] = title_in
        if project_in:
            updates["project"] = project_in
        if priority_in:
            updates["priority"] = priority_in
        if status_in:
            updates["status"] = status_in
        if due_in:
            parsed_due = parse_datetime(due_in)
            if parsed_due:
                updates["due_date"] = parsed_due
        if tags_in:
            updates["tags"] = [t.strip() for t in tags_in.split(",") if t.strip()]
        if notes_in:
            updates["notes"] = notes_in

        if not updates:
            print_info("No changes made")
            return

        updated = task_store.update_task(str(target.get("id") or ""), **updates)
        if not updated:
            print_error("Could not update task")
            return

        print_success(f"Updated: {updated.get('title')}")
        return

    if sub == "delete":
        if len(args) < 2:
            print_error("Usage: /task delete <id or title>")
            return

        query = " ".join(args[1:]).strip()
        target = _resolve_task_with_disambiguation(query)
        if not target:
            return

        confirm = input(f"Delete '{target.get('title')}'? This cannot be undone. (y/n): ").strip().lower()
        if confirm not in {"y", "yes"}:
            print_info("Cancelled")
            return

        ok = task_store.delete_task(str(target.get("id") or ""))
        if not ok:
            print_error("Could not delete task")
            return

        print_success(f"Deleted: {target.get('title')}")
        return

    if sub == "move":
        if len(args) < 3:
            print_error("Usage: /task move <id or title> <status>")
            return

        new_status = str(args[-1] or "").strip().lower()
        if new_status not in {"todo", "in_progress", "done"}:
            print_error("Status must be one of: todo, in_progress, done")
            return

        query = " ".join(args[1:-1]).strip()
        target = _resolve_task_with_disambiguation(query)
        if not target:
            return

        updated = task_store.update_task(str(target.get("id") or ""), status=new_status)
        if not updated:
            print_error("Could not move task")
            return

        print_success(f"Moved: {updated.get('title')} -> {new_status}")
        return

    print_error("Usage: /task add|done|edit|delete|move ...")


def handle_timer(args: list):
    """Handle /timer command family."""
    if not args:
        print_error("Usage: /timer start <task> | /timer stop | /timer status | /timer log")
        return

    sub = str(args[0] or "").strip().lower()

    if sub == "start":
        if len(args) < 2:
            print_error("Usage: /timer start <task title or id>")
            return

        query = " ".join(args[1:]).strip()
        started = task_store.start_timer(query)
        if not started:
            print_error("Could not start timer")
            return

        print_success(f"Timer started for: {started.get('task_title')}")
        active = task_store.get_active_timer()
        if active:
            print_info(f"Running: {active.get('task_title')} ({active.get('elapsed_minutes')}m)")
        return

    if sub == "stop":
        stopped = task_store.stop_timer()
        if not stopped:
            print_info("No active timer")
            return

        elapsed = task_store.format_duration(int(stopped.get("elapsed_minutes") or 0))
        total = task_store.format_duration(int(stopped.get("total_tracked") or 0))
        print_success(f"Stopped. Added {elapsed} to {stopped.get('task_title')}. Total: {total}")
        return

    if sub == "status":
        active = task_store.get_active_timer()
        if not active:
            print_info("No active timer")
            return

        print_info(f"Active: {active.get('task_title')} - {active.get('elapsed_minutes')}m elapsed")
        return

    if sub == "log":
        stats = task_store.get_time_stats(days=7)
        by_project = stats.get("by_project") or {}
        most = stats.get("most_tracked_task") or {}

        lines = [
            f"Total this week: {task_store.format_duration(int(stats.get('total_minutes') or 0))}",
            f"Average per day: {stats.get('avg_minutes_per_day', 0)}m",
            f"Most tracked: {most.get('title') or '-'} ({task_store.format_duration(int(most.get('minutes') or 0))})",
            "",
            "By project:",
        ]

        if by_project:
            for project_name, minutes in by_project.items():
                lines.append(f"  - {project_name}: {task_store.format_duration(int(minutes or 0))}")
        else:
            lines.append("  - No tracked time yet")

        console.print(Panel("\n".join(lines), title="Time Log", border_style="cyan"))
        return

    print_error("Usage: /timer start <task> | /timer stop | /timer status | /timer log")


def handle_projects(args: list):
    """Handle /projects command family."""
    if not args:
        projects = task_store.get_projects()
        if not projects:
            print_info("No projects found")
            return

        table = Table(title="Projects")
        table.add_column("Name", style="cyan")
        table.add_column("Status", style="yellow")
        table.add_column("Task Count", style="white", justify="right")
        table.add_column("Overdue", style="red", justify="right")
        table.add_column("Total Tracked", style="green", justify="right")

        now = datetime.now()
        for project in projects:
            name = str(project.get("name") or "Untitled")
            tasks = task_store.get_project_tasks(name)
            overdue_count = len(
                [
                    task
                    for task in tasks
                    if isinstance(task.get("due_date"), datetime)
                    and task.get("due_date") < now
                    and str(task.get("status") or "todo") != "done"
                ]
            )
            total_tracked = sum(_tracked_minutes(task) for task in tasks)

            table.add_row(
                name,
                str(project.get("status") or "active"),
                str(len(tasks)),
                str(overdue_count),
                task_store.format_duration(total_tracked),
            )

        console.print(table)
        return

    sub = str(args[0] or "").strip().lower()
    if sub == "add":
        if len(args) < 2:
            print_error("Usage: /projects add <name> [description]")
            return

        name = str(args[1]).strip()
        description = " ".join(args[2:]).strip() if len(args) > 2 else None
        project = task_store.add_project(name=name, description=description)
        print_success(f"Project created: {project.get('name')}")
        return

    project_name = " ".join(args).strip()
    if not project_name:
        print_error("Usage: /projects <name>")
        return

    console.print(kanban.render_project_board(project_name))

    tasks = task_store.get_project_tasks(project_name)
    total_tracked = sum(_tracked_minutes(task) for task in tasks)
    console.print(
        Panel(
            f"Tasks: {len(tasks)} | Total tracked: {task_store.format_duration(total_tracked)}",
            title=f"Project Summary: {project_name}",
            border_style="cyan",
        )
    )

    if tasks:
        _render_task_table(tasks, title=f"Project Tasks: {project_name}")
    else:
        print_info("No tasks found for this project")


def handle_kanban(args):
    """Handle /kanban command family."""
    if not args:
        console.print(kanban.render_kanban())
        return

    first = str(args[0] or "").strip().lower()
    if first == "priority":
        if len(args) < 2:
            print_error("Usage: /kanban priority <high|medium|low>")
            return
        priority = str(args[1] or "").strip().lower()
        if priority not in {"high", "medium", "low"}:
            print_error("Priority must be high, medium, or low")
            return
        console.print(kanban.render_kanban(priority=priority))
        return

    project_name = " ".join(args).strip()
    console.print(kanban.render_project_board(project_name))


# Backward-compatible wrappers for legacy call sites.
def handle_add_task(args: list):
    return handle_task(["add", *args])


def handle_complete_task(args: list):
    return handle_task(["done", *args])


def handle_task_search(args: list):
    return handle_tasks(["search", *args])


def handle_overdue(args: list):
    overdue = task_store.get_overdue_tasks()
    if not overdue:
        print_info("No overdue tasks")
        return
    _render_task_table(overdue, title="Overdue Tasks")


def handle_meeting(args: list):
    """Handle /meeting and /meeting history flows."""
    if args and str(args[0] or "").strip().lower() == "history":
        history = meeting_notes.get_meeting_history(limit=10)
        if not history:
            print_info("No saved meetings found")
            return

        table = Table(title="Meeting History")
        table.add_column("Date", style="cyan", width=20)
        table.add_column("Title")
        table.add_column("Action Items", style="yellow", justify="right", width=12)
        table.add_column("File", style="green")

        for item in history:
            table.add_row(
                str(item.get("date") or "-"),
                str(item.get("title") or "Untitled"),
                str(int(item.get("action_item_count") or 0)),
                str(item.get("file_path") or ""),
            )

        console.print(table)
        return

    meeting_title = input("Meeting title (or press Enter to skip): ").strip() or "Untitled Meeting"
    raw_text = _read_multiline_notes("Paste meeting notes, press Enter twice when done:")
    if not raw_text:
        print_error("No notes captured")
        return

    with console.status("[bold green]Processing notes...[/bold green]"):
        summary = meeting_notes.format_meeting_summary(raw_text)
        action_items = meeting_notes.process_meeting_notes(raw_text)

    console.print(Panel(summary, title="Meeting Summary", border_style="cyan"))

    if action_items:
        table = Table(title="Action Items")
        table.add_column("Title")
        table.add_column("Assignee", style="magenta", width=12)
        table.add_column("Due", style="cyan", width=14)
        table.add_column("Priority", style="yellow", width=10)

        for item in action_items:
            table.add_row(
                str(item.get("title") or ""),
                str(item.get("assignee") or "Me"),
                str(item.get("due_date") or "-"),
                str(item.get("priority") or "medium"),
            )

        console.print(table)
    else:
        print_info("No action items detected")

    choice = input("Create these as tasks? (all/mine/none): ").strip().lower() or "none"
    created = []
    skipped = []

    if choice == "all":
        created, skipped = meeting_notes.create_tasks_from_meeting(raw_text, filter_assignee=None)
    elif choice == "mine":
        created, skipped = meeting_notes.create_tasks_from_meeting(raw_text, filter_assignee="Me")
    elif choice == "none":
        pass
    else:
        print_info("Unknown option. Skipping task creation.")

    saved_path = meeting_notes.save_meeting_notes(meeting_title, raw_text, summary, action_items)
    print_success("Notes saved to data/meetings/")
    print_info(saved_path)

    if choice in {"all", "mine"}:
        print_success(f"Created tasks: {len(created)}")
        if skipped:
            print_info(f"Skipped action items: {len(skipped)}")


def handle_brief(args: list):
    print_info("Brief handler is implemented in commands module")


def handle_eod(args: list):
    print_info("EOD handler is implemented in commands module")
