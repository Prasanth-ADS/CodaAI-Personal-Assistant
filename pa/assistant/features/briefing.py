"""Morning briefing renderables for calendar-focused summaries."""

import json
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
from assistant.features import task_store, journal, habits, goals
from assistant.core.memory import save_preference
from assistant.core import orchestrator
from assistant.utils.display import console, print_info, print_success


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
_PRIORITY_ORDER = {"high": 0, "medium": 1, "low": 2}


def _tracked_minutes(task: dict) -> int:
    raw = (task or {}).get("time_tracked", (task or {}).get("tracked", 0))
    try:
        return max(0, int(raw or 0))
    except Exception:
        return 0


def _format_duration(minutes: int) -> str:
    try:
        return task_store.format_duration(int(minutes or 0))
    except Exception:
        total = max(0, int(minutes or 0))
        hours = total // 60
        mins = total % 60
        if hours <= 0:
            return f"{mins}m"
        if mins <= 0:
            return f"{hours}h"
        return f"{hours}h {mins}m"


def _completed_today(tasks: list[dict], target_day: date) -> list[dict]:
    result = []
    for task in tasks:
        if task.get("status") != "done":
            continue
        completed_at = _as_datetime(task.get("completed_at"))
        if completed_at and completed_at.date() == target_day:
            result.append(task)
    return result


def _progress_bar(progress: int, width: int = 14) -> str:
    value = max(0, min(100, int(progress or 0)))
    filled = int((value / 100) * width)
    empty = max(0, width - filled)
    return f"{'#' * filled}{'-' * empty} {value}%"


def _mood_trend_from_entries(entries: list) -> tuple:
    mood_score = {"terrible": 1, "bad": 2, "meh": 3, "good": 4, "great": 5}
    values = []
    for entry in entries:
        mood = str(entry.get("mood") or "").strip().lower()
        if mood in mood_score:
            values.append(mood_score[mood])

    if len(values) < 4:
        return ("stable", 0.0)

    mid = len(values) // 2
    first_avg = sum(values[:mid]) / max(1, len(values[:mid]))
    second_avg = sum(values[mid:]) / max(1, len(values[mid:]))
    delta = round(second_avg - first_avg, 2)

    if delta > 0.2:
        return ("improving", delta)
    if delta < -0.2:
        return ("declining", delta)
    return ("stable", delta)


def _goal_updates_today(active_goals: list, target_date: date):
    updated = []
    for goal in active_goals:
        updates = goal.get("updates") or []
        for update in updates:
            logged_at = update.get("logged_at")
            if isinstance(logged_at, datetime) and logged_at.date() == target_date:
                updated.append({"goal": goal, "update": update})
                break
    return updated


def _next_week_end_date(base_day: date) -> date:
    # End of next week (Sunday) relative to current week.
    days_until_end_of_week = 6 - base_day.weekday()
    this_week_end = base_day + timedelta(days=days_until_end_of_week)
    return this_week_end + timedelta(days=7)


def get_tracking_briefing():
    """Return renderable with habits, mood, goals, and journal streak snapshot."""
    rows = [Text("Tracking Snapshot", style="bold cyan")]

    habit_stats = habits.get_habit_stats() or {}
    completed_today = int(habit_stats.get("completed_today") or 0)
    pending_today = int(habit_stats.get("pending_today") or 0)
    total_habits = completed_today + pending_today
    rows.append(Text(f"Today's habits: {completed_today}/{total_habits} completed", style="green"))

    today_entry = journal.get_entry(date.today())
    mood = (today_entry or {}).get("mood")
    energy = (today_entry or {}).get("energy")
    if mood:
        rows.append(Text(f"Current mood: {mood} | energy: {energy or '-'}", style="magenta"))
    else:
        rows.append(Text("Current mood: not logged", style="yellow"))

    active_goals = goals.get_goals(status="active") or []
    rows.append(Text(f"Active goals: {len(active_goals)}", style="cyan"))
    if active_goals:
        nearest = min(
            active_goals,
            key=lambda g: (g.get("target_date") is None, g.get("target_date") or date.max),
        )
        nearest_title = str(nearest.get("title") or "Untitled")
        nearest_due = nearest.get("target_date")
        due_text = nearest_due.isoformat() if isinstance(nearest_due, date) else "No target"
        rows.append(Text(f"Closest deadline: {nearest_title} ({due_text})", style="white"))

    streak = journal.get_streak()
    rows.append(Text(f"Journal streak: {streak} day{'s' if streak != 1 else ''}", style="bold"))

    return Panel(Group(*rows), title="Tracking", border_style="green")


def run_weekly_review():
    """Interactive multi-step weekly review wizard."""
    now = datetime.now()
    today = now.date()
    week_start = today - timedelta(days=6)

    # Step 1 - last week summary
    console.print(Panel("Step 1 - Last Week Summary", border_style="cyan"))
    week_entries = journal.get_entries(start_date=week_start, end_date=today, limit=100) or []
    journal_count = len(week_entries)

    habit_list = habits.get_habits(active_only=True) or []
    habit_rates = []
    for habit in habit_list:
        history = habits.get_habit_history(habit.get("id"), days=7)
        if history:
            completion = round(
                (len([day for day in history if day.get("logged")]) / max(1, len(history))) * 100,
                1,
            )
            habit_rates.append((habit.get("name"), completion))

    all_tasks = task_store.get_tasks() or []
    completed_tasks = []
    for task in all_tasks:
        if task.get("status") != "done":
            continue
        completed_at = _as_datetime(task.get("completed_at"))
        if completed_at and week_start <= completed_at.date() <= today:
            completed_tasks.append(task)

    mood_trend, mood_delta = _mood_trend_from_entries(week_entries)
    active_goals = goals.get_goals(status="active") or []
    avg_goal_progress = 0.0
    if active_goals:
        avg_goal_progress = round(
            sum(int(g.get("progress") or 0) for g in active_goals) / len(active_goals),
            1,
        )

    summary_rows = [
        Text(f"Journal entries this week: {journal_count}", style="white"),
        Text(f"Tasks completed: {len(completed_tasks)}", style="green"),
        Text(f"Mood trend: {mood_trend} ({mood_delta:+.2f})", style="magenta"),
        Text(f"Average goal progress: {avg_goal_progress}%", style="cyan"),
    ]
    if habit_rates:
        summary_rows.append(Text("Habit completion rates:", style="bold"))
        for name, rate in habit_rates:
            summary_rows.append(Text(f"  - {name}: {rate:.1f}%", style="yellow"))

    console.print(Panel(Group(*summary_rows), title="Weekly Snapshot", border_style="blue"))

    weekly_reflection = journal.generate_weekly_reflection(week_entries)
    if weekly_reflection:
        console.print(Panel(f"[italic]{weekly_reflection}[/italic]", title="Weekly Reflection", border_style="magenta"))

    # Step 2 - wins input
    console.print(Panel("Step 2 - Wins", border_style="cyan"))
    print_info("What were your top 3 wins this week?")
    wins = []
    for idx in range(3):
        line = input(f"Win {idx + 1}: ").strip()
        wins.append(line)
        if line:
            journal.create_entry(f"Weekly win #{idx + 1}: {line}", tags=["weekly-win"])

    # Step 3 - challenges input
    console.print(Panel("Step 3 - Challenges", border_style="cyan"))
    challenge = input("What was your biggest challenge? ").strip()
    if challenge:
        journal.create_entry(f"Weekly challenge: {challenge}", tags=["weekly-challenge"])

    # Step 4 - habits review
    console.print(Panel("Step 4 - Habits Review", border_style="cyan"))
    habit_performance = []
    if habit_list:
        for habit in habit_list:
            history = habits.get_habit_history(habit.get("id"), days=7)
            grid = " ".join(["■" if day.get("logged") else "□" for day in history])
            completion = round((len([d for d in history if d.get("logged")]) / max(1, len(history))) * 100, 1)
            habit_performance.append((habit, completion, grid))

        habit_table = Table(title="Habit Review (Last 7 Days)")
        habit_table.add_column("Habit", style="cyan")
        habit_table.add_column("Grid", style="white")
        habit_table.add_column("Completion", style="yellow", justify="right")
        for habit, completion, grid in habit_performance:
            habit_table.add_row(str(habit.get("name") or ""), grid, f"{completion:.1f}%")
        console.print(habit_table)

        best = max(habit_performance, key=lambda item: item[1])
        worst = min(habit_performance, key=lambda item: item[1])
        console.print(Text(f"Best habit: {best[0].get('name')} ({best[1]:.1f}%)", style="bold green"))
        console.print(Text(f"Needs focus: {worst[0].get('name')} ({worst[1]:.1f}%)", style="bold red"))
    else:
        console.print(Text("No habits available yet.", style="dim"))

    # Step 5 - next week planning
    console.print(Panel("Step 5 - Next Week Planning", border_style="cyan"))
    next_week_end = _next_week_end_date(today)
    upcoming_tasks = task_store.get_tasks(due_before=next_week_end) or []

    if upcoming_tasks:
        task_table = Table(title=f"Upcoming Tasks (through {next_week_end.isoformat()})")
        task_table.add_column("Task", style="white")
        task_table.add_column("Due", style="cyan")
        task_table.add_column("Priority", style="yellow")
        for task in sorted(upcoming_tasks, key=lambda t: (_as_datetime(t.get("due_date")) or datetime.max))[:15]:
            due_dt = _as_datetime(task.get("due_date"))
            task_table.add_row(
                str(task.get("title") or "Untitled"),
                format_datetime(due_dt) if due_dt else "-",
                str(task.get("priority") or "medium"),
            )
        console.print(task_table)
    else:
        console.print(Text("No upcoming tasks found for next week.", style="dim"))

    print_info("Top 3 priorities for next week?")
    priorities = []
    for idx in range(3):
        p = input(f"Priority {idx + 1}: ").strip()
        priorities.append(p)

    clean_priorities = [p for p in priorities if p]
    save_preference("weekly_priorities", json.dumps(clean_priorities))

    # Step 6 - goal check-in
    console.print(Panel("Step 6 - Goal Check-in", border_style="cyan"))
    if active_goals:
        for goal in active_goals:
            console.print(
                Text(
                    f"[{goal.get('id')}] {goal.get('title')}  {_progress_bar(int(goal.get('progress') or 0))}",
                    style="white",
                )
            )

        while True:
            answer = input("Any progress to log? (goal_id progress% or skip): ").strip()
            if not answer or answer.lower() == "skip":
                break

            parts = answer.split()
            if len(parts) < 2:
                print_info("Use format: <goal_id> <progress%> or skip")
                continue

            try:
                goal_id = int(parts[0])
                progress = int(str(parts[1]).replace("%", ""))
            except Exception:
                print_info("Invalid input. Example: 2 45")
                continue

            updated = goals.update_progress(goal_id, progress, update_text="Weekly review check-in")
            if updated:
                print_success(f"Updated goal {goal_id} to {updated.get('progress')}%")
            else:
                print_info("Could not update that goal")
    else:
        console.print(Text("No active goals found.", style="dim"))

    # Final summary and save as journal entry
    summary_lines = [
        f"Weekly review ({week_start.isoformat()} to {today.isoformat()})",
        f"Journal entries: {journal_count}",
        f"Tasks completed: {len(completed_tasks)}",
        f"Mood trend: {mood_trend} ({mood_delta:+.2f})",
        f"Average goal progress: {avg_goal_progress}%",
        "",
        "Top Wins:",
    ]
    for idx, win in enumerate(wins, 1):
        if win:
            summary_lines.append(f"{idx}. {win}")

    summary_lines.append("")
    summary_lines.append(f"Biggest challenge: {challenge or '-'}")
    summary_lines.append("")
    summary_lines.append("Top priorities for next week:")
    for idx, priority in enumerate(clean_priorities, 1):
        summary_lines.append(f"{idx}. {priority}")

    summary_text = "\n".join(summary_lines)
    console.print(Panel(summary_text, title="Weekly Review Summary", border_style="green"))

    journal.create_entry(summary_text, tags=["weekly-review"])
    print_success("Weekly review saved")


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
        now = datetime.now()
        today = now.date()
        overdue_tasks = task_store.get_overdue_tasks() or []
        due_today_tasks = task_store.get_due_today() or []
        all_tasks = task_store.get_tasks() or []
        active_timer = task_store.get_active_timer()

        in_progress = [task for task in all_tasks if task.get("status") == "in_progress"]
        done_today = _completed_today(all_tasks, today)
        tracked_today = sum(_tracked_minutes(task) for task in done_today)
        todo_count = len([task for task in all_tasks if task.get("status") == "todo"])

        rows = [Text("Tasks for Today", style="bold cyan")]

        if isinstance(active_timer, dict):
            timer_title = str(active_timer.get("task_title") or "Untitled Task")
            elapsed = int(active_timer.get("elapsed_minutes") or 0)
            rows.append(Text(f"Timer running: {timer_title} — {elapsed}m elapsed", style="bold yellow"))

        if overdue_tasks:
            rows.append(
                Panel(
                    Text(
                        f"{len(overdue_tasks)} overdue task{'s' if len(overdue_tasks) != 1 else ''}",
                        style="bold red",
                    ),
                    border_style="red",
                    title="Overdue",
                )
            )

        if due_today_tasks:
            rows.append(Text("Due today", style="bold"))
            sorted_due = sorted(
                due_today_tasks,
                key=lambda task: (
                    _PRIORITY_ORDER.get(str(task.get("priority") or "medium").lower(), 1),
                    str(task.get("title") or "").lower(),
                ),
            )
            for task in sorted_due:
                priority = str(task.get("priority") or "medium").lower()
                tracked = _format_duration(_tracked_minutes(task))
                rows.append(
                    Text(
                        f"  • {str(task.get('title') or 'Untitled Task')} ({tracked})",
                        style=_PRIORITY_STYLE.get(priority, "bold yellow"),
                    )
                )

        if in_progress:
            rows.append(Text("In progress", style="bold"))
            for task in sorted(in_progress, key=lambda item: str(item.get("title") or "").lower()):
                tracked = _format_duration(_tracked_minutes(task))
                rows.append(Text(f"  ◐ {str(task.get('title') or 'Untitled Task')} ({tracked})", style="bold cyan"))

        if not overdue_tasks and not due_today_tasks:
            rows.append(Text("No tasks due today — type /tasks to see all", style="green"))

        rows.append(
            Text(
                f"{todo_count} todo | {len(in_progress)} in progress | {len(done_today)} done today | {_format_duration(tracked_today)} tracked today",
                style="dim",
            )
        )

        return Panel(Group(*rows), title="Tasks for Today", border_style="cyan")
    except Exception as e:
        return Panel(Text(f"[bold red]Failed to load tasks briefing:[/bold red] {e}", style="red"), title="Tasks for Today", border_style="red")


def get_project_summary():
    """Return a compact table with project summary stats."""
    try:
        projects = task_store.get_projects() or []
        now = datetime.now()
        week_start = now - timedelta(days=6)

        table = Table(title="Project Summary")
        table.add_column("Project", style="cyan")
        table.add_column("Active Tasks", justify="right", style="white")
        table.add_column("Done This Week", justify="right", style="green")
        table.add_column("Time Tracked", justify="right", style="yellow")

        for project in sorted(projects, key=lambda p: str(p.get("name", "")).lower()):
            project_name = str(project.get("name") or "Untitled Project")
            project_tasks = task_store.get_tasks(project=project_name) or []
            active_count = len([task for task in project_tasks if task.get("status") != "done"])
            done_this_week = 0
            tracked_total = 0
            for task in project_tasks:
                tracked_total += _tracked_minutes(task)
                if task.get("status") != "done":
                    continue
                completed_at = _as_datetime(task.get("completed_at"))
                if completed_at and completed_at >= week_start:
                    done_this_week += 1

            table.add_row(
                project_name,
                str(active_count),
                str(done_this_week),
                _format_duration(tracked_total),
            )

        return table
    except Exception as e:
        from rich.console import Console
        console = Console()
        console.print(f"[bold red]Failed to load project summary:[/bold red] {e}")
        return None


def get_brief():
    """Return the complete morning briefing with five sections."""
    try:
        sections = []
        
        # 1) Calendar briefing
        sections.append(get_calendar_briefing())
        
        # 2) Tasks briefing
        sections.append(get_tasks_briefing())
        
        # 3) Email briefing
        email_section = get_email_briefing()
        sections.append(email_section)

        # 4) Tracking briefing
        sections.append(get_tracking_briefing())

        # 5) Quick stats footer
        all_tasks = task_store.get_tasks() or []
        due_today_count = len(task_store.get_due_today() or [])
        events_today_count = len(calendar_integration.get_today_events() or [])
        unread_count = 0
        tracked_today = sum(_tracked_minutes(task) for task in _completed_today(all_tasks, datetime.now().date()))
        if GMAIL_AVAILABLE:
            try:
                unread_count = len(get_unread_emails(max_results=20) or [])
            except Exception:
                unread_count = 0
        quick_stats = Text(
            f"{due_today_count} tasks due | {unread_count} unread emails | {events_today_count} events | {_format_duration(tracked_today)} tracked today",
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
        all_tasks = task_store.get_tasks() or []
        active_timer = task_store.get_active_timer()
        now = datetime.now()
        today = now.date()
        completed_today = _completed_today(all_tasks, today)
        total_tracked_today = sum(_tracked_minutes(task) for task in completed_today)
        
        # Tasks still open that were due today
        open_due_today = []
        for task in all_tasks:
            if task.get("status") != "done":
                due_dt = _as_datetime(task.get("due_date"))
                if due_dt and due_dt.date() == today:
                    open_due_today.append(task)
        
        # Top 3 incomplete tasks for tomorrow (highest priority, then due date)
        tomorrow_incomplete = sorted(
            [t for t in all_tasks if t.get("status") != "done"],
            key=lambda t: (
                _PRIORITY_ORDER.get(str(t.get("priority") or "medium").lower(), 1),
                _as_datetime(t.get("due_date")) or datetime.max,
                str(t.get("title", "")).lower(),
            ),
        )[:3]

        project_minutes: dict[str, int] = {}
        for task in completed_today:
            project_name = str(task.get("project") or "No Project").strip() or "No Project"
            project_minutes[project_name] = int(project_minutes.get(project_name, 0)) + _tracked_minutes(task)
        
        rows = []
        rows.append(Text("End of Day Summary", style="bold cyan"))
        
        if isinstance(active_timer, dict):
            rows.append(Text("Timer still running! Type /timer stop", style="bold yellow"))

        # Completed today
        if completed_today:
            rows.append(Text(f"\n[bold green]✓ Completed today: {len(completed_today)} task{'s' if len(completed_today) != 1 else ''}[/bold green]"))
            for task in completed_today[:5]:  # Show first 5
                tracked = _format_duration(_tracked_minutes(task))
                rows.append(Text(f"  • {task.get('title', 'Untitled')} ({tracked})", style="green"))
            rows.append(Text(f"  Total tracked today: {_format_duration(total_tracked_today)}", style="bold cyan"))
        else:
            rows.append(Text("\n[dim]No tasks completed today[/dim]", style="dim"))
            rows.append(Text("  Total tracked today: 0m", style="dim"))
        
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

        rows.append(Text("\n[bold cyan]Time by project today:[/bold cyan]"))
        if project_minutes:
            for project_name, minutes in sorted(project_minutes.items(), key=lambda item: item[1], reverse=True):
                rows.append(Text(f"  • {project_name}: {_format_duration(minutes)}", style="cyan"))
        else:
            rows.append(Text("  • No tracked time yet today", style="dim"))

        # Tracking end-of-day summary
        habit_stats = habits.get_habit_stats() or {}
        completed_habits = int(habit_stats.get("completed_today") or 0)
        pending_habits = int(habit_stats.get("pending_today") or 0)
        rows.append(Text("\n[bold cyan]Tracking summary:[/bold cyan]"))
        rows.append(Text(f"  • Habits logged today: {completed_habits} | Pending: {pending_habits}", style="cyan"))

        today_entry = journal.get_entry(today)
        if today_entry and today_entry.get("mood"):
            rows.append(
                Text(
                    f"  • Mood logged: {today_entry.get('mood')} | energy: {today_entry.get('energy') or '-'}",
                    style="magenta",
                )
            )
        else:
            rows.append(Text("  • Mood not logged. How was your day? /mood good", style="yellow"))

        if today_entry and str(today_entry.get("content") or "").strip():
            rows.append(Text("  • Journal entry written today", style="green"))
        else:
            rows.append(Text("  • Journal not written today. Try /journal today", style="yellow"))

        active_goals = goals.get_goals(status="active") or []
        updated_goals = _goal_updates_today(active_goals, today)
        if updated_goals:
            rows.append(Text("  • Goals updated today:", style="green"))
            for item in updated_goals[:5]:
                goal = item.get("goal") or {}
                update = item.get("update") or {}
                rows.append(
                    Text(
                        f"    - {goal.get('title', 'Untitled')} ({int(update.get('progress_at_update') or goal.get('progress') or 0)}%)",
                        style="green",
                    )
                )
        else:
            rows.append(Text("  • Goals with updates today: none", style="dim"))
        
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
