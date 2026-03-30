"""Calendar handler compatibility layer.

This module exposes calendar/reminder handlers under the Phase 4
assistant.core.handlers package structure while delegating to the
existing command implementations.
"""


def handle_calendar(args: list):
    from assistant.core import commands as legacy_commands
    return legacy_commands.handle_calendar(args)


def handle_remind(args: list):
    from assistant.core import commands as legacy_commands
    return legacy_commands.handle_remind(args)


def handle_reminders(args: list):
    from assistant.core import commands as legacy_commands
    return legacy_commands.handle_reminders(args)


def handle_schedule(args: list):
    from assistant.core import commands as legacy_commands
    return legacy_commands.handle_schedule(args)


def handle_freeslots(args: list):
    from assistant.core import commands as legacy_commands
    return legacy_commands.handle_freeslots(args)


def handle_conflicts(args: list):
    from assistant.core import commands as legacy_commands
    return legacy_commands.handle_conflicts(args)
