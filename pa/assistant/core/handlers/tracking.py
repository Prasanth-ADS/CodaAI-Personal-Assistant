"""Command handlers for journal, habits, mood, and goals."""

from datetime import date, datetime, timedelta

from rich.panel import Panel
from rich.table import Table

from assistant.features import goals, habits, journal
from assistant.utils import timeparser
from assistant.utils.display import console, print_error, print_info, print_success


def _read_multiline_input(prompt_text: str) -> str:
    """Read multiline input until two consecutive blank lines."""
    print_info(prompt_text)

    lines = []
    blank_streak = 0
    while True:
        line = input()
        if line.strip() == "":
            blank_streak += 1
            if blank_streak >= 2:
                break
        else:
            blank_streak = 0
        lines.append(line)

    while lines and lines[-1].strip() == "":
        lines.pop()

    return "\n".join(lines).strip()


def _to_date(value):
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    if not text:
        return None

    if parsed := timeparser.parse_datetime(text):
        return parsed.date()

    try:
        return datetime.strptime(text, "%Y-%m-%d").date()
    except Exception:
        return None


def _format_date(value):
    if value is None:
        return "-"
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d")
    if isinstance(value, date):
        return value.strftime("%Y-%m-%d") if value else "-"
    return str(value)


def _progress_bar(progress: int, width: int = 16) -> str:
    value = max(0, min(100, int(progress or 0)))
    filled = int((value / 100) * width)
    empty = max(0, width - filled)
    return f"[green]{'█' * filled}[/green][dim]{'░' * empty}[/dim] {value}%"


def _show_journal_entry(entry: dict, title: str):
    mood = entry.get("mood") or "-"
    energy = entry.get("energy") or "-"
    tags = ", ".join(entry.get("tags") or []) or "-"
    word_count = entry.get("word_count") or 0
    content = entry.get("content") or ""

    header = (
        f"[bold]Mood:[/bold] {mood}\n"
        f"[bold]Energy:[/bold] {energy}\n"
        f"[bold]Tags:[/bold] {tags}\n"
        f"[bold]Words:[/bold] {word_count}"
    )

    console.print(Panel(header, title=title, border_style="cyan"))
    console.print(Panel(content, border_style="dim", expand=False))


def _parse_goal_add_args(args: list):
    title_parts = []
    by_date = None
    category = None

    for token in args:
        text = str(token or "").strip()
        if text.lower().startswith("by:"):
            by_date = text[3:].strip() or None
        elif text.lower().startswith("category:"):
            category = text[9:].strip() or None
        else:
            title_parts.append(text)

    title = " ".join([p for p in title_parts if p]).strip()
    return title, by_date, category


def _parse_mood_args(args: list):
    mood_value = str(args[0]).strip().lower() if args else ""
    energy = None
    note = ""

    note_index = None
    for idx, token in enumerate(args[1:], start=1):
        text = str(token or "").strip()
        lower = text.lower()
        if lower.startswith("energy:"):
            energy = text.split(":", 1)[1].strip() or None
        elif lower.startswith("note:"):
            note_index = idx
            break

    if note_index is not None:
        first = str(args[note_index]).split(":", 1)[1].strip()
        rest = [str(item) for item in args[note_index + 1 :]]
        note = " ".join([first] + rest).strip()

    return mood_value, energy, note


def _normalize_month_grid(history: list) -> list:
    if not history:
        return []

    groups = {}
    for item in history:
        day = item.get("date")
        if not isinstance(day, date):
            continue
        key = day.strftime("%b")
        groups.setdefault(key, [])
        groups[key].append("■" if item.get("logged") else "□")

    return [
        f"{month_name}: {' '.join(groups[month_name])}"
        for month_name in sorted(groups.keys(), key=lambda m: datetime.strptime(m, "%b").month)
    ]


def _compute_trend_delta(values: list) -> float:
    if len(values) < 4:
        return 0.0

    mid = len(values) // 2
    first = sum(values[:mid]) / max(1, len(values[:mid]))
    second = sum(values[mid:]) / max(1, len(values[mid:]))
    return round(second - first, 2)


def _render_milestones_table(milestones: list):
    table = Table(title="Milestones", show_header=True, header_style="bold")
    table.add_column("ID", style="dim", width=5)
    table.add_column("Title", style="white")
    table.add_column("Due", style="yellow", width=12)
    table.add_column("Done", style="green", width=8)

    for milestone in milestones:
        done = "[green]✓[/green]" if milestone.get("completed") else "[dim]-[/dim]"
        table.add_row(
            str(milestone.get("id") or ""),
            str(milestone.get("title") or ""),
            _format_date(milestone.get("due_date")),
            done,
        )

    console.print(table)


def _render_updates_table(updates: list):
    table = Table(title="Update History", show_header=True, header_style="bold")
    table.add_column("When", style="cyan", width=18)
    table.add_column("Progress", style="green", width=10)
    table.add_column("Note", style="white")

    for update in updates[:15]:
        logged_at = update.get("logged_at")
        when = logged_at.strftime("%Y-%m-%d %H:%M") if isinstance(logged_at, datetime) else _format_date(logged_at)
        table.add_row(
            when,
            f"{int(update.get('progress_at_update') or 0)}%",
            str(update.get("update_text") or ""),
        )

    console.print(table)


def _fallback_log_mood(mood_value: str, energy=None, note=""):
    text = note or f"Mood check-in: {mood_value}"
    return journal.create_entry(text, mood=mood_value, energy=energy, tags=["mood"])


def _fallback_get_mood_trends(days=30):
    stats = {
        "days": int(days),
        "entries_with_mood": 0,
        "avg_mood_score": 0.0,
        "trend": "stable",
        "trend_delta": 0.0,
        "mood_breakdown": {},
        "energy_breakdown": {},
    }

    start = date.today() - timedelta(days=max(1, int(days)) - 1)
    entries = journal.get_entries(start_date=start, end_date=date.today(), limit=1000)
    if not entries:
        return stats

    mood_score = {"terrible": 1, "bad": 2, "meh": 3, "good": 4, "great": 5}
    mood_values = []
    mood_counts = {}
    energy_counts = {}

    for entry in entries:
        mood = str(entry.get("mood") or "").strip().lower()
        energy = str(entry.get("energy") or "").strip().lower()

        if mood:
            mood_counts[mood] = mood_counts.get(mood, 0) + 1
            if mood in mood_score:
                mood_values.append(mood_score[mood])

        if energy:
            energy_counts[energy] = energy_counts.get(energy, 0) + 1

    stats["entries_with_mood"] = sum(mood_counts.values())
    stats["mood_breakdown"] = mood_counts
    stats["energy_breakdown"] = energy_counts

    if mood_values:
        stats["avg_mood_score"] = round(sum(mood_values) / len(mood_values), 2)

    if len(mood_values) >= 4:
        delta = _compute_trend_delta(mood_values)
        stats["trend_delta"] = delta
        if delta > 0.2:
            stats["trend"] = "improving"
        elif delta < -0.2:
            stats["trend"] = "declining"
        else:
            stats["trend"] = "stable"

    return stats


def handle_journal(args: list):
    """Handle /journal commands."""
    if not args:
        prompt = journal.get_daily_prompt()
        console.print(f"Today's prompt: {prompt}")

        content = _read_multiline_input("Your entry (Enter twice when done):")
        if not content:
            print_error("Entry cannot be empty")
            return

        mood = input("Mood? (great/good/meh/bad/terrible, or skip): ").strip().lower()
        if mood in {"", "skip"}:
            mood = None

        energy = input("Energy? (high/medium/low, or skip): ").strip().lower()
        if energy in {"", "skip"}:
            energy = None

        entry = journal.create_entry(content, mood=mood, energy=energy)
        if not entry:
            print_error("Could not save journal entry")
            return

        if reflection := journal.generate_reflection(entry):
            console.print(Panel(f"[italic]{reflection}[/italic]", title="Reflection", border_style="magenta"))

        print_success("Entry saved")
        return

    sub = str(args[0]).strip().lower()

    if sub == "today":
        entry = journal.get_entry(date.today())
        if not entry:
            print_info("No entry for today yet.")
            write_now = input("Write one now? (y/n): ").strip().lower()
            if write_now in {"y", "yes"}:
                handle_journal([])
            return
        _show_journal_entry(entry, "Journal: Today")
        return

    if sub == "search" and len(args) > 1:
        query = " ".join(args[1:]).strip()
        results = journal.search_entries(query)
        if not results:
            print_info("No matching journal entries found")
            return

        table = Table(title=f"Journal Search: {query}", show_header=True, header_style="bold")
        table.add_column("Date", style="cyan", width=12)
        table.add_column("Mood", style="magenta", width=10)
        table.add_column("Energy", style="yellow", width=10)
        table.add_column("Preview", style="white")

        for entry in results[:20]:
            preview = str(entry.get("content") or "").replace("\n", " ")[:90]
            table.add_row(
                _format_date(entry.get("date")),
                str(entry.get("mood") or "-"),
                str(entry.get("energy") or "-"),
                preview,
            )

        console.print(table)
        return

    if sub == "stats":
        stats = journal.get_writing_stats()
        body = (
            f"[bold]Total Entries:[/bold] {stats.get('total_entries', 0)}\n"
            f"[bold]Total Words:[/bold] {stats.get('total_words', 0)}\n"
            f"[bold]Avg Words/Entry:[/bold] {stats.get('avg_words_per_entry', 0.0)}\n"
            f"[bold]Current Streak:[/bold] {stats.get('current_streak', 0)} days\n"
            f"[bold]Longest Streak:[/bold] {stats.get('longest_streak', 0)} days\n"
            f"[bold]This Week Entries:[/bold] {stats.get('entries_this_week', 0)}"
        )
        console.print(Panel(body, title="Journal Stats", border_style="green"))
        return

    if sub == "weekly":
        start = date.today() - timedelta(days=6)
        entries = journal.get_entries(start_date=start, end_date=date.today(), limit=20)
        if not entries:
            print_info("No entries from the past week")
            return

        reflection = journal.generate_weekly_reflection(entries)
        if not reflection:
            print_info("Could not generate weekly reflection")
            return

        console.print(Panel(f"[italic]{reflection}[/italic]", title="Weekly Reflection", border_style="blue"))
        return

    # /journal <date>
    target_date = _to_date(" ".join(args))
    if not target_date:
        print_error("Usage: /journal | /journal today | /journal <date> | /journal search <query> | /journal stats | /journal weekly")
        return

    entry = journal.get_entry(target_date)
    if not entry:
        print_info(f"No entry found for {_format_date(target_date)}")
        return

    _show_journal_entry(entry, f"Journal: {_format_date(target_date)}")


def handle_habit(args: list):
    """Handle /habit commands."""
    if not args:
        items = habits.get_today_habits()
        if not items:
            print_info("No habits yet. Use /habit add <name> [daily/weekly]")
            return

        table = Table(title="Today's Habits", show_header=True, header_style="bold")
        table.add_column("Habit", style="cyan")
        table.add_column("Streak", style="yellow", justify="right")
        table.add_column("Today", style="white", justify="center")
        table.add_column("Completion Rate", style="green", justify="right")

        for item in items:
            today_cell = "[green]✓[/green]" if item.get("logged_today") else "[dim]-[/dim]"
            rate = float(item.get("completion_rate_30d") or 0.0) * 100
            table.add_row(
                str(item.get("name") or ""),
                f"{int(item.get('current_streak') or 0)}",
                today_cell,
                f"{rate:.0f}%",
            )

        console.print(table)
        return

    sub = str(args[0]).strip().lower()

    if sub == "done" and len(args) > 1:
        name = " ".join(args[1:]).strip()
        updated = habits.log_habit(name)
        if not updated:
            print_error("Could not log habit. Check habit name.")
            return
        streak = int(updated.get("current_streak") or 0)
        print_success(f"{updated.get('name', 'Habit')} logged! Streak: {streak} days")
        return

    if sub == "add" and len(args) > 1:
        frequency = "daily"
        name_parts = args[1:]
        if str(args[-1]).strip().lower() in {"daily", "weekly"}:
            frequency = str(args[-1]).strip().lower()
            name_parts = args[1:-1]

        name = " ".join(name_parts).strip()
        if not name:
            print_error("Usage: /habit add <name> [daily/weekly]")
            return

        created = habits.create_habit(name, frequency=frequency)
        if not created:
            print_error("Could not create habit")
            return

        print_success(f"Habit created: {created.get('name')} ({created.get('frequency')})")
        return

    if sub == "delete" and len(args) > 1:
        name = " ".join(args[1:]).strip()
        confirm = input(f"Delete habit '{name}'? (y/n): ").strip().lower()
        if confirm not in {"y", "yes"}:
            print_info("Cancelled")
            return

        if ok := habits.delete_habit(name):
            print_success("Habit deleted")
        else:
            print_error("Habit not found")
        return

    if sub == "stats":
        stats = habits.get_habit_stats()
        overall = float(stats.get("overall_completion_30d") or 0.0) * 100
        body = (
            f"[bold]Total Habits:[/bold] {stats.get('total_habits', 0)}\n"
            f"[bold]Completed Today:[/bold] {stats.get('completed_today', 0)}\n"
            f"[bold]Pending Today:[/bold] {stats.get('pending_today', 0)}\n"
            f"[bold]Best Streak:[/bold] {stats.get('best_streak_habit') or '-'} ({stats.get('best_streak_days', 0)} days)\n"
            f"[bold]Overall Completion (30d):[/bold] {overall:.1f}%"
        )
        console.print(Panel(body, title="Habit Stats", border_style="green"))
        return

    if sub == "history" and len(args) > 1:
        name = " ".join(args[1:]).strip()
        history = habits.get_habit_history(name, days=30)
        if not history:
            print_info("No history found for that habit")
            return

        lines = _normalize_month_grid(history)
        if not lines:
            print_info("No history available")
            return

        console.print(Panel("\n".join(lines), title=f"Habit History: {name}", border_style="cyan"))
        return

    print_error("Usage: /habit | /habit done <name> | /habit add <name> [daily/weekly] | /habit delete <name> | /habit stats | /habit history <name>")


def handle_mood(args: list):
    """Handle /mood commands."""
    if not args:
        print_error("Usage: /mood <value> [energy:<level>] [note:<text>] | /mood today | /mood trends | /mood insights")
        return

    sub = str(args[0]).strip().lower()

    if sub == "today":
        entry = journal.get_entry(date.today())
        if not entry or not entry.get("mood"):
            print_info("No mood logged today")
            return

        body = (
            f"[bold]Mood:[/bold] {entry.get('mood') or '-'}\n"
            f"[bold]Energy:[/bold] {entry.get('energy') or '-'}\n"
            f"[bold]Notes:[/bold] {(entry.get('content') or '').strip()[:180] or '-'}"
        )
        console.print(Panel(body, title="Mood Today", border_style="magenta"))
        return

    if sub == "trends":
        if hasattr(journal, "get_mood_trends"):
            trends = journal.get_mood_trends()
        else:
            trends = _fallback_get_mood_trends(30)

        trend = str(trends.get("trend") or "stable").lower()
        trend_delta = float(trends.get("trend_delta") or 0.0)
        if trend == "improving":
            trend_text = f"[green]Improving (+{trend_delta:.2f})[/green]"
        elif trend == "declining":
            trend_text = f"[red]Declining ({trend_delta:.2f})[/red]"
        else:
            trend_text = f"[yellow]Stable ({trend_delta:+.2f})[/yellow]"

        moods = trends.get("mood_breakdown") or {}
        mood_blob = ", ".join([f"{k}:{v}" for k, v in moods.items()]) or "-"

        body = (
            f"[bold]Window:[/bold] {trends.get('days', 30)} days\n"
            f"[bold]Entries with mood:[/bold] {trends.get('entries_with_mood', 0)}\n"
            f"[bold]Average score:[/bold] {trends.get('avg_mood_score', 0.0)} / 5\n"
            f"[bold]Direction:[/bold] {trend_text}\n"
            f"[bold]Mood Mix:[/bold] {mood_blob}"
        )
        console.print(Panel(body, title="Mood Trends", border_style="blue"))
        return

    if sub == "insights":
        insights = journal.get_mood_insights(days=30)
        if not insights:
            print_info("Not enough mood data for insights yet")
            return
        console.print(Panel(insights, title="Mood Insights", border_style="cyan"))
        return

    mood_value, energy, note = _parse_mood_args(args)
    if mood_value not in {"great", "good", "meh", "bad", "terrible"}:
        print_error("Mood must be one of: great, good, meh, bad, terrible")
        return

    if hasattr(journal, "log_mood"):
        result = journal.log_mood(mood_value, energy=energy, note=note)
    else:
        result = _fallback_log_mood(mood_value, energy=energy, note=note)

    if not result:
        print_error("Could not log mood")
        return

    energy_text = energy or "-"
    print_success(f"Mood logged: {mood_value} | Energy: {energy_text}")


def handle_goal(args: list):
    """Handle /goal commands."""
    if not args:
        items = goals.get_goals(status="active")
        if not items:
            print_info("No active goals. Use /goal add <title> [by:<date>] [category:<name>]")
            return

        table = Table(title="Active Goals", show_header=True, header_style="bold")
        table.add_column("Title", style="cyan")
        table.add_column("Category", style="magenta", width=14)
        table.add_column("Progress", style="green", width=24)
        table.add_column("Target Date", style="yellow", width=12)
        table.add_column("On Track", style="white", width=10)

        for goal in items:
            on_track = "[green]Yes[/green]" if goal.get("on_track") else "[red]No[/red]"
            table.add_row(
                str(goal.get("title") or ""),
                str(goal.get("category") or "-"),
                _progress_bar(int(goal.get("progress") or 0), width=12),
                _format_date(goal.get("target_date")),
                on_track,
            )

        console.print(table)
        return

    sub = str(args[0]).strip().lower()

    if sub == "add" and len(args) > 1:
        title, by_date, category = _parse_goal_add_args(args[1:])
        if not title:
            print_error("Usage: /goal add <title> [by:<date>] [category:<name>]")
            return

        created = goals.create_goal(title, category=category, target_date=by_date)
        if not created:
            print_error("Could not create goal")
            return

        print_success(f"Goal created: {created.get('title')}")

        generate = input("Generate AI milestone plan? (y/n): ").strip().lower()
        if generate not in {"y", "yes"}:
            return

        suggestions = goals.generate_goal_plan(created)
        if not suggestions:
            print_info("No milestone suggestions returned")
            return

        table = Table(title="Suggested Milestones", show_header=True, header_style="bold")
        table.add_column("Title", style="white")
        table.add_column("Suggested Due", style="cyan", width=14)
        table.add_column("Rationale", style="dim")

        for suggestion in suggestions:
            table.add_row(
                str(suggestion.get("title") or ""),
                str(suggestion.get("suggested_due_date") or "-"),
                str(suggestion.get("rationale") or ""),
            )

        console.print(table)

        add_now = input("Add these? (y/n): ").strip().lower()
        if add_now in {"y", "yes"}:
            added = 0
            for suggestion in suggestions:
                milestone = goals.add_milestone(
                    created.get("id"),
                    suggestion.get("title"),
                    due_date=suggestion.get("suggested_due_date"),
                )
                if milestone:
                    added += 1
            print_success(f"Added {added} milestone(s)")
        return

    if sub == "update" and len(args) > 2:
        goal_id = args[1]
        progress_text = str(args[2]).replace("%", "").strip()
        note = " ".join(args[3:]).strip() if len(args) > 3 else None

        try:
            progress_value = int(progress_text)
        except Exception:
            print_error("Progress must be a number from 0 to 100")
            return

        updated = goals.update_progress(goal_id, progress_value, update_text=note)
        if not updated:
            print_error("Could not update goal progress")
            return

        bar = _progress_bar(int(updated.get("progress") or 0), width=20)
        console.print(Panel(bar, title=f"Goal #{updated.get('id')} Progress", border_style="green"))
        return

    # /goal <id>
    try:
        goal_id = int(sub)
    except Exception:
        print_error("Usage: /goal | /goal add <title> [by:<date>] [category:<name>] | /goal update <id> <progress%> [note] | /goal <id>")
        return

    goal = goals.get_goal(goal_id)
    if not goal:
        print_info("Goal not found")
        return

    header = (
        f"[bold]Title:[/bold] {goal.get('title')}\n"
        f"[bold]Category:[/bold] {goal.get('category') or '-'}\n"
        f"[bold]Status:[/bold] {goal.get('status')}\n"
        f"[bold]Progress:[/bold] {_progress_bar(int(goal.get('progress') or 0), width=16)}\n"
        f"[bold]Target:[/bold] {_format_date(goal.get('target_date'))}\n"
        f"[bold]Days Remaining:[/bold] {goal.get('days_remaining')}\n"
        f"[bold]On Track:[/bold] {'Yes' if goal.get('on_track') else 'No'}"
    )
    console.print(Panel(header, title=f"Goal #{goal.get('id')}", border_style="cyan"))

    if description := str(goal.get("description") or "").strip():
        console.print(Panel(description, title="Description", border_style="dim"))

    if milestones := goal.get("milestones") or []:
        _render_milestones_table(milestones)

    if updates := goal.get("updates") or []:
        _render_updates_table(updates)
