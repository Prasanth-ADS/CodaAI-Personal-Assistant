"""Command handlers package."""

from assistant.core.handlers import calendar
from assistant.core.handlers import tasks
from assistant.core.handlers import email
from assistant.core.handlers import knowledge

__all__ = ["calendar", "tasks", "email", "knowledge"]
