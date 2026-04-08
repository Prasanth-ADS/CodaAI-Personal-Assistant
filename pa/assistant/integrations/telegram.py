"""Telegram integration for phone notifications."""

from __future__ import annotations

import asyncio
import html
import importlib
import inspect
from typing import Any

from rich.console import Console
from rich.panel import Panel

from assistant.utils.display import get_config

console = Console()

TELEGRAM_AVAILABLE = False

_bot = None
_bot_token_cache = None
_setup_hint_printed = False


def _telegram_config() -> dict:
    config = get_config() or {}
    return config.get("telegram", {}) or {}


def _is_placeholder_token(token: str) -> bool:
    value = str(token or "").strip()
    return not value or value == "your-bot-token" or value.startswith("your-")


def _print_setup_guide_once() -> None:
    global _setup_hint_printed

    if _setup_hint_printed:
        return

    _setup_hint_printed = True
    console.print(
        Panel(
            "\n".join(
                [
                    "[bold yellow]Telegram bot token missing. Setup guide:[/bold yellow]",
                    "1. Open Telegram, search @BotFather",
                    "2. Send /newbot",
                    "3. Choose a name and username for your bot",
                    "4. Copy the token BotFather gives you",
                    "5. Add it to config.yaml under telegram.bot_token",
                    "6. Follow the chat ID steps below",
                ]
            ),
            title="Telegram Setup",
            border_style="yellow",
        )
    )
    get_chat_id_instructions()


def get_chat_id_instructions() -> None:
    """Print instructions for finding the Telegram chat ID."""
    console.print(
        Panel(
            "\n".join(
                [
                    "[bold cyan]How to find your Telegram chat_id:[/bold cyan]",
                    "1. Start a chat with your bot on Telegram",
                    "2. Send any message to the bot",
                    "3. Visit: https://api.telegram.org/bot<token>/getUpdates",
                    '4. Find "chat":{"id": YOUR_CHAT_ID} in the response',
                    "5. Add that number to config.yaml under telegram.chat_id",
                ]
            ),
            title="Telegram chat_id",
            border_style="cyan",
        )
    )


def get_bot():
    """Return a telegram.Bot instance configured from config.yaml, or None."""
    global _bot
    global _bot_token_cache

    telegram_cfg = _telegram_config()
    if not bool(telegram_cfg.get("enabled", False)):
        return None

    token = str(telegram_cfg.get("bot_token") or "").strip()
    if _is_placeholder_token(token):
        _print_setup_guide_once()
        return None

    if _bot is not None and _bot_token_cache == token:
        return _bot

    try:
        telegram_module = importlib.import_module("telegram")
        Bot = getattr(telegram_module, "Bot")
        _bot = Bot(token=token)
        _bot_token_cache = token
        return _bot
    except Exception:
        return None


def _await_if_needed(result: Any) -> Any:
    if not inspect.isawaitable(result):
        return result

    return asyncio.run(result)


def check_telegram_connection() -> bool:
    """Return True when bot.get_me() succeeds; all errors are silent."""
    try:
        bot = get_bot()
        if bot is None:
            return False

        _await_if_needed(bot.get_me())
        return True
    except Exception:
        return False


def _resolve_chat_id() -> Any:
    telegram_cfg = _telegram_config()
    chat_id = str(telegram_cfg.get("chat_id") or "").strip()
    if not chat_id or chat_id == "your-chat-id":
        return None

    try:
        return int(chat_id)
    except Exception:
        return chat_id


def send_message(text: str, parse_mode: str = "HTML") -> bool:
    """Send a Telegram message to the configured chat_id."""
    try:
        bot = get_bot()
        if bot is None:
            return False

        chat_id = _resolve_chat_id()
        if chat_id is None:
            return False

        body = str(text or "").strip()
        if not body:
            return False

        _await_if_needed(bot.send_message(chat_id=chat_id, text=body, parse_mode=parse_mode))
        return True
    except Exception:
        return False


def send_notification(title: str, body: str, urgency: str = "normal") -> bool:
    """Format and send a notification message based on urgency."""
    levels = {
        "critical": "🔴",
        "warning": "🟡",
        "normal": "🔵",
        "success": "🟢",
    }

    level = str(urgency or "normal").strip().lower()
    icon = levels.get(level, levels["normal"])
    message = (
        f"{icon} <b>{html.escape(str(title or 'Notification').strip())}</b>\n"
        f"{html.escape(str(body or '').strip())}"
    )
    return send_message(message)


def send_daily_brief(summary: str) -> bool:
    """Send a clean daily briefing message to Telegram."""
    summary_text = str(summary or "").strip()
    if not summary_text:
        return False

    message = (
        "🔵 <b>Daily Brief</b>\n"
        "<b>Summary</b>\n"
        f"{html.escape(summary_text)}"
    )
    return send_message(message)


# Set module-level flag on import only if a live connection succeeds.
try:
    if check_telegram_connection():
        TELEGRAM_AVAILABLE = True
except Exception:
    TELEGRAM_AVAILABLE = False