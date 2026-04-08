"""Slack command handlers and notification helpers."""

from datetime import datetime

from rich.panel import Panel
from rich.table import Table

from assistant.integrations import slack
from assistant.features import notifications
from assistant.utils.display import console, get_config, print_error, print_info, print_success


def _format_slack_time(value) -> str:
    text = str(value or "").strip()
    if not text:
        return "-"

    try:
        ts = float(text)
        return datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M")
    except Exception:
        return text


def _preview_message(text: str, max_len: int = 100) -> str:
    body = str(text or "").replace("\n", " ").strip()
    return body if len(body) <= max_len else f"{body[: max_len - 3]}..."


def _print_setup_guide():
    console.print("[bold yellow]Slack is not connected. Setup guide:[/bold yellow]")
    console.print("1. Go to api.slack.com/apps")
    console.print("2. Create new app -> From scratch")
    console.print("3. Add Bot Token Scopes: channels:read, chat:write, search:read, channels:history")
    console.print("4. Install to workspace, copy Bot User OAuth Token")
    console.print("5. Add token to config.yaml under slack.bot_token")
    console.print("6. Invite bot to channels: /invite @your-bot-name")


def handle_slack(args: list):
    """Handle /slack command family."""
    if not args:
        if not slack.SLACK_AVAILABLE:
            # Trigger integration hint and print setup steps.
            slack.get_slack_client()
            _print_setup_guide()
            return

        cfg = (get_config() or {}).get("slack", {}) or {}
        workspace_name = str(cfg.get("workspace_name") or "Slack Workspace")
        mentions = slack.get_unread_mentions() or []

        rows = [
            f"[bold]Workspace:[/bold] {workspace_name}",
            f"[bold]Unread mentions:[/bold] {len(mentions)}",
        ]
        console.print(Panel("\n".join(rows), title="Slack Status", border_style="cyan"))
        return

    sub = str(args[0]).strip().lower()

    if sub == "send":
        if len(args) < 3:
            print_error("Usage: /slack send <channel> <message>")
            return

        channel = str(args[1]).strip()
        message = " ".join(args[2:]).strip()
        if not message:
            print_error("Usage: /slack send <channel> <message>")
            return

        if ts := slack.send_message(channel, message):
            print_success(f"Sent to #{channel} at {ts}")
        else:
            print_error("Failed to send Slack message")
        return

    if sub == "read":
        if len(args) < 2:
            print_error("Usage: /slack read <channel> [limit]")
            return

        channel = str(args[1]).strip()
        limit = 10
        if len(args) > 2:
            try:
                limit = max(1, int(args[2]))
            except Exception:
                limit = 10

        messages = slack.get_channel_messages(channel, limit=limit)
        if not messages:
            print_info("No messages found or channel unavailable")
            return

        table = Table(title=f"Slack: #{channel}")
        table.add_column("User", style="cyan", width=14)
        table.add_column("Message", style="white")
        table.add_column("Time", style="dim", width=18)

        for msg in messages:
            table.add_row(
                str(msg.get("user") or "unknown"),
                _preview_message(msg.get("text"), 100),
                _format_slack_time(msg.get("timestamp")),
            )

        console.print(table)
        return

    if sub == "channels":
        channels = slack.get_channels() or []
        if not channels:
            print_info("No accessible Slack channels found")
            return

        table = Table(title="Slack Channels")
        table.add_column("Channel", style="cyan")
        table.add_column("Members", style="yellow", justify="right")
        table.add_column("Topic", style="white")

        for item in channels:
            table.add_row(
                f"#{item.get('name')}",
                str(int(item.get("member_count") or 0)),
                _preview_message(item.get("topic"), 100) or "-",
            )

        console.print(table)
        return

    if sub == "mentions":
        mentions = slack.get_unread_mentions() or []
        if not mentions:
            print_info("No unread mentions")
            return

        for item in mentions:
            channel = str(item.get("channel") or "unknown")
            user = str(item.get("user") or "unknown")
            text = _preview_message(item.get("text"), 180)
            when = _format_slack_time(item.get("timestamp"))
            body = (
                f"[bold]Channel:[/bold] #{channel}\n"
                f"[bold]User:[/bold] {user}\n"
                f"[bold]Message:[/bold] {text}\n"
                f"[bold]Time:[/bold] {when}"
            )
            console.print(Panel(body, title="Unread Mention", border_style="magenta"))
        return

    if sub == "search":
        query = " ".join(args[1:]).strip() if len(args) > 1 else ""
        if not query:
            print_error("Usage: /slack search <query>")
            return

        results = slack.search_messages(query)
        if not results:
            print_info("No matching Slack messages found")
            return

        table = Table(title=f"Slack Search: {query}")
        table.add_column("Channel", style="cyan", width=18)
        table.add_column("User", style="yellow", width=14)
        table.add_column("Message preview", style="white")
        table.add_column("Time", style="dim", width=18)

        for item in results[:100]:
            table.add_row(
                f"#{item.get('channel') or '-'}",
                str(item.get("user") or "unknown"),
                _preview_message(item.get("text"), 100),
                _format_slack_time(item.get("timestamp")),
            )

        console.print(table)
        return

    print_error("Usage: /slack | /slack send <channel> <message> | /slack read <channel> [limit] | /slack channels | /slack mentions | /slack search <query>")


def handle_notify(args: list):
    """Handle /notify command for quick self-notifications."""
    message = " ".join(args).strip() if args else ""
    if not message:
        print_error("Usage: /notify <message>")
        return

    ok = slack.send_notification(message)
    if not ok:
        print_error("Could not send Slack notification")
        return

    cfg = (get_config() or {}).get("slack", {}) or {}
    channel = str(cfg.get("notification_channel") or "notification_channel")
    print_success(f"Sent to #{channel}")


def notify_reminder_fired(reminder_message: str):
    """Notify Slack when a reminder fires; fallback to terminal print."""
    notifications.notify_reminder(str(reminder_message or '').strip())


def notify_vip_email(sender: str, subject: str):
    """Send VIP email alert to Slack notification channel."""
    notifications.notify_vip_email(sender, subject, "")


def notify_deadline_approaching(task_title: str, due_date):
    """Send deadline reminder to Slack notification channel."""
    notifications.notify_deadline(task_title, due_date, days_overdue=0)


def notify_daily_brief_ready():
    """Send daily brief availability notification to Slack."""
    notifications.notify_daily_brief_ready({})
