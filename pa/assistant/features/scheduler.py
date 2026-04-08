"""Background reminder scheduling with APScheduler and PostgreSQL persistence."""

import json
import html
import sys
import threading
from datetime import datetime, timedelta
from urllib.parse import quote_plus

import psycopg2
from rich.console import Console
from rich.panel import Panel
from rich.text import Text

from apscheduler.jobstores.sqlalchemy import SQLAlchemyJobStore
from apscheduler.schedulers.background import BackgroundScheduler

from assistant.utils.display import get_config
from assistant.core.memory import get_connection, save_nudge_log, was_nudged_today
from assistant.features import task_store, habits, workflows, briefing, journal, goals
from assistant.integrations import calendar as calendar_integration
from assistant.integrations import email as email_integration
from assistant.integrations import telegram
from assistant.core import orchestrator
from assistant.features import notifications

console = Console()
_scheduler = None
_scheduler_lock = threading.Lock()


def _job_id(reminder_id: int) -> str:
    return f"reminder_{reminder_id}"


def _parse_hhmm(value: str, default: tuple[int, int] = (8, 0)) -> tuple[int, int]:
    """Parse HH:MM and return safe (hour, minute), falling back to default."""
    text = str(value or "").strip()
    if ":" not in text:
        return default

    raw_hour, raw_minute = text.split(":", 1)
    try:
        hour = int(raw_hour)
        minute = int(raw_minute)
    except Exception:
        return default

    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        return default
    return hour, minute


def _postgres_url() -> str:
    """Build SQLAlchemy PostgreSQL URL from config.yaml database settings."""
    config = get_config()
    db_config = config.get("database", {})

    host = db_config.get("host", "localhost")
    port = db_config.get("port", 5432)
    name = db_config.get("name", "")
    user = db_config.get("user", "")
    password = db_config.get("password", "")

    user_q = quote_plus(str(user))
    password_q = quote_plus(str(password))
    host_q = str(host)
    port_q = str(port)
    name_q = quote_plus(str(name))

    return f"postgresql+psycopg2://{user_q}:{password_q}@{host_q}:{port_q}/{name_q}"


def _schedule_existing_unfired():
    """Load unfired reminders from DB and schedule them."""
    global _scheduler
    if _scheduler is None:
        return

    conn = get_connection()
    now = datetime.now().astimezone()
    local_tz = now.tzinfo

    with conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, message, remind_at
                FROM reminders
                WHERE fired = FALSE
                ORDER BY remind_at ASC
                """
            )
            rows = cur.fetchall()

    for reminder_id, message, remind_at in rows:
        run_at = remind_at
        if run_at.tzinfo is None:
            run_at = run_at.replace(tzinfo=local_tz)

        # Fire overdue reminders immediately after startup.
        if run_at <= now:
            run_at = now + timedelta(seconds=1)

        _scheduler.add_job(
            _fire_reminder,
            trigger="date",
            run_date=run_at,
            args=[reminder_id, message],
            id=_job_id(reminder_id),
            replace_existing=True,
            misfire_grace_time=3600,
        )


def init_scheduler():
    """Create/start scheduler and load unfired reminders; never crash app on failure."""
    global _scheduler

    with _scheduler_lock:
        if _scheduler is not None and _scheduler.running:
            return _scheduler

        try:
            jobstores = {"default": SQLAlchemyJobStore(url=_postgres_url())}
            _scheduler = BackgroundScheduler(jobstores=jobstores, daemon=True)
            _scheduler.start()
            _schedule_existing_unfired()
            
            # Register deadline nudge jobs
            config = get_config()
            tz = config.get("timezone", "UTC")
            tasks_cfg = config.get("tasks", {})
            nudge_hour, nudge_minute = _parse_hhmm(tasks_cfg.get("nudge_time", "08:00"), default=(8, 0))
            
            _scheduler.add_job(
                schedule_deadline_nudges,
                trigger="cron",
                hour=nudge_hour,
                minute=nudge_minute,
                timezone=tz,
                id="schedule_deadline_nudges",
                replace_existing=True,
            )
            
            _scheduler.add_job(
                schedule_upcoming_deadline_warning,
                trigger="cron",
                hour=8,
                minute=0,
                timezone=tz,
                id="schedule_upcoming_deadline_warning",
                replace_existing=True,
            )

            _scheduler.add_job(
                schedule_timer_reminder,
                trigger="interval",
                minutes=int((tasks_cfg.get("timer_reminder_minutes", 90) or 90)),
                timezone=tz,
                id="schedule_timer_reminder",
                replace_existing=True,
            )
            
            # Register VIP email check (every 30 minutes during working hours)
            _scheduler.add_job(
                schedule_vip_check,
                trigger="cron",
                hour="9-18",
                minute="*/30",
                timezone=tz,
                id="schedule_vip_check",
                replace_existing=True,
            )

            _scheduler.add_job(
                schedule_habit_reminder,
                trigger="cron",
                hour=_parse_hhmm((config.get("habits", {}) or {}).get("reminder_time", "21:00"), default=(21, 0))[0],
                minute=_parse_hhmm((config.get("habits", {}) or {}).get("reminder_time", "21:00"), default=(21, 0))[1],
                timezone=tz,
                id="schedule_habit_reminder",
                replace_existing=True,
            )

            _scheduler.add_job(
                schedule_morning_brief_notification,
                trigger="cron",
                hour=8,
                minute=0,
                timezone=tz,
                id="schedule_morning_brief_notification",
                replace_existing=True,
            )

            _scheduler.add_job(
                schedule_workflow_checks,
                trigger="cron",
                minute="*/15",
                timezone=tz,
                id="schedule_workflow_checks",
                replace_existing=True,
            )

            _scheduler.add_job(
                schedule_end_of_day_summary,
                trigger="cron",
                hour=18,
                minute=0,
                timezone=tz,
                id="schedule_end_of_day_summary",
                replace_existing=True,
            )

            _scheduler.add_job(
                schedule_weekly_report_notification,
                trigger="cron",
                day_of_week="sun",
                hour=18,
                minute=0,
                timezone=tz,
                id="schedule_weekly_report_notification",
                replace_existing=True,
            )

            # Run one immediate VIP check at startup; failures are non-fatal.
            try:
                schedule_vip_check()
            except Exception:
                pass
            
            return _scheduler
        except Exception as e:
            console.print(
                Panel(
                    f"Reminder scheduler failed to initialize: {e}\n"
                    "Reminders will be unavailable until this is fixed.",
                    title="Scheduler Warning",
                    border_style="yellow",
                )
            )
            _scheduler = None
            return None


def add_reminder(message: str, remind_at: datetime):
    """Persist reminder and schedule it; returns reminder id or None on failure."""
    try:
        if not message or remind_at is None:
            return None

        scheduler = init_scheduler()
        conn = get_connection()

        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO reminders (message, remind_at, fired)
                    VALUES (%s, %s, FALSE)
                    RETURNING id
                    """,
                    (message, remind_at),
                )
                reminder_id = cur.fetchone()[0]

        if scheduler is not None:
            scheduler.add_job(
                _fire_reminder,
                trigger="date",
                run_date=remind_at,
                args=[reminder_id, message],
                id=_job_id(reminder_id),
                replace_existing=True,
                misfire_grace_time=3600,
            )

        return reminder_id
    except Exception as e:
        console.print(f"[bold red]Could not add reminder:[/bold red] {e}")
        return None


def cancel_reminder(reminder_id):
    """Cancel scheduled reminder and mark it fired in DB."""
    try:
        scheduler = init_scheduler()
        if scheduler is not None:
            try:
                scheduler.remove_job(_job_id(int(reminder_id)))
            except Exception:
                # Job may already have fired or never been scheduled.
                pass

        conn = get_connection()
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE reminders SET fired = TRUE WHERE id = %s",
                    (int(reminder_id),),
                )

        return True
    except Exception as e:
        console.print(f"[bold red]Could not cancel reminder:[/bold red] {e}")
        return False


def list_reminders():
    """Return all unfired reminders as list of dictionaries."""
    try:
        conn = get_connection()
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT id, message, remind_at, created_at
                    FROM reminders
                    WHERE fired = FALSE
                    ORDER BY remind_at ASC
                    """
                )
                rows = cur.fetchall()

        return [
            {
                "id": row[0],
                "message": row[1],
                "remind_at": row[2],
                "created_at": row[3],
            }
            for row in rows
        ]
    except Exception as e:
        console.print(f"[bold red]Could not list reminders:[/bold red] {e}")
        return []


def _fire_reminder(reminder_id, message):
    """Print reminder panel and mark reminder as fired."""
    try:
        notifications.notify_reminder(str(message or ""), remind_at=None)

        conn = get_connection()
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE reminders SET fired = TRUE WHERE id = %s",
                    (int(reminder_id),),
                )
    except Exception as e:
        console.print(f"[bold red]Failed to fire reminder {reminder_id}:[/bold red] {e}")


def _nudge_task(task: dict, urgency: str):
    """Print one deadline nudge panel for a task with urgency cues."""
    if not task:
        return

    title = task.get("title", "Untitled Task")
    project = task.get("project") or "No Project"
    due_dt = _as_datetime(task.get("due_date"))
    due_text = due_dt.strftime("%Y-%m-%d") if isinstance(due_dt, datetime) else "-"
    priority = str(task.get("priority") or "medium").lower()

    priority_badges = {
        "high": "[bold red]HIGH[/bold red]",
        "medium": "[bold yellow]MEDIUM[/bold yellow]",
        "low": "[bold blue]LOW[/bold blue]",
    }
    priority_badge = priority_badges.get(priority, "[bold white]MEDIUM[/bold white]")

    days_overdue = 0
    if urgency == "overdue" and isinstance(due_dt, datetime):
        days_overdue = max(1, (datetime.now().date() - due_dt.date()).days)
    notifications.notify_deadline(title, due_dt or due_text, days_overdue=days_overdue)


def schedule_deadline_nudges():
    """Run daily at configured nudge_time to nudge overdue and due-today tasks."""
    try:
        overdue_tasks = task_store.get_overdue_tasks() or []
        due_today_tasks = task_store.get_due_today() or []

        # Nudge overdue tasks
        for task in overdue_tasks:
            task_id = str(task.get("id") or "").strip()
            if task_id and not was_nudged_today(task_id):
                _nudge_task(task, "overdue")
                save_nudge_log(task_id, "overdue")

        # Nudge due-today tasks
        for task in due_today_tasks:
            task_id = str(task.get("id") or "").strip()
            if task_id and not was_nudged_today(task_id):
                _nudge_task(task, "due_today")
                save_nudge_log(task_id, "due_today")
    except Exception as e:
        console.print(f"[bold red]Deadline nudges failed:[/bold red] {e}")


def schedule_upcoming_deadline_warning():
    """Run daily at 08:00 to show a soft warning for near deadlines."""
    try:
        now = datetime.now()
        tasks_cfg = (get_config() or {}).get("tasks", {})
        warning_days = int(tasks_cfg.get("upcoming_warning_days", 2) or 2)
        upcoming_cutoff = now + timedelta(days=max(1, warning_days))

        this_week = task_store.get_due_this_week() or []

        upcoming = []
        for task in this_week:
            due_dt = _as_datetime(task.get("due_date"))
            if due_dt and now <= due_dt <= upcoming_cutoff:
                upcoming.append(task)

        if not upcoming:
            return

        title_lines = "\n".join(
            f"- {str(task.get('title') or 'Untitled Task')}"
            for task in upcoming[:10]
        )
        warning_text = (
            f"{len(upcoming)} task{'s' if len(upcoming) != 1 else ''} due in the next {max(1, warning_days)} day(s)\n"
            f"{title_lines}"
        )
        notifications.notify(
            "Upcoming Deadlines",
            warning_text,
            urgency="warning",
            notification_type="deadline_nudges",
        )
    except Exception as e:
        console.print(f"[bold red]Upcoming deadline warning failed:[/bold red] {e}")


def schedule_timer_reminder():
    """Run hourly and warn if an active timer has been left running too long."""
    try:
        tasks_cfg = (get_config() or {}).get("tasks", {})
        threshold_minutes = int(tasks_cfg.get("timer_reminder_minutes", 90) or 90)

        active_timer = task_store.get_active_timer()
        if not isinstance(active_timer, dict):
            return

        elapsed_minutes = int(active_timer.get("elapsed_minutes") or 0)
        if elapsed_minutes <= threshold_minutes:
            return

        task_title = str(active_timer.get("task_title") or "Untitled Task")
        notifications.notify_timer_warning(task_title, elapsed_minutes)
    except Exception as e:
        console.print(f"[bold red]Timer reminder failed:[/bold red] {e}")


def schedule_vip_check():
    """Run every 30 minutes during working hours (09:00-18:00) to check for VIP emails."""
    try:
        if not email_integration.GMAIL_AVAILABLE:
            return
        
        vip_emails = email_integration.check_vip_emails(30)
        
        if not vip_emails:
            return

        for email in vip_emails:
            sender_name = email.get("sender", "Unknown")
            subject = email.get("subject", "")
            msg_id = email.get("id", "")[:8]

            notifications.notify_vip_email(sender_name, subject, msg_id)
    
    except Exception as e:
        console.print(f"[bold yellow]VIP email check failed:[/bold yellow] {e}")


def schedule_habit_reminder():
    """Run daily at 21:00 and remind about habits not yet logged today."""
    try:
        today_habits = habits.get_today_habits() or []
        unlogged = [h for h in today_habits if not h.get("logged_today")]

        if not unlogged:
            return

        names = [str(item.get("name") or "").strip() for item in unlogged]
        names = [name for name in names if name]
        if not names:
            return

        notifications.notify_habit_reminder(unlogged)
    except Exception:
        # Non-fatal scheduler hook.
        pass


def _as_datetime(value):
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


def _format_date(value):
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d")
    return str(value or "-")


def schedule_morning_brief_notification():
    """Run daily at 08:00 and notify about the morning brief."""
    try:
        unread_emails = "?"
        if email_integration.GMAIL_AVAILABLE:
            unread_emails = len(email_integration.get_unread_emails() or [])

        stats = {
            "events": len(calendar_integration.get_today_events() or []),
            "tasks_due": len(task_store.get_due_today() or []),
            "unread_emails": unread_emails,
        }
        notifications.notify_daily_brief_ready(stats)

        brief_renderable = briefing.get_brief()
        if brief_renderable:
            sys.stdout.write("\n")
            sys.stdout.flush()
            console.print(brief_renderable)
    except Exception:
        pass


def schedule_workflow_checks():
    """Run every 15 minutes and evaluate daily_time workflows."""
    try:
        now = datetime.now().astimezone()
        workflows.check_triggers(
            "daily_time",
            {
                "current_time": now,
                "time": now.strftime("%H:%M"),
            },
        )
    except Exception:
        pass


def _safe_int(value, default: int = 0) -> int:
    try:
        return int(value)
    except Exception:
        return default


def _weekly_report_window() -> tuple[date, date]:
    now = datetime.now().astimezone()
    return (now - timedelta(days=6)).date(), now.date()


def _weekly_report_summary() -> dict:
    start, end = _weekly_report_window()

    completed_tasks = []
    for task in task_store.get_tasks(status="done") or []:
        completed_at = _as_datetime(task.get("completed_at"))
        if completed_at and start <= completed_at.date() <= end:
            completed_tasks.append(task)

    habit_rates = []
    for habit in habits.get_habits(active_only=True) or []:
        history = habits.get_habit_history(habit.get("id"), days=7) or []
        total_days = len(history)
        done_days = len([day for day in history if day.get("logged")])
        rate = round((done_days / max(1, total_days)) * 100, 1)
        habit_rates.append({"habit": habit.get("name"), "rate": rate})

    entries = journal.get_entries(start_date=start, end_date=end, limit=200) or []
    mood_score = {"terrible": 1, "bad": 2, "meh": 3, "good": 4, "great": 5}
    mood_values = [mood_score[str(entry.get("mood") or "").lower()] for entry in entries if str(entry.get("mood") or "").lower() in mood_score]
    mood_avg = round(sum(mood_values) / len(mood_values), 2) if mood_values else 0.0

    done_count = len(completed_tasks)
    habit_count = len(habit_rates)
    mood_label = f"{mood_avg:.2f}" if mood_values else "n/a"

    summary = {
        "week_start": start,
        "week_end": end,
        "tasks_completed_count": done_count,
        "tasks_completed_list": [str(task.get("title") or "Untitled") for task in completed_tasks[:20]],
        "habit_completion_rates": habit_rates,
        "mood_average_score": mood_avg,
        "mood_average_label": mood_label,
        "journal_entries_count": len(entries),
        "journal_word_count": sum(_safe_int(entry.get("word_count")) for entry in entries),
        "completed_task_titles": [str(task.get("title") or "Untitled") for task in completed_tasks[:10]],
        "habits_count": habit_count,
    }
    return summary


def _weekly_report_text(summary: dict) -> str:
    start = summary.get("week_start")
    end = summary.get("week_end")
    start_text = start.isoformat() if hasattr(start, "isoformat") else str(start)
    end_text = end.isoformat() if hasattr(end, "isoformat") else str(end)

    lines = [
        f"Weekly report: {start_text} to {end_text}",
        f"Tasks completed: {summary.get('tasks_completed_count', 0)}",
        f"Habits reviewed: {summary.get('habits_count', 0)}",
        f"Mood average: {summary.get('mood_average_label', 'n/a')}",
        f"Journal entries: {summary.get('journal_entries_count', 0)}",
    ]

    tasks = summary.get("completed_task_titles") or []
    if tasks:
        lines.append("Completed tasks:")
        lines.extend([f"- {title}" for title in tasks])

    habit_rates = summary.get("habit_completion_rates") or []
    if habit_rates:
        lines.append("Habit completion:")
        lines.extend([f"- {item.get('habit')}: {item.get('rate')}%" for item in habit_rates[:10]])

    return "\n".join(lines)


def generate_weekly_report() -> str:
    """Build weekly productivity summary and save it to journal."""
    summary = _weekly_report_summary()
    report = _weekly_report_text(summary)

    try:
        journal.create_entry(report, tags=["weekly-report"])
    except Exception:
        pass

    return report


def schedule_weekly_report_notification():
    """Run every Sunday at 18:00 to generate and notify the weekly report."""
    try:
        summary = _weekly_report_summary()
        report_text = _weekly_report_text(summary)
        telegram_message = (
            f"<b>Weekly Report</b>\n"
            f"<b>Range:</b> {html.escape(summary['week_start'].isoformat())} to {html.escape(summary['week_end'].isoformat())}\n"
            f"<b>Tasks completed:</b> {summary.get('tasks_completed_count', 0)}\n"
            f"<b>Habits reviewed:</b> {summary.get('habits_count', 0)}\n"
            f"<b>Mood average:</b> {html.escape(str(summary.get('mood_average_label', 'n/a')))}\n"
            f"<b>Journal entries:</b> {summary.get('journal_entries_count', 0)}\n"
            f"<b>Summary:</b>\n{html.escape(report_text)}"
        )
        telegram.send_message(telegram_message)
        try:
            journal.create_entry(report_text, tags=["weekly-report"])
        except Exception:
            pass

        sys.stdout.write("\n")
        sys.stdout.flush()
        console.print(Panel(report_text, title="Weekly Report", border_style="cyan"))
    except Exception:
        pass


def schedule_weekly_report():
    """Backward-compatible wrapper for the weekly report job."""
    schedule_weekly_report_notification()


def schedule_end_of_day_summary():
    """Run daily at 18:00, trigger workflows, print EOD summary, and notify Telegram."""
    try:
        workflows.check_triggers("daily_time", {"time": "18:00", "current_time": datetime.now().astimezone()})
    except Exception:
        pass

    try:
        eod = briefing.get_eod_summary()
        if eod:
            sys.stdout.write("\n")
            sys.stdout.flush()
            console.print(eod)
    except Exception:
        pass

    try:
        stats = habits.get_habit_stats() or {}
        mood = journal.get_mood_today() or {}
        notifications.notify(
            "EOD summary",
            f"Habits done/pending: {int(stats.get('completed_today') or 0)}/{int(stats.get('pending_today') or 0)}\nMood: {mood.get('mood') or 'not logged'}",
            urgency="normal",
            notification_type=None,
        )
    except Exception:
        pass
