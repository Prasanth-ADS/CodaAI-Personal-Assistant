"""Task handler compatibility layer.

This module exposes task-related handlers under the Phase 4
assistant.core.handlers package structure while delegating to the
existing command implementations.
"""


def handle_tasks(args: list):
    from assistant.core import commands as legacy_commands
    return legacy_commands.handle_tasks(args)


def handle_add_task(args: list):
    from assistant.core import commands as legacy_commands
    return legacy_commands.handle_add_task(args)


def handle_complete_task(args: list):
    from assistant.core import commands as legacy_commands
    return legacy_commands.handle_complete_task(args)


def handle_task_search(args: list):
    from assistant.core import commands as legacy_commands
    return legacy_commands.handle_task_search(args)


def handle_projects(args: list):
    from assistant.core import commands as legacy_commands
    return legacy_commands.handle_projects(args)


def handle_overdue(args: list):
    from assistant.core import commands as legacy_commands
    return legacy_commands.handle_overdue(args)


def handle_meeting(args: list):
    from assistant.core import commands as legacy_commands
    return legacy_commands.handle_meeting(args)


def handle_brief(args: list):
    from assistant.core import commands as legacy_commands
    return legacy_commands.handle_brief(args)


def handle_eod(args: list):
    from assistant.core import commands as legacy_commands
    return legacy_commands.handle_eod(args)
