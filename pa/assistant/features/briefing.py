"""Morning briefing renderables for calendar-focused summaries."""

from datetime import datetime, timedelta, date

from rich.console import Group
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from assistant.integrations import calendar as calendar_integration
from assistant.integrations.email import (
    GMAIL_AVAILABLE,
    check_vip_emails,
    get_emails,
    get_unread_emails,
    score_email_urgency,
)
from assistant.utils.timeparser import format_datetime
from assistant.features import task_manager
from assistant.core import orchestrator


def _parse_iso_datetime(value):
    """Parse calendar start/end values to datetime when possible."""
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


def _event_row_text(event, highlight=False):
    """Create a renderable line for one event."""
    title = str(event.get("title", "No Title"))
    location = str(event.get("location") or "")
    start_dt = _parse_iso_datetime(event.get("start"))
    end_dt = _parse_iso_datetime(event.get("end"))

    if start_dt and end_dt:
        time_range = f"{start_dt.strftime('%I:%M %p').lstrip('0')} - {end_dt.strftime('%I:%M %p').lstrip('0')}"
    else:
        time_range = "Unknown time"

    line = Text()
    if highlight:
        line.append("NEXT  ", style="bold green")
    else:
        line.append("      ", style="dim")

    line.append(time_range, style="cyan")
    line.append("  ")
    line.append(title, style="bold white" if highlight else "white")
    if location:
        line.append("  @ ", style="dim")
        line.append(location, style="magenta")
    return line


def get_calendar_briefing():
    """Return rich renderable with today's calendar briefing."""
    events = calendar_integration.get_today_events()
    today_summary = calendar_integration.get_day_summary()

    now = datetime.now()
    header = Text(now.strftime("%A, %B %d, %Y"), style="bold cyan")

    if not events:
        body = Group(
            header,
            Text("Total events today: 0", style="dim"),
            Text("No events today", style="white"),
        )
        return Panel(body, title="Morning Briefing", border_style="cyan")

    parsed_events = []
    for event in events:
        start_dt = _parse_iso_datetime(event.get("start"))
        if start_dt:
            parsed_events.append((start_dt, event))
    parsed_events.sort(key=lambda item: item[0])

    next_event_id = None
    for start_dt, event in parsed_events:
        if start_dt >= now:
            next_event_id = event.get("event_id")
            break

    rows = [header, Text(f"Total events today: {len(events)}", style="bold")]
    for _, event in parsed_events:
        rows.append(_event_row_text(event, highlight=(event.get("event_id") == next_event_id)))

    conflicts = []
    if today_summary:
        conflicts = today_summary.get("conflicts", [])

    if conflicts:
        rows.append(Text("", style="white"))
        rows.append(Text("Warnings", style="bold yellow"))
        for pair in conflicts:
            event_a = (pair or {}).get("event_a") or {}
            event_b = (pair or {}).get("event_b") or {}
            rows.append(
                Text(
                    f"! Conflict: {event_a.get('title', 'No Title')} overlaps {event_b.get('title', 'No Title')}",
                    style="yellow",
                )
            )

    return Panel(Group(*rows), title="Morning Briefing", border_style="cyan")


def get_week_overview():
    """Return compact table with one row per day for next 7 days."""
    now = datetime.now()
    today = now.date()
    upcoming = calendar_integration.get_upcoming_events(7)

    table = Table(title="7-Day Calendar Overview")
    table.add_column("Day", style="cyan")
    table.add_column("Date", style="white")
    table.add_column("Events Count", justify="right", style="green")
    table.add_column("First Event", style="white")
    table.add_column("Busiest Time", style="magenta")

    for offset in range(7):
        target_date = today + timedelta(days=offset)
        date_key = target_date.isoformat()
        day_events = upcoming.get(date_key, []) if isinstance(upcoming, dict) else []

        events_count = len(day_events)
        first_event = "-"
        busiest = "-"

        if day_events:
            parsed = []
            for event in day_events:
                start_dt = _parse_iso_datetime(event.get("start"))
                end_dt = _parse_iso_datetime(event.get("end"))
                if start_dt and end_dt and start_dt < end_dt:
                    parsed.append((start_dt, end_dt, event))

            parsed.sort(key=lambda item: item[0])
            if parsed:
                first_event = parsed[0][2].get("title", "-")

                hour_counts = {hour: 0 for hour in range(24)}
                for start_dt, end_dt, _ in parsed:
                    hour = start_dt.replace(minute=0, second=0, microsecond=0)
                    while hour < end_dt:
                        hour_counts[hour.hour] = hour_counts.get(hour.hour, 0) + 1
                        hour += timedelta(hours=1)

                peak_hour = max(hour_counts, key=lambda h: hour_counts[h])
                if hour_counts[peak_hour] > 0:
                    hour_dt = datetime.combine(target_date, datetime.min.time()).replace(hour=peak_hour)
                    busiest = hour_dt.strftime("%I:00 %p").lstrip("0")

        day_label = target_date.strftime("%a")
        date_label = target_date.strftime("%Y-%m-%d")

        if target_date == today:
            day_label = f"[bold green]{day_label}[/bold green]"
            date_label = f"[bold green]{date_label}[/bold green]"

        table.add_row(
            day_label,
            date_label,
            str(events_count),
            first_event,
            busiest,
        )

    return table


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


_PRIORITY_STYLE = {"high": "bold red", "medium": "bold yellow", "low": "bold blue"}


def get_email_briefing():
    """Return rich renderable showing morning email summary."""
    try:
        rows = [Text("Email Summary", style="bold cyan")]

        if not GMAIL_AVAILABLE:
            rows.append(Text("Gmail not connected - run /email to set up", style="yellow"))
            rows.append(Text("\nType /email for full digest", style="dim"))
            return Panel(Group(*rows), title="Email Summary", border_style="yellow")

        unread = get_unread_emails(max_results=20) or []
        unread_count = len(unread)
        rows.append(Text(f"Total unread: {unread_count}", style="bold"))

        urgent = []
        follow_up = []
        for email in unread[:20]:
            urgency = score_email_urgency(email) or {}
            score = int(urgency.get("score") or 2)
            category = str(urgency.get("category") or "fyi")

            if score >= 4:
                urgent.append(email)
            elif score == 3 or category == "follow_up":
                follow_up.append(email)

        rows.append(Text("\nTop urgent (4-5)", style="bold red"))
        if urgent:
            for email in urgent[:3]:
                sender = str(email.get("sender") or "Unknown")
                subject = str(email.get("subject") or "(no subject)")
                rows.append(Text(f"  • {sender}: {subject}", style="red"))
        else:
            rows.append(Text("  None", style="dim"))

        rows.append(Text("\nTop follow-up needed", style="bold yellow"))
        if follow_up:
            for email in follow_up[:3]:
                sender = str(email.get("sender") or "Unknown")
                subject = str(email.get("subject") or "(no subject)")
                rows.append(Text(f"  • {sender}: {subject}", style="yellow"))
        else:
            rows.append(Text("  None", style="dim"))

        minutes_since_yesterday = 24 * 60
        vip_recent = check_vip_emails(last_n_minutes=minutes_since_yesterday) or []
        rows.append(Text("\nVIP since yesterday", style="bold magenta"))
        if vip_recent:
            for email in vip_recent[:3]:
                sender = str(email.get("sender") or "Unknown")
                subject = str(email.get("subject") or "(no subject)")
                rows.append(Text(f"  • {sender}: {subject}", style="bold magenta"))
        else:
            rows.append(Text("  None", style="dim"))

        rows.append(Text("\nType /email for full digest", style="dim"))
        return Panel(Group(*rows), title="Email Summary", border_style="blue")
    except Exception as e:
        return Panel(
            Group(
                Text("Email Summary", style="bold cyan"),
                Text("Gmail not connected - run /email to set up", style="yellow"),
                Text(f"[dim]{e}[/dim]", style="dim"),
            ),
            title="Email Summary",
            border_style="yellow",
        )


def get_tasks_briefing():
    """Return rich renderable showing today's tasks briefing."""
    try:
        overdue_tasks = task_manager.get_overdue_tasks() or []
        due_today_tasks = task_manager.get_due_today() or []
        all_tasks = task_manager.get_tasks() or []
        
        # Filter for in-progress tasks
        in_progress = [t for t in all_tasks if t.get("status") == "in_progress"]
        
        rows = []
        rows.append(Text("Tasks for Today", style="bold cyan"))
        
        # Overdue section
        if overdue_tasks:
            rows.append(Text(f"[bold red]{len(overdue_tasks)} overdue task{'s' if len(overdue_tasks) != 1 else ''} need attention[/bold red]", style="bold red"))
        
        # Due today section
        if due_today_tasks:
            rows.append(Text("Due today:", style="bold"))
            for task in sorted(due_today_tasks, key=lambda t: ({"high": 0, "medium": 1, "low": 2}.get(str(t.get("priority") or "medium").lower(), 1), str(t.get("title", "")))):
                priority = str(task.get("priority") or "medium").lower()
                priority_text = Text(f"  • {task.get('title', 'Untitled')}", style=_PRIORITY_STYLE.get(priority, "bold yellow"))
                rows.append(priority_text)
        
        # In progress section
        if in_progress:
            rows.append(Text("In progress:", style="bold"))
            for task in in_progress:
                rows.append(Text(f"  ◐ {task.get('title', 'Untitled')}", style="bold cyan"))
        
        # Summary
        if not overdue_tasks and not due_today_tasks and not in_progress:
            rows.append(Text("No tasks due today", style="green"))
        
        # Footer: total incomplete tasks
        incomplete_count = len([t for t in all_tasks if t.get("status") != "done"])
        rows.append(Text(f"\n[dim]Total incomplete tasks: {incomplete_count}[/dim]", style="dim"))
        
        return Panel(Group(*rows), title="Tasks Summary", border_style="cyan")
    except Exception as e:
        return Panel(Text(f"[bold red]Failed to load tasks briefing:[/bold red] {e}", style="red"), title="Tasks Summary", border_style="red")


def get_project_summary():
    """Return a compact table with project summary stats."""
    try:
        projects = task_manager.get_projects() or []
        
        table = Table(title="Project Summary")
        table.add_column("Project", style="cyan")
        table.add_column("Total", justify="right", style="white")
        table.add_column("Done", justify="right", style="green")
        table.add_column("Overdue", justify="right", style="red")
        table.add_column("Next Due", style="yellow")
        
        for project in sorted(projects, key=lambda p: str(p.get("name", "")).lower()):
            project_name = str(project.get("name") or "Untitled Project")
            total = int(project.get("task_count") or 0)
            
            # Get tasks for this project to count done and overdue
            project_tasks = task_manager.get_tasks(project=project_name) or []
            done_count = len([t for t in project_tasks if t.get("status") == "done"])
            
            now = datetime.now()
            overdue_count = 0
            next_due = "-"
            for task in project_tasks:
                if task.get("status") == "done":
                    continue
                due_dt = _as_datetime(task.get("due_date"))
                if due_dt:
                    if due_dt < now:
                        overdue_count += 1
                    if next_due == "-" or due_dt < _as_datetime(next_due):
                        next_due = format_datetime(due_dt) if due_dt else "-"
            
            table.add_row(
                project_name,
                str(total),
                str(done_count),
                str(overdue_count),
                next_due,
            )
        
        return table
    except Exception as e:
        from rich.console import Console
        console = Console()
        console.print(f"[bold red]Failed to load project summary:[/bold red] {e}")
        return None


def get_brief():
    """Return the complete morning briefing with calendar, tasks, and email sections."""
    try:
        sections = []
        
        # Calendar briefing
        sections.append(get_calendar_briefing())
        
        # Tasks briefing
        sections.append(get_tasks_briefing())
        
        # Email briefing
        email_section = get_email_briefing()
        sections.append(email_section)

        # Quick stats footer
        due_today_count = len(task_manager.get_due_today() or [])
        events_today_count = len(calendar_integration.get_today_events() or [])
        unread_count = 0
        if GMAIL_AVAILABLE:
            try:
                unread_count = len(get_unread_emails(max_results=20) or [])
            except Exception:
                unread_count = 0
        quick_stats = Text(
            f"{due_today_count} tasks due today  |  {unread_count} unread emails  |  {events_today_count} events today",
            style="dim",
        )
        sections.append(Panel(quick_stats, border_style="dim", title="Quick Stats"))
        
        return Group(*sections)
    except Exception as e:
        from rich.console import Console
        console = Console()
        console.print(f"[bold red]Failed to generate briefing:[/bold red] {e}")
        return None


def get_eod_summary():
    """Return rich renderable for end-of-day summary."""
    try:
        all_tasks = task_manager.get_tasks() or []
        now = datetime.now()
        today = now.date()
        
        # Tasks completed today
        completed_today = []
        for task in all_tasks:
            if task.get("status") == "done":
                completed_at = _as_datetime(task.get("completed_at"))
                if completed_at and completed_at.date() == today:
                    completed_today.append(task)
        
        # Tasks still open that were due today
        open_due_today = []
        for task in all_tasks:
            if task.get("status") != "done":
                due_dt = _as_datetime(task.get("due_date"))
                if due_dt and due_dt.date() == today:
                    open_due_today.append(task)
        
        # Top 3 incomplete tasks for tomorrow (highest priority)
        tomorrow_incomplete = sorted(
            [t for t in all_tasks if t.get("status") != "done"],
            key=lambda t: (0 if str(t.get("priority") or "").lower() == "high" else (1 if str(t.get("priority") or "").lower() == "medium" else 2), str(t.get("title", "")))
        )[:3]
        
        rows = []
        rows.append(Text("End of Day Summary", style="bold cyan"))
        
        # Completed today
        if completed_today:
            rows.append(Text(f"\n[bold green]✓ Completed today: {len(completed_today)} task{'s' if len(completed_today) != 1 else ''}[/bold green]"))
            for task in completed_today[:5]:  # Show first 5
                rows.append(Text(f"  • {task.get('title', 'Untitled')}", style="green"))
        else:
            rows.append(Text("\n[dim]No tasks completed today[/dim]", style="dim"))
        
        # Still open from today
        if open_due_today:
            rows.append(Text(f"\n[bold yellow]Open from today: {len(open_due_today)} task{'s' if len(open_due_today) != 1 else ''}[/bold yellow]", style="bold yellow"))
            for task in open_due_today:
                rows.append(Text(f"  ○ {task.get('title', 'Untitled')}", style="yellow"))
        
        # Top 3 for tomorrow
        if tomorrow_incomplete:
            rows.append(Text("\n[bold cyan]Suggested top 3 for tomorrow:[/bold cyan]"))
            for idx, task in enumerate(tomorrow_incomplete, 1):
                priority = str(task.get("priority") or "medium").lower()
                rows.append(Text(f"  {idx}. {task.get('title', 'Untitled')}", style=_PRIORITY_STYLE.get(priority, "bold yellow")))
        
        # Email end-of-day summary
        if GMAIL_AVAILABLE:
            sent_today = []
            received_today = []
            unread_urgent = []

            sent_emails = get_emails(label="SENT", max_results=100) or []
            inbox_emails = get_emails(label="INBOX", max_results=100) or []
            unread_now = get_unread_emails(max_results=30) or []

            for email in sent_emails:
                dt = email.get("date")
                if isinstance(dt, datetime) and dt.date() == today:
                    sent_today.append(email)

            for email in inbox_emails:
                dt = email.get("date")
                if isinstance(dt, datetime) and dt.date() == today:
                    received_today.append(email)

            for email in unread_now:
                urgency = score_email_urgency(email) or {}
                if int(urgency.get("score") or 2) >= 4:
                    unread_urgent.append(email)

            rows.append(Text("\n[bold cyan]Email summary:[/bold cyan]"))
            rows.append(Text(f"  • Emails sent today: {len(sent_today)}", style="cyan"))
            rows.append(Text(f"  • Emails received today: {len(received_today)}", style="cyan"))
            if unread_urgent:
                rows.append(Text(f"  • Unread urgent needing action: {len(unread_urgent)}", style="bold red"))
            else:
                rows.append(Text("  • Unread urgent needing action: 0", style="green"))
        else:
            rows.append(Text("\n[dim]Email summary unavailable: Gmail not connected[/dim]", style="dim"))

        # Groq motivational line
        try:
            motivational = orchestrator.chat(
                "Generate one short encouraging sentence about productivity. Max 15 words. No quotes.",
                []
            )
            if motivational:
                rows.append(Text(f"\n[italic cyan]{motivational}[/italic cyan]", style="italic cyan"))
        except Exception:
            rows.append(Text("\n[dim]Keep up the great work![/dim]", style="dim"))
        
        return Panel(Group(*rows), title="End of Day", border_style="cyan")
    except Exception as e:
        return Panel(Text(f"[bold red]Failed to generate EOD summary:[/bold red] {e}", style="red"), title="End of Day", border_style="red")
