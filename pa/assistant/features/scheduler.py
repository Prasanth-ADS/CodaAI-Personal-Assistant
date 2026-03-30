"""Background reminder scheduling with APScheduler and PostgreSQL persistence."""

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
from assistant.features import task_manager

console = Console()
_scheduler = None
_scheduler_lock = threading.Lock()


def _job_id(reminder_id: int) -> str:
    return f"reminder_{reminder_id}"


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
            
            _scheduler.add_job(
                schedule_deadline_nudges,
                trigger="cron",
                hour=8,
                minute=0,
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
        # Keep prompt_toolkit input visually clean if user is typing.
        sys.stdout.write("\n")
        sys.stdout.flush()
        console.print(
            Panel(
                f"[bold yellow][BELL][/bold yellow] {message}",
                title=f"Reminder #{reminder_id}",
                border_style="magenta",
            )
        )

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
    """Print a task nudge panel with appropriate color coding."""
    if not task:
        return
    
    task_id = task.get("id")
    title = task.get("title", "Untitled Task")
    project = task.get("project", "-")
    
    # Color coding by urgency
    if urgency == "overdue":
        color = "red"
        label = "OVERDUE"
        due_dt = None
        try:
            from assistant.core.commands import _as_datetime
            from assistant.utils.display import format_datetime
            due_dt = _as_datetime(task.get("due_date"))
            if due_dt:
                days_overdue = (datetime.now().date() - due_dt.date()).days
                label = f"OVERDUE ({days_overdue} days)"
        except Exception:
            pass
    elif urgency == "due_today":
        color = "yellow"
        label = "DUE TODAY"
    else:  # upcoming
        color = "blue"
        label = "UPCOMING"
    
    sys.stdout.write("\n")
    sys.stdout.flush()
    
    panel_text = f"[bold {color}]{label}[/bold {color}]\n"
    panel_text += f"Task: {title}\n"
    panel_text += f"Project: {project}"
    
    console.print(
        Panel(
            panel_text,
            title="Deadline Reminder",
            border_style=color,
        )
    )
    
    # Log the nudge to prevent duplicates
    save_nudge_log(task_id, urgency)


def schedule_deadline_nudges():
    """Run daily at 08:00 to nudge overdue and due-today tasks."""
    try:
        overdue_tasks = task_manager.get_overdue_tasks() or []
        due_today_tasks = task_manager.get_due_today() or []
        
        overdue_count = 0
        due_today_count = 0
        
        # Nudge overdue tasks
        for task in overdue_tasks:
            if not was_nudged_today(task.get("id")):
                _nudge_task(task, "overdue")
                overdue_count += 1
        
        # Nudge due-today tasks
        for task in due_today_tasks:
            if not was_nudged_today(task.get("id")):
                _nudge_task(task, "due_today")
                due_today_count += 1
        
        # Print summary if any nudges were fired
        if overdue_count > 0 or due_today_count > 0:
            sys.stdout.write("\n")
            sys.stdout.flush()
            summary = f"[cyan]{overdue_count}[/cyan] overdue, [yellow]{due_today_count}[/yellow] due today"
            console.print(
                Panel(
                    summary,
                    title="Deadline Summary",
                    border_style="cyan",
                )
            )
    except Exception as e:
        console.print(f"[bold red]Deadline nudges failed:[/bold red] {e}")


def schedule_upcoming_deadline_warning():
    """Run daily at 08:00 to warn about tasks due in next 2 days."""
    try:
        now = datetime.now()
        upcoming_cutoff = now + timedelta(days=2)
        
        # Get all tasks and filter for those due in next 2 days
        all_tasks = task_manager.get_tasks() or []
        from assistant.core.commands import _as_datetime
        
        upcoming = []
        for task in all_tasks:
            if task.get("status") == "done":
                continue
            
            due_dt = _as_datetime(task.get("due_date"))
            if due_dt and now <= due_dt <= upcoming_cutoff:
                upcoming.append(task)
        
        if not upcoming:
            return
        
        sys.stdout.write("\n")
        sys.stdout.flush()
        
        warning_text = f"[cyan]{len(upcoming)} task{'s' if len(upcoming) != 1 else ''} due in the next 2 days[/cyan]"
        console.print(
            Panel(
                warning_text,
                title="Upcoming Deadlines",
                border_style="blue",
            )
        )
    except Exception as e:
        console.print(f"[bold red]Upcoming deadline warning failed:[/bold red] {e}")


def schedule_vip_check():
    """Run every 30 minutes during working hours (09:00-18:00) to check for VIP emails."""
    try:
        from assistant.integrations.email import check_vip_emails
        
        vip_emails = check_vip_emails(last_n_minutes=30)
        
        if not vip_emails:
            return
        
        # Print alert for each VIP email
        sys.stdout.write("\n")
        sys.stdout.flush()
        
        email_list = []
        for email in vip_emails:
            sender_name = email.get("sender", "Unknown")
            subject = email.get("subject", "")
            date = email.get("date", datetime.now())
            msg_id = email.get("id", "")[:8]
            
            email_list.append(f"{sender_name}: {subject} ({msg_id})")
        
        alert_text = "\n".join(email_list)
        console.print(
            Panel(
                alert_text,
                title="✨ VIP Email Alert",
                border_style="cyan",
                subtitle=(
                    f"[dim]Type [cyan]/email read <id>[/cyan] to open[/dim]"
                ),
            )
        )
    
    except Exception as e:
        console.print(f"[bold yellow]VIP email check failed:[/bold yellow] {e}")
