"""Telegram command handlers for the CLI."""

from __future__ import annotations

import asyncio
import inspect
import json
from pathlib import Path

import yaml
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from assistant.features import notifications
from assistant.integrations import telegram
from assistant.utils.display import console, get_config, print_error, print_info, print_success


CONFIG_PATH = Path(__file__).resolve().parents[3] / "config.yaml"

_TYPE_MAP = {
    "reminders": ("reminder_alerts", "Reminder alerts"),
    "deadlines": ("deadline_nudges", "Deadline nudges"),
    "vip": ("vip_email_alerts", "VIP email alerts"),
    "brief": ("daily_brief_alert", "Daily brief alerts"),
    "habits": ("habit_reminders", "Habit reminders"),
    "timer": ("timer_warnings", "Timer warnings"),
}


def _telegram_cfg() -> dict:
    return (get_config() or {}).get("telegram", {}) or {}


def _notifications_cfg() -> dict:
    cfg = get_config() or {}
    notifications_cfg = cfg.get("notifications", {}) or {}
    return {
        "reminder_alerts": bool(notifications_cfg.get("reminder_alerts", True)),
        "deadline_nudges": bool(notifications_cfg.get("deadline_nudges", True)),
        "vip_email_alerts": bool(notifications_cfg.get("vip_email_alerts", True)),
        "daily_brief_alert": bool(notifications_cfg.get("daily_brief_alert", True)),
        "habit_reminders": bool(notifications_cfg.get("habit_reminders", True)),
        "timer_warnings": bool(notifications_cfg.get("timer_warnings", True)),
    }


def _mask_chat_id(chat_id: str) -> str:
    text = str(chat_id or "").strip()
    if len(text) <= 4:
        return text
    return f"...{text[-4:]}"


def _notification_label(notification_key: str) -> str:
    return {
        "reminder_alerts": "Reminder alerts",
        "deadline_nudges": "Deadline nudges",
        "vip_email_alerts": "VIP email alerts",
        "daily_brief_alert": "Daily brief alerts",
        "habit_reminders": "Habit reminders",
        "timer_warnings": "Timer warnings",
    }.get(notification_key, notification_key.replace("_", " ").title())


def _save_config_notifications(notifications_cfg: dict) -> bool:
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            cfg = yaml.safe_load(f) or {}

        cfg["notifications"] = notifications_cfg
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            yaml.safe_dump(cfg, f, sort_keys=False, allow_unicode=True)

        try:
            import assistant.utils.display as display_module

            display_module._config = None
        except Exception:
            pass
        return True
    except Exception:
        return False


def _print_setup_guide() -> None:
    telegram.get_chat_id_instructions()
    console.print(
        Panel(
            "\n".join(
                [
                    "[bold yellow]Telegram setup checklist:[/bold yellow]",
                    "1. Create your bot with @BotFather",
                    "2. Copy the bot token into config.yaml under telegram.bot_token",
                    "3. Get your chat_id using the getUpdates URL",
                    "4. Add the chat_id into config.yaml under telegram.chat_id",
                    "5. Run /telegram test to verify the connection",
                ]
            ),
            title="Telegram Setup",
            border_style="yellow",
        )
    )


def _render_status_table() -> None:
    stats = notifications.get_notification_stats()
    cfg = _notifications_cfg()

    table = Table(title="Telegram Notifications")
    table.add_column("Type", style="cyan")
    table.add_column("Enabled", style="white")
    table.add_column("Sent Today", style="green", justify="right")

    for key in [
        "reminder_alerts",
        "deadline_nudges",
        "vip_email_alerts",
        "daily_brief_alert",
        "habit_reminders",
        "timer_warnings",
    ]:
        enabled = bool(cfg.get(key, True))
        sent_today = int(stats.get(key) or 0)
        table.add_row(
            _notification_label(key),
            "[green]Enabled[/green]" if enabled else "[red]Disabled[/red]",
            str(sent_today),
        )

    console.print(table)


def _bot_username() -> str:
    bot = telegram.get_bot()
    if bot is None:
        return "unknown"

    try:
        me = bot.get_me()
        if inspect.isawaitable(me):
            me = asyncio.run(me)
        username = str(getattr(me, "username", "") or "").strip()
        if username:
            return f"@{username.lstrip('@')}"
    except Exception:
        pass

    return str(getattr(bot, "username", None) or getattr(bot, "first_name", None) or "unknown")


def handle_telegram(args: list):
    """Handle /telegram management commands."""
    sub = str(args[0]).strip().lower() if args else ""

    if not sub:
        if telegram.TELEGRAM_AVAILABLE:
            bot = telegram.get_bot()
            cfg = _telegram_cfg()
            chat_id = _mask_chat_id(cfg.get("chat_id"))
            username = _bot_username() if bot is not None else "unknown"

            console.print(
                Panel(
                    "\n".join(
                        [
                            "[bold green]Telegram connected[/bold green]",
                            f"Bot: {username}",
                            f"Chat ID: {chat_id}",
                        ]
                    ),
                    title="Telegram Status",
                    border_style="green",
                )
            )
            _render_status_table()
            return

        _print_setup_guide()
        return

    if sub == "test":
        message = (
            "Test from your Personal Assistant!\n"
            "If you see this, Telegram notifications are working."
        )
        if telegram.send_message(message):
            print_success("Test message sent")
        else:
            print_error("Test message failed")
        return

    if sub in {"on", "off"}:
        if len(args) < 2:
            print_error("Usage: /telegram on|off <reminders|deadlines|vip|brief|habits|timer>")
            return

        short_type = str(args[1]).strip().lower()
        mapped = _TYPE_MAP.get(short_type)
        if not mapped:
            print_error("Unknown notification type")
            return

        notification_key, label = mapped
        notifications_cfg = _notifications_cfg()
        notifications_cfg[notification_key] = sub == "on"
        if not _save_config_notifications(notifications_cfg):
            print_error("Could not update config.yaml")
            return

        print_success(f"{label} {'enabled' if sub == 'on' else 'disabled'}")
        return

    if sub == "status":
        _render_status_table()
        return

    if sub == "setup":
        _print_setup_guide()
        return

    print_error("Usage: /telegram | /telegram test | /telegram on <type> | /telegram off <type> | /telegram status | /telegram setup")


def handle_notify(args: list):
    """Handle /notify for quick self-notifications."""
    message = " ".join(args).strip() if args else ""
    if not message:
        print_error("Usage: /notify <message>")
        return

    result = notifications.notify("Notification", message, urgency="normal")
    if result.get("telegram"):
        print_success("Sent to Telegram")
    else:
        print_info("Sent to terminal")