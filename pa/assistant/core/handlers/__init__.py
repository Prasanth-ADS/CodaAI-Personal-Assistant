"""Command handlers package."""

from assistant.core.handlers import calendar
from assistant.core.handlers import tasks
from assistant.core.handlers import email
from assistant.core.handlers import knowledge
from assistant.core.handlers import tracking
from assistant.core.handlers import telegram_handler

__all__ = ["calendar", "tasks", "email", "knowledge", "tracking", "telegram_handler"]
