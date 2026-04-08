"""Commands module for assistant functionalities."""

import os
import yaml
import shlex
import tempfile
from datetime import datetime, timedelta
from pathlib import Path
from rich.panel import Panel
from rich.table import Table
from rich.console import Group
from rich.text import Text

from assistant.integrations import calendar as calendar_integration
from assistant.features import scheduler
from assistant.features import briefing
from assistant.features import task_manager
from assistant.features import meeting_notes
from assistant.core import plugin_system
from assistant.core.handlers import calendar as calendar_handlers
from assistant.core.handlers import tasks as task_handlers
from assistant.core.handlers import email as email_handlers
from assistant.utils.timeparser import parse_datetime, parse_duration, format_datetime
from assistant.utils.display import console, print_error, print_info, print_success

COMMANDS_FILE = Path(__file__).parent.parent.parent / 'commands.yaml'

BUILT_IN_COMMANDS = {
    "/help": "Show available commands.",
    "/clear": "Clear the terminal screen.",
    "/history": "Show conversation history.",
    "/memory": "Manage system memory and context.",
    "/tasks": "Manage tasks and todos.",
    "/task": "Task actions: add, done, edit, delete, move.",
    "/projects": "List projects or show tasks for one project.",
    "/timer": "Track focused task time sessions.",
    "/kanban": "Show kanban board, optionally by project.",
    "/overdue": "Show overdue tasks grouped by age.",
    "/meeting": "Process meeting notes and extract action items.",
    "/calendar": "View and manage calendar events.",
    "/email": "Check and send emails.",
    "/reply": "Generate and send a reply draft for an email.",
    "/followups": "Find sent emails that likely need a follow-up.",
    "/unsubscribe": "Suggest newsletter senders to unsubscribe from.",
    "/send": "Compose and send a new email.",
    "/vip": "Manage VIP senders for priority alerts.",
    "/remind": "Set a reminder.",
    "/reminders": "List pending reminders.",
    "/schedule": "Schedule a calendar event.",
    "/freeslots": "Suggest next available meeting slots.",
    "/conflicts": "Show upcoming overlapping calendar events.",
    "/search": "Search the web or local files.",
    "/save": "Save current context or file.",
    "/ask": "Ask a specific question.",
    "/notes": "List and search saved notes.",
    "/research": "Run web research and summarize findings.",
    "/clip": "Clip and summarize a webpage URL.",
    "/kb": "Knowledge base tools: stats and export.",
    "/journal": "Write and review journal entries.",
    "/habit": "Track habits.",
    "/mood": "Log mood.",
    "/goal": "Track goals and milestones.",
    "/slack": "Slack tools: send/read/channels/mentions/search.",
    "/telegram": "Telegram connection, setup, and notification controls.",
    "/notify": "Send a quick Telegram notification.",
    "/workflow": "Create and manage automations.",
    "/voice": "Toggle voice input or run a voice test.",
    "/focus": "Enter focus mode.",
    "/pomodoro": "Start a pomodoro timer.",
    "/weekly": "Run the weekly review wizard.",
    "/brief": "Get a daily briefing.",
    "/eod": "End of day summary.",
    "/export": "Export data.",
    "/alias": "Create a command alias (e.g., /alias /gm = /brief).",
    "/macro": "Execute or manage macros."
}

_aliases = {}
_macros = {}

def load_commands():
    """Load aliases and macros from commands.yaml."""
    global _aliases, _macros
    if not COMMANDS_FILE.exists():
        _aliases = {}
        _macros = {}
        return

    try:
        with open(COMMANDS_FILE, 'r') as f:
            data = yaml.safe_load(f) or {}
            _aliases = data.get('aliases', {})
            _macros = data.get('macros', {})
    except Exception as e:
        print_error(f"Failed to load commands.yaml: {e}")
        _aliases = {}
        _macros = {}

# Load immediately on import and startup
load_commands()

def _atomic_write_yaml(data):
    """Write data to commands.yaml atomically."""
    temp_dir = COMMANDS_FILE.parent
    tmp_path = None
    try:
        tmp_fd, tmp_path = tempfile.mkstemp(dir=temp_dir, prefix='.commands', suffix='.yaml.tmp', text=True)
        with os.fdopen(tmp_fd, 'w') as f:
            yaml.dump(data, f, default_flow_style=False)
        os.replace(tmp_path, COMMANDS_FILE)
    except Exception as e:
        print_error(f"Failed to save commands.yaml: {e}")
        if tmp_path and os.path.exists(tmp_path):
            os.remove(tmp_path)

def save_alias(alias: str, target: str):
    """Save an alias to commands.yaml."""
    global _aliases
    _aliases[alias] = target
    data = {'aliases': _aliases, 'macros': _macros}
    _atomic_write_yaml(data)

def save_macro(name: str, steps: list):
    """Save a macro to commands.yaml."""
    global _macros
    _macros[name] = steps
    data = {'aliases': _aliases, 'macros': _macros}
    _atomic_write_yaml(data)

def get_all_commands() -> dict:
    """Return a merged dict of built-in commands and user aliases with descriptions."""
    all_cmds = dict(BUILT_IN_COMMANDS)
    all_cmds.update(plugin_system.get_plugin_commands())
    for alias, target in _aliases.items():
        # Inherit description if possible, or mark as alias
        desc = all_cmds.get(target, f"Alias for {target}")
        all_cmds[alias] = f"{desc} (Alias -> {target})"
    return all_cmds

def parse(input_str: str) -> dict:
    """Parse an input string and return its type, name, and arguments."""
    input_str = input_str.strip()
    if not input_str:
        return {"type": "message", "name": "", "args": []}

    if not input_str.startswith('/'):
        return {"type": "message", "name": "", "args": [input_str]}

    # Parse args respecting quotes where possible
    try:
        parts = shlex.split(input_str)
    except ValueError:
        # Fallback if shlex fails (e.g. unclosed quotes)
        parts = input_str.split()

    if not parts:
        return {"type": "message", "name": "", "args": [input_str]}

    cmd = parts[0]
    args = parts[1:]

    # Resolve aliases securely with depth protection
    MAX_ALIAS_DEPTH = 5
    depth = 0
    while cmd in _aliases and depth < MAX_ALIAS_DEPTH:
        target = _aliases[cmd]
        try:
            target_parts = shlex.split(target)
        except ValueError:
            target_parts = target.split()
            
        if not target_parts:
            break
            
        cmd = target_parts[0]
        args = target_parts[1:] + args
        depth += 1

    if cmd == "/macro" and args:
        macro_name = args[0]
        if macro_name in _macros:
            return {
                "type": "macro",
                "name": macro_name,
                "args": _macros[macro_name]
            }

    return {
        "type": "command",
        "name": cmd,
        "args": args
    }


def _parse_iso_datetime(value):
    """Parse Google event date/dateTime strings to datetime when possible."""
    if not value:
        return None
    try:
        if isinstance(value, datetime):
            return value
        if "T" in str(value):
            return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return datetime.combine(datetime.fromisoformat(str(value)).date(), datetime.min.time())
    except Exception:
        return None


def _event_time_label(event):
    """Return readable time label for event rows."""
    start = _parse_iso_datetime(event.get("start"))
    end = _parse_iso_datetime(event.get("end"))

    if start and end and start.date() == end.date():
        return f"{start.strftime('%I:%M %p').lstrip('0')} - {end.strftime('%I:%M %p').lstrip('0')}"
    if start:
        return format_datetime(start)
    return "Unknown"


_PRIORITY_ORDER = {"high": 0, "medium": 1, "low": 2}
_PRIORITY_STYLE = {"high": "bold red", "medium": "bold yellow", "low": "bold blue"}


def _as_datetime(value):
    """Parse task date values to datetime when possible."""
    if isinstance(value, datetime):
        return value
    if not value:
        return None
    try:
        text = str(value)
        if len(text) == 10:
            return datetime.fromisoformat(text)
        return datetime.fromisoformat(text.replace("Z", "+00:00"))
    except Exception:
        return None


def _priority_sort_key(task):
    """Sort by priority then due date then title."""
    priority = str(task.get("priority") or "medium").lower()
    due = _as_datetime(task.get("due_date")) or datetime.max
    title = str(task.get("title") or "").lower()
    return (_PRIORITY_ORDER.get(priority, 1), due, title)


def _status_label(raw_status):
    """Return display-friendly task status."""
    status = str(raw_status or "todo").lower()
    if status == "in_progress":
        return "In Progress"
    if status == "done":
        return "Done"
    return "To Do"


def _build_tasks_table(title: str, tasks: list):
    """Render tasks in common rich table format."""
    table = Table(title=title)
    table.add_column("Priority", style="white")
    table.add_column("Title", style="white")
    table.add_column("Project", style="cyan")
    table.add_column("Due Date", style="green")
    table.add_column("Status", style="magenta")

    for task in sorted(tasks, key=_priority_sort_key):
        priority = str(task.get("priority") or "medium").lower()
        priority_text = Text(priority.capitalize(), style=_PRIORITY_STYLE.get(priority, "bold yellow"))

        due_dt = _as_datetime(task.get("due_date"))
        due_label = format_datetime(due_dt) if due_dt else "-"

        table.add_row(
            priority_text,
            str(task.get("title") or "Untitled Task"),
            str(task.get("project") or "-"),
            due_label,
            _status_label(task.get("status")),
        )

    return table


def _split_message_and_time(args):
    """Find first split where trailing suffix parses as datetime."""
    if len(args) < 2:
        return None, None

    for idx in range(1, len(args)):
        time_text = " ".join(args[idx:]).strip()
        parsed_dt = parse_datetime(time_text)
        if parsed_dt:
            message = " ".join(args[:idx]).strip()
            if message:
                return message, parsed_dt
    return None, None


def handle_calendar(args: list):
    """Handle /calendar command for today or upcoming week views."""
    try:
        query = " ".join(args).lower().strip()
        show_week = query in {"week", "next 7 days", "next seven days"}

        if query == "today":
            summary = calendar_integration.get_day_summary()
            if not summary:
                print_info("No events scheduled")
                return

            top = Table.grid(expand=True)
            top.add_column(style="cyan")
            top.add_column(style="white")
            top.add_row("Date", str(summary.get("date", "-")))
            top.add_row("Total Events", str(summary.get("total_events", 0)))
            top.add_row("Busy Hours", str(summary.get("busy_hours", 0.0)))

            first_event = summary.get("first_event")
            last_event = summary.get("last_event")
            top.add_row(
                "First Event",
                f"{first_event.get('title')} @ {first_event.get('start')}" if first_event else "-",
            )
            top.add_row(
                "Last Event",
                f"{last_event.get('title')} @ {last_event.get('end')}" if last_event else "-",
            )

            free_slots_table = Table(title="Free Slots")
            free_slots_table.add_column("Start", style="green")
            free_slots_table.add_column("End", style="green")
            free_slots = summary.get("free_slots", [])
            if free_slots:
                for slot in free_slots:
                    free_slots_table.add_row(
                        format_datetime(slot.get("start")) if isinstance(slot.get("start"), datetime) else str(slot.get("start", "-")),
                        format_datetime(slot.get("end")) if isinstance(slot.get("end"), datetime) else str(slot.get("end", "-")),
                    )
            else:
                free_slots_table.add_row("-", "-")

            conflicts_table = Table(title="Conflicts")
            conflicts_table.add_column("Event A", style="yellow")
            conflicts_table.add_column("Event B", style="yellow")
            conflicts = summary.get("conflicts", [])
            if conflicts:
                for pair in conflicts:
                    event_a = (pair or {}).get("event_a") or {}
                    event_b = (pair or {}).get("event_b") or {}
                    conflicts_table.add_row(
                        f"{event_a.get('title', 'No Title')} ({event_a.get('start', '-')})",
                        f"{event_b.get('title', 'No Title')} ({event_b.get('start', '-')})",
                    )
            else:
                conflicts_table.add_row("None", "None")

            console.print(
                Panel(
                    Group(top, free_slots_table, conflicts_table),
                    title="Today Summary",
                    border_style="cyan",
                )
            )
            return

        if not args:
            events = calendar_integration.get_today_events()
            if not events:
                print_info("No events scheduled")
                return

            table = Table(title="Today's Events")
            table.add_column("Time", style="cyan")
            table.add_column("Title", style="white")
            table.add_column("Location", style="dim")
            for event in events:
                table.add_row(
                    _event_time_label(event),
                    str(event.get("title", "No Title")),
                    str(event.get("location") or "-")
                )
            console.print(table)
            return

        if show_week:
            grouped = calendar_integration.get_upcoming_events(7)
            if not grouped:
                print_info("No events scheduled")
                return

            for date_str in sorted(grouped.keys()):
                events = grouped.get(date_str, [])
                console.print(f"\n[bold cyan]{date_str}[/bold cyan]")
                table = Table(show_header=True)
                table.add_column("Time", style="cyan")
                table.add_column("Title", style="white")
                table.add_column("Location", style="dim")
                for event in events:
                    table.add_row(
                        _event_time_label(event),
                        str(event.get("title", "No Title")),
                        str(event.get("location") or "-")
                    )
                console.print(table)
            return

        print_error("Usage: /calendar OR /calendar week")
    except Exception as e:
        print_error(f"Calendar command failed: {e}")


def handle_brief(args: list):
    """Handle /brief by printing complete morning briefing."""
    try:
        brief_renderable = briefing.get_brief()
        if brief_renderable:
            console.print(brief_renderable)
    except Exception as e:
        print_error(f"Briefing failed: {e}")


def handle_eod(args: list):
    """Handle /eod by printing end-of-day summary."""
    try:
        eod_renderable = briefing.get_eod_summary()
        if eod_renderable:
            console.print(eod_renderable)
    except Exception as e:
        print_error(f"End of day summary failed: {e}")


def handle_tasks(args: list):
    """Handle /tasks views and filters."""
    try:
        now = datetime.now()
        mode = (args[0].lower() if args else "")

        if mode == "all":
            tasks = [task for task in task_manager.get_tasks() if task.get("status") != "done"]
            if not tasks:
                print_info("No incomplete tasks")
                return
            console.print(_build_tasks_table("All Incomplete Tasks", tasks))
            return

        if mode == "done":
            recent_cutoff = now - timedelta(days=7)
            done_tasks = []
            for task in task_manager.get_tasks(status="done"):
                completed_at = _as_datetime(task.get("completed_at"))
                if completed_at and completed_at >= recent_cutoff:
                    done_tasks.append(task)

            if not done_tasks:
                print_info("No completed tasks in the last 7 days")
                return
            console.print(_build_tasks_table("Completed Tasks (Last 7 Days)", done_tasks))
            return

        if mode == "project":
            if len(args) < 2:
                print_error("Usage: /tasks project <name>")
                return

            project_name = " ".join(args[1:]).strip()
            tasks = task_manager.get_tasks(project=project_name)
            if not tasks:
                print_info(f"No tasks for project '{project_name}'")
                return
            console.print(_build_tasks_table(f"Project: {project_name}", tasks))
            return

        # Default /tasks: show due today + overdue (incomplete only).
        overdue = [task for task in task_manager.get_overdue_tasks() if task.get("status") != "done"]
        due_today = [task for task in task_manager.get_due_today() if task.get("status") != "done"]

        if overdue:
            overdue_table = _build_tasks_table("Overdue Tasks", overdue)
            console.print(Panel(overdue_table, title="Overdue", border_style="red"))

        if due_today:
            console.print(_build_tasks_table("Due Today", due_today))
        elif not overdue:
            print_info("No tasks due today")
    except Exception as e:
        print_error(f"Failed to load tasks: {e}")


def handle_add_task(args: list):
    """Handle /task add <title> [due:<time>] [priority:<level>] [project:<name>]."""
    try:
        if not args or args[0].lower() != "add" or len(args) < 2:
            print_error("Usage: /task add <title> [due:<time>] [priority:<level>] [project:<name>]")
            return

        title_parts = []
        due_text = None
        priority = "medium"
        project = None
        tags = None
        notes = None

        for token in args[1:]:
            lowered = token.lower()
            if lowered.startswith("due:"):
                due_text = token.split(":", 1)[1].strip()
            elif lowered.startswith("priority:"):
                priority = token.split(":", 1)[1].strip().lower() or "medium"
            elif lowered.startswith("project:"):
                project = token.split(":", 1)[1].strip() or None
            elif lowered.startswith("tags:"):
                raw = token.split(":", 1)[1].strip()
                tags = [part.strip() for part in raw.split(",") if part.strip()]
            elif lowered.startswith("notes:"):
                notes = token.split(":", 1)[1].strip() or None
            else:
                title_parts.append(token)

        title = " ".join(title_parts).strip()
        if not title:
            print_error("Task title is required")
            return

        if priority not in {"high", "medium", "low"}:
            print_error("priority must be one of: high, medium, low")
            return

        due_date = None
        if due_text:
            due_date = parse_datetime(due_text)
            if not due_date:
                print_error(f"Could not parse due date: {due_text}")
                return

        task = task_manager.add_task(
            title,
            project=project,
            due_date=due_date,
            priority=priority,
            tags=tags,
            notes=notes,
        )
        if not task:
            print_error("Could not create task")
            return

        due_label = format_datetime(_as_datetime(task.get("due_date"))) if task.get("due_date") else "No due date"
        print_success(f"Task added: {task.get('title', title)} (due: {due_label})")
    except Exception as e:
        print_error(f"Failed to add task: {e}")


def handle_complete_task(args: list):
    """Handle /task done <task_id or partial title>."""
    try:
        if not args or args[0].lower() != "done" or len(args) < 2:
            print_error("Usage: /task done <task_id or partial title>")
            return

        query = " ".join(args[1:]).strip()
        if not query:
            print_error("Usage: /task done <task_id or partial title>")
            return

        all_tasks = task_manager.get_tasks() or []

        # Exact id match first.
        by_id = next((task for task in all_tasks if str(task.get("id")) == query), None)
        if by_id:
            updated = task_manager.complete_task(by_id.get("id"))
            if updated:
                print_success(f"Completed: {updated.get('title', 'Untitled Task')}")
            else:
                print_error("Could not complete task")
            return

        # Fallback to partial title match.
        query_lower = query.lower()
        matches = [
            task
            for task in all_tasks
            if query_lower in str(task.get("title") or "").lower()
            and task.get("status") != "done"
        ]

        if not matches:
            print_info("No matching task found")
            return

        if len(matches) > 1:
            table = Table(title="Multiple Matches - Please Clarify")
            table.add_column("Task ID", style="cyan")
            table.add_column("Title", style="white")
            table.add_column("Project", style="green")
            for task in sorted(matches, key=_priority_sort_key):
                table.add_row(
                    str(task.get("id", "")),
                    str(task.get("title", "Untitled Task")),
                    str(task.get("project") or "-"),
                )
            console.print(table)
            print_info("Run /task done <task_id> to complete the right task")
            return

        selected = matches[0]
        updated = task_manager.complete_task(selected.get("id"))
        if updated:
            print_success(f"Completed: {updated.get('title', selected.get('title', 'Untitled Task'))}")
        else:
            print_error("Could not complete task")
    except Exception as e:
        print_error(f"Failed to complete task: {e}")


def handle_projects(args: list):
    """Handle /projects and /projects <name>."""
    try:
        if not args:
            projects = task_manager.get_projects() or []
            if not projects:
                print_info("No projects found")
                return

            table = Table(title="Projects")
            table.add_column("Project Name", style="cyan")
            table.add_column("Status", style="magenta")
            table.add_column("Task Count", style="white", justify="right")
            table.add_column("Next Due", style="green")

            for project in sorted(projects, key=lambda item: str(item.get("name") or "").lower()):
                due_dt = _as_datetime(project.get("due_date"))
                table.add_row(
                    str(project.get("name") or "Untitled Project"),
                    str(project.get("status") or "-"),
                    str(project.get("task_count") or 0),
                    format_datetime(due_dt) if due_dt else "-",
                )

            console.print(table)
            return

        project_name = " ".join(args).strip()
        tasks = task_manager.get_tasks(project=project_name)
        if not tasks:
            print_info(f"No tasks for project '{project_name}'")
            return

        console.print(_build_tasks_table(f"Project Tasks: {project_name}", tasks))
    except Exception as e:
        print_error(f"Failed to list projects: {e}")


def handle_overdue(args: list):
    """Handle /overdue grouped by age buckets."""
    try:
        overdue = [task for task in (task_manager.get_overdue_tasks() or []) if task.get("status") != "done"]
        if not overdue:
            print_success("No overdue tasks")
            return

        now = datetime.now().date()
        buckets = {
            "today": [],
            "this week": [],
            "older": [],
        }

        for task in overdue:
            due_dt = _as_datetime(task.get("due_date"))
            if not due_dt:
                buckets["older"].append((task, None))
                continue

            days_overdue = max((now - due_dt.date()).days, 0)
            if days_overdue <= 1:
                buckets["today"].append((task, days_overdue))
            elif days_overdue <= 7:
                buckets["this week"].append((task, days_overdue))
            else:
                buckets["older"].append((task, days_overdue))

        group_items = []
        for label in ["today", "this week", "older"]:
            entries = buckets[label]
            if not entries:
                continue

            table = Table(title=f"Overdue - {label.title()}")
            table.add_column("Priority", style="white")
            table.add_column("Title", style="white")
            table.add_column("Project", style="cyan")
            table.add_column("Due Date", style="green")
            table.add_column("Days Overdue", style="red")

            for task, days_overdue in sorted(entries, key=lambda item: _priority_sort_key(item[0])):
                priority = str(task.get("priority") or "medium").lower()
                due_dt = _as_datetime(task.get("due_date"))
                due_label = format_datetime(due_dt) if due_dt else "-"
                overdue_label = Text(
                    "Unknown" if days_overdue is None else str(days_overdue),
                    style="bold red",
                )

                table.add_row(
                    Text(priority.capitalize(), style=_PRIORITY_STYLE.get(priority, "bold yellow")),
                    str(task.get("title") or "Untitled Task"),
                    str(task.get("project") or "-"),
                    due_label,
                    overdue_label,
                )

            group_items.append(table)

        console.print(Panel(Group(*group_items), title="Overdue Tasks", border_style="red"))
    except Exception as e:
        print_error(f"Failed to load overdue tasks: {e}")


def handle_task_search(args: list):
    """Handle /task find <query> against task title and notes."""
    try:
        if not args or args[0].lower() != "find" or len(args) < 2:
            print_error("Usage: /task find <query>")
            return

        query = " ".join(args[1:]).strip().lower()
        if not query:
            print_error("Usage: /task find <query>")
            return

        tasks = task_manager.get_tasks() or []
        matches = []
        for task in tasks:
            title = str(task.get("title") or "").lower()
            notes = str(task.get("notes") or "").lower()
            if query in title or query in notes:
                matches.append(task)

        if not matches:
            print_info("No matching tasks found")
            return

        console.print(_build_tasks_table(f"Task Search: {query}", matches))
    except Exception as e:
        print_error(f"Task search failed: {e}")


def handle_remind(args: list):
    """Handle /remind <message> <time>."""
    try:
        message, remind_at = _split_message_and_time(args)
        if not message or remind_at is None:
            print_error("Could not understand that time. Try: /remind call John tomorrow at 3pm")
            return

        now = datetime.now(remind_at.tzinfo) if remind_at.tzinfo else datetime.now()
        if remind_at <= now:
            print_error("That time has already passed")
            return

        reminder_id = scheduler.add_reminder(message, remind_at)
        if reminder_id is None:
            print_error("Could not create reminder")
            return

        print_success(f"Reminder #{reminder_id} set for {format_datetime(remind_at)}")
    except Exception as e:
        print_error(f"Failed to set reminder: {e}")


def handle_reminders(args: list):
    """Handle /reminders list view."""
    try:
        reminders = scheduler.list_reminders()
        if not reminders:
            print_info("No pending reminders")
            return

        table = Table(title="Pending Reminders")
        table.add_column("ID", style="cyan", justify="right")
        table.add_column("Message", style="white")
        table.add_column("Scheduled For", style="green")
        table.add_column("Created", style="dim")

        for item in reminders:
            remind_at = item.get("remind_at")
            created_at = item.get("created_at")
            table.add_row(
                str(item.get("id", "")),
                str(item.get("message", "")),
                format_datetime(remind_at) if isinstance(remind_at, datetime) else str(remind_at),
                format_datetime(created_at) if isinstance(created_at, datetime) else str(created_at),
            )

        console.print(table)
    except Exception as e:
        print_error(f"Failed to list reminders: {e}")


def handle_schedule(args: list):
    """Handle /schedule <title> <time> [duration]."""
    try:
        if len(args) < 2:
            print_error("Usage: /schedule <title> <time> [duration]")
            return

        duration_minutes = 60
        schedule_args = list(args)

        # Optional duration at the end, e.g. "30 minutes".
        for idx in range(len(args) - 1, 0, -1):
            candidate = " ".join(args[idx:]).strip()
            parsed_duration = parse_duration(candidate)
            if parsed_duration:
                duration_minutes = parsed_duration
                schedule_args = args[:idx]
                break

        title, start_dt = _split_message_and_time(schedule_args)
        if not title or start_dt is None:
            print_error("Usage: /schedule <title> <time> [duration]")
            return

        end_dt = start_dt + timedelta(minutes=duration_minutes)
        conflicts = calendar_integration.check_conflicts(start_dt, end_dt)

        if conflicts:
            print_info("Conflicting events found:")
            table = Table(title="Conflicts")
            table.add_column("Time", style="cyan")
            table.add_column("Title", style="white")
            table.add_column("Location", style="dim")
            for event in conflicts:
                table.add_row(
                    _event_time_label(event),
                    str(event.get("title", "No Title")),
                    str(event.get("location") or "-")
                )
            console.print(table)

            answer = input("Schedule anyway? (y/n) ").strip().lower()
            if answer not in {"y", "yes"}:
                print_info("Scheduling cancelled")
                return

        event_id = calendar_integration.create_event(title, start_dt, end_dt)
        if not event_id:
            print_error("Could not create calendar event")
            return

        print_success(
            f"Event created: '{title}' on {format_datetime(start_dt)} for {duration_minutes} minutes"
        )
    except Exception as e:
        print_error(f"Failed to schedule event: {e}")


def handle_freeslots(args: list):
    """Handle /freeslots [duration] [days]."""
    try:
        duration_minutes = 60
        within_days = 7

        if len(args) >= 1:
            try:
                duration_minutes = int(args[0])
            except ValueError:
                print_error("Usage: /freeslots [duration] [days]")
                return

        if len(args) >= 2:
            try:
                within_days = int(args[1])
            except ValueError:
                print_error("Usage: /freeslots [duration] [days]")
                return

        slots = calendar_integration.suggest_meeting_time(
            duration_minutes=duration_minutes,
            within_days=within_days,
        )
        if not slots:
            print_info("No free slots in that range")
            return

        table = Table(title="Suggested Free Slots")
        table.add_column("Date", style="cyan")
        table.add_column("Start", style="green")
        table.add_column("End", style="green")
        table.add_column("Duration Available", style="white")

        for slot in slots:
            start_dt = slot.get("start")
            end_dt = slot.get("end")
            if not start_dt or not end_dt:
                continue
            duration_available = int((end_dt - start_dt).total_seconds() // 60)
            table.add_row(
                str(slot.get("date_label", "")),
                format_datetime(start_dt),
                format_datetime(end_dt),
                f"{duration_available} min",
            )

        console.print(table)
    except Exception as e:
        print_error(f"Failed to find free slots: {e}")


def handle_conflicts(args: list):
    """Handle /conflicts command."""
    try:
        conflicts = calendar_integration.detect_conflicts_in_range(days=7)
        if not conflicts:
            print_success("No conflicts found in the next 7 days")
            return

        for idx, item in enumerate(conflicts, start=1):
            event_a = item.get("event_a") or {}
            event_b = item.get("event_b") or {}

            panel_text = (
                f"[bold]Date:[/bold] {item.get('date', 'Unknown')}\n\n"
                f"[bold]Event A:[/bold] {event_a.get('title', 'No Title')}\n"
                f"  Start: {event_a.get('start', 'Unknown')}\n"
                f"  End: {event_a.get('end', 'Unknown')}\n\n"
                f"[bold]Event B:[/bold] {event_b.get('title', 'No Title')}\n"
                f"  Start: {event_b.get('start', 'Unknown')}\n"
                f"  End: {event_b.get('end', 'Unknown')}"
            )
            console.print(
                Panel(
                    panel_text,
                    title=f"Conflict #{idx}",
                    border_style="yellow",
                )
            )
    except Exception as e:
        print_error(f"Failed to detect conflicts: {e}")


def handle_meeting(args: list):
    """Handle /meeting command to process meeting notes and extract action items."""
    try:
        console.print("[cyan]Paste your meeting notes, then press Enter twice to finish:[/cyan]")
        console.print("[dim](Use Ctrl+D on Unix or Ctrl+Z then Enter on Windows to abort)[/dim]")
        
        lines = []
        blank_count = 0
        
        while True:
            try:
                line = input()
                if line == "":
                    blank_count += 1
                    if blank_count >= 2:
                        break
                    lines.append(line)
                else:
                    blank_count = 0
                    lines.append(line)
            except EOFError:
                break
        
        # Remove trailing blank lines
        while lines and lines[-1] == "":
            lines.pop()
        
        raw_notes = "\n".join(lines).strip()
        if not raw_notes:
            print_info("No notes provided")
            return
        
        # Generate and display summary
        print_info("Generating meeting summary...")
        summary_text = meeting_notes.format_meeting_summary(raw_notes)
        if summary_text:
            console.print(Panel(summary_text, title="Meeting Summary", border_style="cyan"))
        
        # Extract and create tasks
        print_info("Extracting action items...")
        created_tasks, skipped_items = meeting_notes.create_tasks_from_meeting(raw_notes, filter_assignee="Me")
        
        if not created_tasks:
            if skipped_items:
                print_info("No action items assigned to you in this meeting")
            else:
                print_info("No action items found in these notes")
            return
        
        # Show created tasks in table
        console.print(_build_tasks_table("Extracted Action Items", created_tasks))
        
        # Confirm task creation
        answer = input("\nCreate these tasks? (y/n) ").strip().lower()
        if answer not in {"y", "yes"}:
            print_info("Task creation cancelled")
            return
        
        # Confirm each task was saved with backend info
        backend_status = task_manager.get_backend_status()
        for task in created_tasks:
            task_title = task.get("title", "Untitled Task")
            print_success(f"Task created: {task_title} ({backend_status})")
    except KeyboardInterrupt:
        print_info("Meeting notes entry cancelled")
    except Exception as e:
        print_error(f"Failed to process meeting notes: {e}")
