"""If-this-then-that automation engine for the personal assistant."""

from datetime import date, datetime

from psycopg2.extras import Json
from rich.console import Console

from assistant.core.memory import get_connection
from assistant.features import journal, task_manager
from assistant.integrations import slack as slack_integration
from assistant.integrations import email as email_integration

console = Console()

SUPPORTED_TRIGGERS = {
    "new_urgent_email",
    "task_overdue",
    "habit_streak_broken",
    "daily_time",
    "keyword_in_message",
}

SUPPORTED_ACTIONS = {
    "send_slack",
    "create_task",
    "send_email",
    "log_to_journal",
    "run_command",
}


def _workflow_row_to_dict(row) -> dict:
    return {
        "id": int(row[0]),
        "name": row[1],
        "trigger_type": row[2],
        "trigger_config": row[3] or {},
        "action_type": row[4],
        "action_config": row[5] or {},
        "active": bool(row[6]),
        "run_count": int(row[7] or 0),
        "last_run": row[8],
    }


def _safe_format(template: str, context: dict) -> str:
    text = str(template or "")
    try:
        return text.format(**(context or {}))
    except Exception:
        return text


def _coerce_datetime(value):
    if isinstance(value, datetime):
        return value
    if isinstance(value, date):
        return datetime.combine(value, datetime.min.time())

    text = str(value or "").strip()
    if not text:
        return None

    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00"))
    except Exception:
        return None


def create_workflow(name, trigger_type, trigger_config, action_type, action_config):
    """Validate and create a workflow row, returning workflow dict."""
    workflow_name = str(name or "").strip()
    trig = str(trigger_type or "").strip().lower()
    act = str(action_type or "").strip().lower()
    trig_cfg = trigger_config if isinstance(trigger_config, dict) else {}
    act_cfg = action_config if isinstance(action_config, dict) else {}

    if not workflow_name:
        return None

    if trig not in SUPPORTED_TRIGGERS:
        return None

    if act not in SUPPORTED_ACTIONS:
        return None

    try:
        conn = get_connection()
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO workflows (name, trigger_type, trigger_config, action_type, action_config, active)
                    VALUES (%s, %s, %s, %s, %s, TRUE)
                    RETURNING id, name, trigger_type, trigger_config, action_type, action_config, active, run_count, last_run
                    """,
                    (workflow_name, trig, Json(trig_cfg), act, Json(act_cfg)),
                )
                row = cur.fetchone()
                return _workflow_row_to_dict(row) if row else None
    except Exception as e:
        console.print(f"[bold red]Workflow create failed:[/bold red] {e}")
        return None


def get_workflows(active_only=True) -> list:
    """Return workflow dicts, optionally filtered to active only."""
    try:
        conn = get_connection()
        with conn:
            with conn.cursor() as cur:
                if active_only:
                    cur.execute(
                        """
                        SELECT id, name, trigger_type, trigger_config, action_type, action_config, active, run_count, last_run
                        FROM workflows
                        WHERE active = TRUE
                        ORDER BY created_at ASC
                        """
                    )
                else:
                    cur.execute(
                        """
                        SELECT id, name, trigger_type, trigger_config, action_type, action_config, active, run_count, last_run
                        FROM workflows
                        ORDER BY active DESC, created_at ASC
                        """
                    )
                rows = cur.fetchall()
        return [_workflow_row_to_dict(row) for row in rows]
    except Exception as e:
        console.print(f"[bold red]Workflow fetch failed:[/bold red] {e}")
        return []


def toggle_workflow(workflow_id):
    """Toggle workflow active flag and return the new active state."""
    try:
        workflow_id_int = int(workflow_id)
    except Exception:
        return None

    try:
        conn = get_connection()
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE workflows
                    SET active = NOT active
                    WHERE id = %s
                    RETURNING active
                    """,
                    (workflow_id_int,),
                )
                row = cur.fetchone()
                return bool(row[0]) if row else None
    except Exception as e:
        console.print(f"[bold red]Workflow toggle failed:[/bold red] {e}")
        return None


def delete_workflow(workflow_id) -> bool:
    """Hard delete workflow and associated workflow_logs rows."""
    try:
        workflow_id_int = int(workflow_id)
    except Exception:
        return False

    try:
        conn = get_connection()
        with conn:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM workflow_logs WHERE workflow_id = %s", (workflow_id_int,))
                cur.execute("DELETE FROM workflows WHERE id = %s", (workflow_id_int,))
                return cur.rowcount > 0
    except Exception as e:
        console.print(f"[bold red]Workflow delete failed:[/bold red] {e}")
        return False


def _action_send_slack(action_config: dict, context: dict) -> tuple:
    channel = str(action_config.get("channel") or "").strip()
    message_template = action_config.get("message") or context.get("message") or "Workflow triggered"
    message = _safe_format(message_template, context)

    if channel:
        ts = slack_integration.send_message(channel, message)
    else:
        ts = slack_integration.send_notification(message)

    if not ts:
        return False, "Slack notification failed"

    return True, "Slack notification sent"


def _action_create_task(action_config: dict, context: dict) -> tuple:
    title = _safe_format(action_config.get("title") or "Workflow task", context).strip()
    if not title:
        return False, "Task title missing"

    due_date = action_config.get("due_date")
    due_dt = _coerce_datetime(_safe_format(due_date, context)) if due_date else None

    task = task_manager.add_task(
        title=title,
        project=action_config.get("project"),
        due_date=due_dt,
        priority=action_config.get("priority") or "medium",
        tags=action_config.get("tags") if isinstance(action_config.get("tags"), list) else None,
        notes=_safe_format(action_config.get("notes") or "", context) or None,
    )

    if not task:
        return False, "Task creation failed"

    return True, f"Task created: {title}"


def _action_send_email(action_config: dict, context: dict) -> tuple:
    cfg = action_config if isinstance(action_config, dict) else {}
    to_addr = str(cfg.get("to") or "").strip()
    if not to_addr:
        return False, "Email recipient missing (action_config.to)"

    subject = _safe_format(cfg.get("subject") or "Workflow Notification", context)
    body = _safe_format(cfg.get("body") or "Workflow triggered.", context)

    if not (msg_id := email_integration.send_email(to=to_addr, subject=subject, body=body)):
        return False, "Email send failed"

    return True, f"Email sent ({msg_id})"


def _action_log_to_journal(action_config: dict, context: dict) -> tuple:
    text_template = action_config.get("text") or "Workflow event: {event}"
    text = _safe_format(text_template, context)
    tags = action_config.get("tags") if isinstance(action_config.get("tags"), list) else ["workflow"]

    if not (entry := journal.create_entry(text, tags=tags)):
        return False, "Journal logging failed"

    return True, "Journal updated"


def _action_run_command(action_config: dict, context: dict) -> tuple:
    command = str(action_config.get("command") or "").strip()
    if not command:
        return False, "Command missing"

    runner = context.get("run_command") or context.get("command_runner")
    if not callable(runner):
        return False, "No command runner in context"

    try:
        runner(command)
        return True, f"Command executed: {command}"
    except Exception as e:
        return False, f"Command failed: {e}"


def _evaluate_trigger(workflow: dict, context: dict) -> bool:
    trigger_type = str(workflow.get("trigger_type") or "")
    cfg = workflow.get("trigger_config") or {}

    if trigger_type == "new_urgent_email":
        score = int(context.get("urgency_score") or context.get("score") or 0)
        threshold = int(cfg.get("threshold") or 4)
        return score >= threshold

    if trigger_type == "task_overdue":
        if context.get("overdue") is True:
            return True

        due_date = _coerce_datetime(context.get("due_date"))
        if due_date is None:
            return False
        now = _coerce_datetime(context.get("now")) or datetime.now()
        return due_date < now and context.get("status") != "done"

    if trigger_type == "habit_streak_broken":
        if context.get("streak_broken") is True:
            return True

        current_streak = int(context.get("current_streak") or -1)
        previous_streak = int(context.get("previous_streak") or -1)
        return previous_streak > 0 and current_streak == 0

    if trigger_type == "daily_time":
        target = str(cfg.get("time") or "").strip()
        if not target:
            return False

        now_value = _coerce_datetime(context.get("current_time")) or datetime.now()
        now_hhmm = now_value.strftime("%H:%M")
        return now_hhmm == target

    if trigger_type == "keyword_in_message":
        keyword = str(cfg.get("keyword") or "").strip().lower()
        message = str(context.get("message") or "").lower()
        return keyword in message if keyword else False

    return False


def execute_workflow(workflow: dict, context: dict) -> bool:
    """Execute action for workflow, log result, update run_count and last_run."""
    if not workflow:
        return False

    workflow_id = workflow.get("id")
    action_type = str(workflow.get("action_type") or "")
    action_config = workflow.get("action_config") or {}
    context = context if isinstance(context, dict) else {}

    success = False
    result = "Unknown action"

    try:
        if action_type == "send_slack":
            success, result = _action_send_slack(action_config, context)
        elif action_type == "create_task":
            success, result = _action_create_task(action_config, context)
        elif action_type == "send_email":
            success, result = _action_send_email(action_config, context)
        elif action_type == "log_to_journal":
            success, result = _action_log_to_journal(action_config, context)
        elif action_type == "run_command":
            success, result = _action_run_command(action_config, context)
        else:
            success = False
            result = f"Unsupported action type: {action_type}"
    except Exception as e:
        success = False
        result = f"Execution error: {e}"

    try:
        conn = get_connection()
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO workflow_logs (workflow_id, success, result)
                    VALUES (%s, %s, %s)
                    """,
                    (workflow_id, success, str(result)),
                )
                cur.execute(
                    """
                    UPDATE workflows
                    SET run_count = run_count + 1,
                        last_run = NOW()
                    WHERE id = %s
                    """,
                    (workflow_id,),
                )
    except Exception as e:
        console.print(f"[bold red]Workflow logging failed:[/bold red] {e}")

    return success


def check_triggers(trigger_type: str, context: dict) -> list:
    """Evaluate active workflows by trigger type and execute those that match."""
    trig = str(trigger_type or "").strip().lower()
    if trig not in SUPPORTED_TRIGGERS:
        return []

    fired = []

    try:
        conn = get_connection()
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT id, name, trigger_type, trigger_config, action_type, action_config, active, run_count, last_run
                    FROM workflows
                    WHERE active = TRUE AND trigger_type = %s
                    ORDER BY created_at ASC
                    """,
                    (trig,),
                )
                rows = cur.fetchall()

        workflows = [_workflow_row_to_dict(row) for row in rows]
        for workflow in workflows:
            ctx = context or {}
            if _evaluate_trigger(workflow, ctx) and execute_workflow(workflow, ctx):
                fired.append(workflow)

        return fired
    except Exception as e:
        console.print(f"[bold red]Workflow trigger check failed:[/bold red] {e}")
        return []


def get_workflow_logs(workflow_id, limit=10) -> list:
    """Return recent workflow execution logs for a workflow."""
    try:
        workflow_id_int = int(workflow_id)
        limit = max(1, int(limit or 10))
    except Exception:
        return []

    try:
        conn = get_connection()
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT id, workflow_id, triggered_at, success, result
                    FROM workflow_logs
                    WHERE workflow_id = %s
                    ORDER BY triggered_at DESC
                    LIMIT %s
                    """,
                    (workflow_id_int, limit),
                )
                rows = cur.fetchall()

        return [
            {
                "id": int(row[0]),
                "workflow_id": int(row[1]),
                "triggered_at": row[2],
                "success": bool(row[3]) if row[3] is not None else None,
                "result": row[4],
            }
            for row in rows
        ]
    except Exception as e:
        console.print(f"[bold red]Workflow logs fetch failed:[/bold red] {e}")
        return []
