"""Unified notification manager for terminal and Telegram alerts."""

from __future__ import annotations

import json
from datetime import date, datetime

from rich.panel import Panel
from rich.text import Text

from assistant.integrations import telegram
from assistant.core.memory import get_preference, save_preference
from assistant.utils.display import get_config, print_info


_DEFAULT_NOTIFICATION_TYPES = {
    "reminder_alerts": True,
    "deadline_nudges": True,
    "vip_email_alerts": True,
    "daily_brief_alert": True,
    "habit_reminders": True,
    "timer_warnings": True,
}


def _notifications_config() -> dict:
    config = get_config() or {}
    notifications_cfg = config.get("notifications", {}) or {}
    merged = dict(_DEFAULT_NOTIFICATION_TYPES)
    merged.update({key: bool(value) for key, value in notifications_cfg.items()})
    return merged


def _is_enabled(notification_type: str | None) -> bool:
    if not notification_type:
        return True
    return bool(_notifications_config().get(notification_type, True))


def _panel(title: str, body: str, urgency: str) -> Panel:
    styles = {
        "critical": "red",
        "warning": "yellow",
        "normal": "cyan",
        "success": "green",
    }
    style = styles.get(str(urgency or "normal").lower(), "cyan")
    return Panel(Text(str(body or "")), title=str(title or "Notification"), border_style=style)


def _format_when(remind_at) -> str:
    if remind_at is None:
        return ""
    if isinstance(remind_at, datetime):
        return remind_at.strftime("%Y-%m-%d %H:%M")
    if isinstance(remind_at, date):
        return remind_at.isoformat()
    return str(remind_at).strip()


def _update_stats(notification_type: str | None) -> None:
    key_type = str(notification_type or "general").strip() or "general"
    today_key = f"notif_stats_{date.today().isoformat()}"

    stats = {}
    raw = get_preference(today_key)
    if raw:
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                stats = parsed
        except Exception:
            stats = {}

    stats[key_type] = int(stats.get(key_type) or 0) + 1
    try:
        save_preference(today_key, json.dumps(stats))
    except Exception:
        pass


def notify(title: str, body: str, urgency: str = "normal", notification_type: str | None = None) -> dict:
    """Central notification function used by the assistant."""
    panel = _panel(title, body, urgency)
    try:
        print_info(panel)
    except Exception:
        pass

    telegram_sent = False
    if _is_enabled(notification_type) and telegram.TELEGRAM_AVAILABLE:
        telegram_sent = bool(telegram.send_notification(str(title or "Notification"), str(body or ""), urgency=urgency))

    _update_stats(notification_type)
    return {"terminal": True, "telegram": telegram_sent}


def notify_reminder(message: str, remind_at=None):
    """Send reminder notification."""
    body = str(message or "").strip()
    when = _format_when(remind_at)
    if when:
        body = f"{body}\nWhen: {when}"
    return notify("Reminder", body, urgency="warning", notification_type="reminder_alerts")


def notify_deadline(task_title: str, due_date, days_overdue: int = 0):
    """Send deadline warning or alert."""
    overdue = int(days_overdue or 0)
    urgency = "critical" if overdue > 0 else "warning"
    title = "Deadline Alert" if overdue > 0 else "Deadline Today"

    due_text = _format_when(due_date) or "Unknown"
    lines = [f"Task: {str(task_title or 'Untitled Task').strip()}", f"Due: {due_text}"]
    if overdue > 0:
        lines.append(f"Days overdue: {overdue}")
    return notify(title, "\n".join(lines), urgency=urgency, notification_type="deadline_nudges")


def notify_vip_email(sender: str, subject: str, email_id: str):
    """Send VIP email notification."""
    body = (
        f"From: {str(sender or 'Unknown').strip()}\n"
        f"Subject: {str(subject or '(no subject)').strip()}\n"
        f"Open PA: /email read {str(email_id or '').strip()}"
    )
    return notify("VIP Email", body, urgency="warning", notification_type="vip_email_alerts")


def notify_daily_brief_ready(stats: dict):
    """Notify that the daily brief is ready."""
    stats = stats if isinstance(stats, dict) else {}
    unread = stats.get("unread_emails", 0)
    try:
        unread_value = int(unread or 0)
    except Exception:
        unread_value = str(unread or "?").strip() or "?"
    body = (
        f"Events: {int(stats.get('events') or 0)} | "
        f"Tasks due: {int(stats.get('tasks_due') or 0)} | "
        f"Unread emails: {unread_value}\n"
        "Open PA: /brief"
    )
    return notify("Good morning! Daily brief ready", body, urgency="normal", notification_type="daily_brief_alert")


def notify_habit_reminder(unlogged_habits: list):
    """Notify about habits that have not been logged today."""
    names = [str(item.get("name") or "").strip() for item in (unlogged_habits or []) if str(item.get("name") or "").strip()]
    body = (
        "Not logged today: " + (", ".join(names) if names else "None") + "\n"
        "Open PA: /habit done <name>"
    )
    return notify("Habit Check-in", body, urgency="normal", notification_type="habit_reminders")


def notify_timer_warning(task_title: str, elapsed_minutes: int):
    """Notify about a timer that has been running too long."""
    total_minutes = max(0, int(elapsed_minutes or 0))
    hours, minutes = divmod(total_minutes, 60)
    elapsed_text = f"{hours}h {minutes}m" if hours else f"{minutes}m"
    body = f"{str(task_title or 'Untitled Task').strip()} has been running for {elapsed_text}\nOpen PA: /timer stop"
    return notify("Timer Still Running", body, urgency="warning", notification_type="timer_warnings")


def get_notification_stats() -> dict:
    """Return today's notification counters by type."""
    today_key = f"notif_stats_{date.today().isoformat()}"
    stats = dict(_DEFAULT_NOTIFICATION_TYPES)
    raw = get_preference(today_key)
    if not raw:
        return stats

    try:
        parsed = json.loads(raw)
        if isinstance(parsed, dict):
            for key, value in parsed.items():
                try:
                    stats[key] = int(value or 0)
                except Exception:
                    stats[key] = 0
    except Exception:
        pass

    return stats