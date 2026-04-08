"""Workflow management command handlers."""

from contextlib import suppress
from datetime import datetime

from rich.table import Table

from assistant.features import workflows
from assistant.utils.display import console, print_error, print_info, print_success

TRIGGER_OPTIONS = [
    "new_urgent_email",
    "task_overdue",
    "habit_streak_broken",
    "daily_time",
    "keyword_in_message",
]

ACTION_OPTIONS = [
    "send_slack",
    "create_task",
    "send_email",
    "log_to_journal",
    "run_command",
]

TEMPLATES = {
    "1": {
        "name": "Email to task",
        "trigger_type": "new_urgent_email",
        "trigger_config": {"threshold": 4},
        "action_type": "create_task",
        "action_config": {"title": "Reply to: {subject}", "priority": "high"},
    },
    "2": {
        "name": "Daily Slack brief",
        "trigger_type": "daily_time",
        "trigger_config": {"time": "08:30"},
        "action_type": "send_slack",
        "action_config": {"message": "Good morning! Your daily brief is ready. Open PA to view."},
    },
    "3": {
        "name": "Broken streak alert",
        "trigger_type": "habit_streak_broken",
        "trigger_config": {},
        "action_type": "send_slack",
        "action_config": {"message": "Streak broken for {habit_name}!"},
    },
    "4": {
        "name": "Overdue task nudge",
        "trigger_type": "task_overdue",
        "trigger_config": {},
        "action_type": "send_slack",
        "action_config": {"message": "Task overdue: {task_title} was due {due_date}"},
    },
}


def _format_last_run(value) -> str:
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d %H:%M")
    return str(value)[:16] if value else "-"


def _find_workflow(workflow_id):
    try:
        wf_id = int(workflow_id)
    except Exception:
        return None

    return next(
        (w for w in workflows.get_workflows(active_only=False) if int(w.get("id") or 0) == wf_id),
        None,
    )


def _choose_from_numbered_list(options: list, prompt_text: str):
    for idx, option in enumerate(options, start=1):
        console.print(f"  {idx}. {option}")

    raw = input(prompt_text).strip()
    selected = None
    with suppress(Exception):
        selected = int(raw)
    if selected is not None and 1 <= selected <= len(options):
        return options[selected - 1]
    return None


def _collect_trigger_config(trigger_type: str) -> dict:
    cfg = {}

    match trigger_type:
        case "daily_time":
            cfg["time"] = input("What time? (HH:MM): ").strip()
        case "keyword_in_message":
            cfg["keyword"] = input("What keyword to watch for?: ").strip()
        case "new_urgent_email":
            value = input("Minimum urgency score (1-5)?: ").strip()
            with suppress(Exception):
                cfg["threshold"] = max(1, min(5, int(value)))
            if "threshold" not in cfg:
                cfg["threshold"] = 4
        case "task_overdue":
            scope = input("Watch all tasks or specific project?: ").strip()
            if scope and scope.lower() not in {"all", "all tasks"}:
                cfg["project"] = scope
        case "habit_streak_broken":
            if habit_name := input("Which habit name?: ").strip():
                cfg["habit_name"] = habit_name
        case _:
            pass

    return cfg


def _collect_action_config(action_type: str) -> dict:
    cfg = {}

    match action_type:
        case "send_slack":
            cfg["channel"] = input("Channel?: ").strip()
            cfg["message"] = input("Message template?: ").strip()
        case "create_task":
            cfg["title"] = input("Task title template?: ").strip()
            cfg["priority"] = input("Priority?: ").strip() or "medium"
        case "send_email":
            cfg["to"] = input("To?: ").strip()
            cfg["subject"] = input("Subject template?: ").strip()
        case "log_to_journal":
            cfg["text"] = input("Entry template?: ").strip()
        case "run_command":
            cfg["command"] = input("Which command?: ").strip()
        case _:
            pass

    return cfg


def _run_add_wizard():
    print_info("Step 1 - Workflow name")
    name = input("Workflow name: ").strip()
    if not name:
        print_error("Workflow name is required")
        return

    print_info("Built-in templates (optional)")
    console.print("  0. Custom workflow")
    console.print("  1. Email to task")
    console.print("  2. Daily Slack brief")
    console.print("  3. Broken streak alert")
    console.print("  4. Overdue task nudge")
    template_choice = input("Template number (0 for custom): ").strip()

    trigger_type = None
    trigger_config = {}
    action_type = None
    action_config = {}

    template = TEMPLATES.get(template_choice)
    if template:
        trigger_type = template["trigger_type"]
        trigger_config = dict(template.get("trigger_config") or {})
        action_type = template["action_type"]
        action_config = dict(template.get("action_config") or {})
        print_info(f"Using template: {template.get('name')}")
    else:
        print_info("Step 2 - Trigger type")
        trigger_type = _choose_from_numbered_list(TRIGGER_OPTIONS, "Trigger type: ")
        if not trigger_type:
            print_error("Invalid trigger selection")
            return

        print_info("Step 3 - Trigger config")
        trigger_config = _collect_trigger_config(trigger_type)

        print_info("Step 4 - Action type")
        action_type = _choose_from_numbered_list(ACTION_OPTIONS, "Action type: ")
        if not action_type:
            print_error("Invalid action selection")
            return

        print_info("Step 5 - Action config")
        action_config = _collect_action_config(action_type)

    confirm = input(f"Create workflow '{name}'? (y/n): ").strip().lower()
    if confirm not in {"y", "yes"}:
        print_info("Cancelled")
        return

    workflow = workflows.create_workflow(
        name=name,
        trigger_type=trigger_type,
        trigger_config=trigger_config,
        action_type=action_type,
        action_config=action_config,
    )

    if not workflow:
        print_error("Failed to create workflow")
        return

    print_success(
        f"Workflow created: #{workflow.get('id')} {workflow.get('name')}"
        f" ({workflow.get('trigger_type')} -> {workflow.get('action_type')})"
    )


def _show_workflows_table():
    items = workflows.get_workflows(active_only=False)
    if not items:
        print_info("No workflows found. Use /workflow add")
        return

    table = Table(title="Workflows")
    table.add_column("ID", style="dim", width=5)
    table.add_column("Name", style="cyan")
    table.add_column("Trigger", style="white")
    table.add_column("Action", style="white")
    table.add_column("Active", style="white", width=8)
    table.add_column("Runs", style="yellow", width=8, justify="right")
    table.add_column("Last Run", style="magenta", width=18)

    for workflow in items:
        active_dot = "[green]●[/green]" if workflow.get("active") else "[red]●[/red]"
        table.add_row(
            str(workflow.get("id")),
            str(workflow.get("name") or ""),
            str(workflow.get("trigger_type") or ""),
            str(workflow.get("action_type") or ""),
            active_dot,
            str(int(workflow.get("run_count") or 0)),
            _format_last_run(workflow.get("last_run")),
        )

    console.print(table)


def _show_logs(workflow_id):
    logs = workflows.get_workflow_logs(workflow_id, limit=10)
    if not logs:
        print_info("No logs found")
        return

    table = Table(title=f"Workflow Logs #{workflow_id}")
    table.add_column("When", style="cyan", width=18)
    table.add_column("Success", style="white", width=10)
    table.add_column("Result", style="white")

    for log in logs:
        success = log.get("success")
        if success is True:
            success_text = "[green]yes[/green]"
        elif success is False:
            success_text = "[red]no[/red]"
        else:
            success_text = "-"

        table.add_row(
            _format_last_run(log.get("triggered_at")),
            success_text,
            str(log.get("result") or ""),
        )

    console.print(table)


def handle_workflow(args: list):
    """Handle /workflow command family."""
    if not args:
        _show_workflows_table()
        return

    sub = str(args[0]).strip().lower()

    if sub == "add":
        _run_add_wizard()
        return

    if sub == "toggle" and len(args) > 1:
        state = workflows.toggle_workflow(args[1])
        if state is None:
            print_error("Workflow not found")
            return
        print_success(f"Workflow is now {'active' if state else 'inactive'}")
        return

    if sub == "delete" and len(args) > 1:
        workflow = _find_workflow(args[1])
        if not workflow:
            print_error("Workflow not found")
            return

        confirm = input(f"Delete workflow '{workflow.get('name')}'? (y/n): ").strip().lower()
        if confirm not in {"y", "yes"}:
            print_info("Cancelled")
            return

        if workflows.delete_workflow(workflow.get("id")):
            print_success("Workflow deleted")
        else:
            print_error("Failed to delete workflow")
        return

    if sub == "logs" and len(args) > 1:
        _show_logs(args[1])
        return

    if sub == "run" and len(args) > 1:
        workflow = _find_workflow(args[1])
        if not workflow:
            print_error("Workflow not found")
            return

        if ok := workflows.execute_workflow(workflow, {}):
            print_success("Workflow executed successfully")
        else:
            print_error("Workflow execution failed")
        return

    print_error("Usage: /workflow | /workflow add | /workflow toggle <id> | /workflow delete <id> | /workflow logs <id> | /workflow run <id>")
