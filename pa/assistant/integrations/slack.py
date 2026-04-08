"""Slack integration for notifications and channel queries."""

import importlib
from datetime import datetime

from rich.console import Console

from assistant.utils.display import get_config

console = Console()

SLACK_AVAILABLE = False

_client = None
_setup_hint_printed = False


def _slack_config() -> dict:
    config = get_config() or {}
    return config.get("slack", {}) or {}


def _print_setup_guide_once():
    global _setup_hint_printed
    if _setup_hint_printed:
        return

    _setup_hint_printed = True
    console.print("[bold yellow]Slack bot token missing. Setup guide:[/bold yellow]")
    console.print("1. Go to api.slack.com/apps")
    console.print("2. Create new app -> From scratch")
    console.print("3. Add Bot Token Scopes: channels:read, chat:write, search:read, channels:history")
    console.print("4. Install to workspace, copy Bot User OAuth Token")
    console.print("5. Add token to config.yaml under slack.bot_token")
    console.print("6. Invite bot to channels: /invite @your-bot-name")


def get_slack_client():
    """Return authenticated Slack WebClient instance, or None if unavailable."""
    global _client

    if _client is not None:
        return _client

    slack_cfg = _slack_config()
    token = str(slack_cfg.get("bot_token") or "").strip()
    if not token or token == "xoxb-your-token":
        _print_setup_guide_once()
        return None

    try:
        slack_sdk = importlib.import_module("slack_sdk")
        WebClient = getattr(slack_sdk, "WebClient")
        _client = WebClient(token=token)
        return _client
    except Exception:
        return None


def _get_ready_client():
    client = get_slack_client()
    return client if client is not None else None


def check_slack_connection() -> bool:
    """Return True when Slack auth.test succeeds; all errors are silent."""
    try:
        client = get_slack_client()
        if client is None:
            return False

        client.auth_test()
        return True
    except Exception:
        return False


def _is_channel_id(channel: str) -> bool:
    text = str(channel or "").strip()
    return text.startswith("C") or text.startswith("G")


def _resolve_channel_id(client, channel: str):
    text = str(channel or "").strip()
    if not text:
        return None

    if _is_channel_id(text):
        return text

    normalized = text.lstrip("#").lower()

    cursor = None
    while True:
        response = client.conversations_list(
            types="public_channel",
            limit=200,
            cursor=cursor,
            exclude_archived=True,
        )
        for item in response.get("channels", []) or []:
            name = str(item.get("name") or "").lower()
            if name == normalized:
                return item.get("id")

        cursor = ((response.get("response_metadata") or {}).get("next_cursor") or "").strip()
        if not cursor:
            break

    return None


def send_message(channel: str, text: str, blocks=None):
    """Send message to a channel name or channel ID, returning message timestamp."""
    try:
        if not (client := _get_ready_client()):
            return None

        channel_id = _resolve_channel_id(client, channel)
        if not channel_id:
            console.print(f"[bold yellow]Slack channel not found:[/bold yellow] {channel}")
            return None

        payload = {
            "channel": channel_id,
            "text": str(text or "").strip() or "Notification",
        }
        if blocks is not None:
            payload["blocks"] = blocks

        response = client.chat_postMessage(**payload)
        return response.get("ts")
    except Exception as e:
        msg = str(e).lower()
        if "channel_not_found" in msg:
            console.print(f"[bold yellow]Slack channel not found:[/bold yellow] {channel}")
        else:
            console.print(f"[bold yellow]Slack send failed:[/bold yellow] {e}")
        return None


def send_notification(text: str) -> bool:
    """Send a notification to configured notification channel with a simple Block Kit section."""
    try:
        channel = str(_slack_config().get("notification_channel") or "").strip()
        if not channel:
            return False

        body = str(text or "").strip()
        if not body:
            return False

        blocks = [{"type": "section", "text": {"type": "mrkdwn", "text": body}}]
        return bool(send_message(channel=channel, text=body, blocks=blocks))
    except Exception:
        return False


def get_channels() -> list:
    """List public channels the bot can access."""
    try:
        if not (client := _get_ready_client()):
            return []

        channels = []
        cursor = None

        while True:
            response = client.conversations_list(
                types="public_channel",
                limit=200,
                cursor=cursor,
                exclude_archived=True,
            )
            for item in response.get("channels", []) or []:
                topic = ((item.get("topic") or {}).get("value") or "").strip()
                channels.append(
                    {
                        "id": item.get("id"),
                        "name": item.get("name"),
                        "member_count": int(item.get("num_members") or 0),
                        "topic": topic,
                    }
                )

            cursor = ((response.get("response_metadata") or {}).get("next_cursor") or "").strip()
            if not cursor:
                break

        return channels
    except Exception:
        return []


def get_channel_messages(channel: str, limit=10) -> list:
    """Fetch last N messages from the specified channel."""
    try:
        client = get_slack_client()
        if client is None:
            return []

        channel_id = _resolve_channel_id(client, channel)
        if not channel_id:
            return []

        response = client.conversations_history(channel=channel_id, limit=max(1, int(limit or 10)))
        return [
            {
                "user": msg.get("user") or msg.get("username") or "unknown",
                "text": msg.get("text") or "",
                "timestamp": msg.get("ts"),
                "thread_ts": msg.get("thread_ts"),
            }
            for msg in response.get("messages", []) or []
        ]
    except Exception:
        return []


def search_messages(query: str, channel=None) -> list:
    """Search messages via conversations.history and client-side text filtering."""
    term = str(query or "").strip().lower()
    if not term:
        return []

    try:
        if not (client := _get_ready_client()):
            return []

        channels = []
        if channel:
            channel_id = _resolve_channel_id(client, channel)
            if channel_id:
                channels = [{"id": channel_id, "name": str(channel).lstrip("#")}]
        else:
            channels = get_channels()

        matches = []
        for ch in channels:
            channel_id = ch.get("id")
            if not channel_id:
                continue

            response = client.conversations_history(channel=channel_id, limit=200)
            for msg in response.get("messages", []) or []:
                text = str(msg.get("text") or "")
                if term in text.lower():
                    matches.append(
                        {
                            "channel": ch.get("name"),
                            "channel_id": channel_id,
                            "user": msg.get("user") or msg.get("username") or "unknown",
                            "text": text,
                            "timestamp": msg.get("ts"),
                            "thread_ts": msg.get("thread_ts"),
                        }
                    )

        matches.sort(key=lambda m: float(m.get("timestamp") or 0), reverse=True)
        return matches
    except Exception:
        return []


def get_unread_mentions() -> list:
    """Return messages that mention the bot user across accessible channels."""
    try:
        if not (client := _get_ready_client()):
            return []

        auth = client.auth_test()
        bot_user_id = auth.get("user_id")
        if not bot_user_id:
            return []

        mention_token = f"<@{bot_user_id}>"
        channels = get_channels()

        mentions = []
        for ch in channels:
            channel_id = ch.get("id")
            if not channel_id:
                continue

            response = client.conversations_history(channel=channel_id, limit=200)
            for msg in response.get("messages", []) or []:
                text = str(msg.get("text") or "")
                if mention_token in text:
                    mentions.append(
                        {
                            "channel": ch.get("name"),
                            "user": msg.get("user") or msg.get("username") or "unknown",
                            "text": text,
                            "timestamp": msg.get("ts"),
                        }
                    )

        mentions.sort(key=lambda m: float(m.get("timestamp") or 0), reverse=True)
        return mentions
    except Exception:
        return []


try:
    if check_slack_connection():
        SLACK_AVAILABLE = True
except Exception:
    SLACK_AVAILABLE = False
