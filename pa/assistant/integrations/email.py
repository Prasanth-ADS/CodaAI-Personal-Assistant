"""Gmail API integration with OAuth2 authentication."""

from pathlib import Path
import os
import pickle
import base64
import json
import email as email_module
from datetime import datetime, timedelta
from email.mime.text import MIMEText

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
import google.auth.exceptions
import googleapiclient
from googleapiclient.errors import HttpError

from rich.console import Console
from rich.panel import Panel
from rich.text import Text

console = Console()

# Determine paths relative to this file's location
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
CREDENTIALS_FILE = PROJECT_ROOT / "data" / "credentials.json"
GMAIL_TOKEN_FILE = PROJECT_ROOT / "data" / "gmail_token.json"

# Gmail API scopes
GMAIL_SCOPES = [
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.send",
    "https://www.googleapis.com/auth/gmail.modify",
]

# Module-level flag: set True only if connection succeeds
GMAIL_AVAILABLE = False


def _print_gmail_setup_guide():
    """Print rich guide for setting up Gmail API credentials."""
    guide_text = (
        "[bold cyan]Gmail Setup Required[/bold cyan]\n\n"
        "[bold]1. Go to Google Cloud Console:[/bold]\n"
        "   https://console.cloud.google.com/\n\n"
        "[bold]2. Enable Gmail API:[/bold]\n"
        "   • Select your project\n"
        "   • Search for 'Gmail API'\n"
        "   • Click 'Enable'\n\n"
        "[bold]3. Configure OAuth Consent Screen:[/bold]\n"
        "   • Go to 'APIs & Services' > 'OAuth consent screen'\n"
        "   • Add Gmail scopes:\n"
        "     - gmail.readonly\n"
        "     - gmail.send\n"
        "     - gmail.modify\n\n"
        "[bold]4. Download Credentials:[/bold]\n"
        "   • Go to 'APIs & Services' > 'Credentials'\n"
        "   • Find your OAuth 2.0 Client ID\n"
        "   • Click the download icon (bottom right)\n"
        "   • Select 'JSON'\n"
        "   • Save to: pa/data/credentials.json\n\n"
        "[bold]5. Restart the Assistant:[/bold]\n"
        "   • Next run will trigger browser authentication\n"
        "   • Token saved to: pa/data/gmail_token.json"
    )

    console.print(
        Panel(
            guide_text,
            title="Gmail API Setup",
            border_style="yellow",
        )
    )


def get_gmail_service():
    """Authenticate and return Gmail API service object.
    

    Returns:
        Resource object for Gmail API, or None if setup incomplete.

    Behavior:
        1. If gmail_token.json exists and valid: use it
        2. If token expired: refresh automatically
        3. If missing: launch browser auth via OAuth2 flow
        4. If credentials.json missing: print setup guide and return None
    """
    try:
        # Check if credentials.json exists
        if not CREDENTIALS_FILE.exists():
            _print_gmail_setup_guide()
            return None

        creds = None

        # Try to load existing gmail token
        if GMAIL_TOKEN_FILE.exists():
            with open(GMAIL_TOKEN_FILE, "rb") as f:
                creds = pickle.load(f)

        # Refresh expired token automatically
        if creds and creds.expired and creds.refresh_token:
            try:
                creds.refresh(Request())
                # Save refreshed token
                with open(GMAIL_TOKEN_FILE, "wb") as f:
                    pickle.dump(creds, f)
            except google.auth.exceptions.RefreshError:
                # Token invalid: delete and re-authenticate
                if GMAIL_TOKEN_FILE.exists():
                    GMAIL_TOKEN_FILE.unlink()
                creds = None

        # If no valid token, launch OAuth2 flow
        if not creds or not creds.valid:
            flow = InstalledAppFlow.from_client_secrets_file(
                CREDENTIALS_FILE,
                GMAIL_SCOPES,
            )
            creds = flow.run_local_server(port=0)

            # Save token for future use
            with open(GMAIL_TOKEN_FILE, "wb") as f:
                pickle.dump(creds, f)

        # Build and return Gmail service
        from googleapiclient.discovery import build

        
        service = build("gmail", "v1", credentials=creds)
        return service

    except google.auth.exceptions.RefreshError:
        # Handle refresh token expiration
        if GMAIL_TOKEN_FILE.exists():
            try:
                GMAIL_TOKEN_FILE.unlink()
            except Exception:
                pass
        console.print(
            "[bold red]Gmail token expired.[/bold red] "
            "[dim]Delete data/gmail_token.json and try again.[/dim]"
        )
        return None
    except FileNotFoundError:
        _print_gmail_setup_guide()
        return None
    except Exception as e:
        console.print(f"[bold red]Gmail authentication failed:[/bold red] {e}")
        return None


def check_gmail_connection():
    """Check if Gmail API is accessible.

    Used by main.py startup validation.

    Returns:
        True if connection successful, False otherwise.
    """
    try:
        service = get_gmail_service()
        if not service:
            return False

        # Try a lightweight API call to verify connection
        service.users().getProfile(userId="me").execute()
        return True
    except Exception as e:
        console.print(f"[bold yellow]Gmail check failed:[/bold yellow] {e}")
        return False


# Set module-level flag on import
# Only True if connection check succeeds
try:
    if check_gmail_connection():
        GMAIL_AVAILABLE = True
except Exception:
    GMAIL_AVAILABLE = False


# ============================================================================
# Core Email Operations
# ============================================================================


def _parse_email_response(message: dict) -> dict:
    """Parse Gmail API message response into standard email dict.

    Args:
        message: Gmail API message object with id, threadId, snippet, payload, etc.

    Returns:
        Email dict with standardized structure.
    """
    try:
        msg_id = message.get("id", "")
        thread_id = message.get("threadId", "")
        snippet = message.get("snippet", "")
        
        headers = message.get("payload", {}).get("headers", [])
        header_dict = {h["name"]: h["value"] for h in headers}
        
        subject = header_dict.get("Subject", "(no subject)")
        sender_full = header_dict.get("From", "Unknown <unknown@example.com>")
        date_str = header_dict.get("Date", "")
        to_str = header_dict.get("To", "")
        
        # Parse sender email from "Name <email@domain.com>" format
        sender_email = "unknown@example.com"
        sender_name = "Unknown"
        if "<" in sender_full and ">" in sender_full:
            sender_email = sender_full.split("<")[1].split(">")[0]
            sender_name = sender_full.split("<")[0].strip()
        else:
            sender_email = sender_full
            sender_name = sender_full.split("@")[0]
        
        # Parse recipients
        recipients = [r.strip() for r in to_str.split(",") if r.strip()] if to_str else []
        
        # Parse date
        try:
            from email.utils import parsedate_to_datetime
            date_obj = parsedate_to_datetime(date_str)
        except Exception:
            date_obj = datetime.now()
        
        # Extract body (plain text)
        body = ""
        payload = message.get("payload", {})
        if "parts" in payload:
            for part in payload["parts"]:
                if part.get("mimeType") == "text/plain":
                    data = part.get("body", {}).get("data", "")
                    if data:
                        body = base64.urlsafe_b64decode(data).decode("utf-8", errors="ignore")
                    break
        else:
            data = payload.get("body", {}).get("data", "")
            if data:
                body = base64.urlsafe_b64decode(data).decode("utf-8", errors="ignore")
        
        # Truncate body to 2000 chars
        if len(body) > 2000:
            body = body[:2000] + "..."
        
        # Check if read and if has attachments
        labels = message.get("labelIds", [])
        is_read = "UNREAD" not in labels
        has_attachments = any(
            part.get("filename") for part in payload.get("parts", [])
        ) if "parts" in payload else False
        
        return {
            "id": msg_id,
            "thread_id": thread_id,
            "subject": subject,
            "sender": sender_name,
            "sender_email": sender_email,
            "recipients": recipients,
            "date": date_obj,
            "body": body,
            "snippet": snippet,
            "labels": labels,
            "is_read": is_read,
            "has_attachments": has_attachments,
        }
    except Exception as e:
        console.print(f"[bold yellow]Failed to parse email:[/bold yellow] {e}")
        return {}


def get_unread_emails(max_results: int = 20) -> list:
    """Fetch unread emails from INBOX.

    Args:
        max_results: Maximum number of emails to fetch (default 20)

    Returns:
        List of email dicts sorted by date DESC, or [] if Gmail unavailable
    """
    if not GMAIL_AVAILABLE:
        return []
    
    try:
        service = get_gmail_service()
        if not service:
            return []
        
        results = service.users().messages().list(
            userId="me",
            q="is:unread in:inbox",
            maxResults=max_results,
        ).execute()
        
        messages = results.get("messages", [])
        emails = []
        
        for msg in messages:
            full_msg = service.users().messages().get(
                userId="me",
                id=msg["id"],
            ).execute()
            parsed = _parse_email_response(full_msg)
            if parsed:
                emails.append(parsed)
        
        # Sort by date descending
        emails.sort(key=lambda e: e.get("date", datetime.min), reverse=True)
        return emails
    
    except HttpError as e:
        if e.resp.status == 401:
            console.print("[bold red]Gmail auth expired.[/bold red] [dim]Deleting token, please restart.[/dim]")
            if GMAIL_TOKEN_FILE.exists():
                GMAIL_TOKEN_FILE.unlink()
        elif e.resp.status == 403:
            console.print("[bold red]Gmail permission denied.[/bold red] [dim]Check OAuth2 scopes in Google Cloud Console.[/dim]")
        elif e.resp.status == 429:
            console.print("[bold yellow]Gmail rate limit hit.[/bold yellow] [dim]Wait a moment and try again.[/dim]")
        else:
            console.print(f"[bold red]Gmail API error:[/bold red] {e}")
        return []
    except Exception as e:
        console.print(f"[bold red]Failed to fetch unread emails:[/bold red] {e}")
        return []


def get_emails(label: str = "INBOX", max_results: int = 20, unread_only: bool = False) -> list:
    """Fetch emails with optional label and read filter.

    Args:
        label: Gmail label to filter by (default "INBOX")
        max_results: Maximum number of emails to fetch (default 20)
        unread_only: If True, only fetch unread emails (default False)

    Returns:
        List of email dicts sorted by date DESC, or [] if Gmail unavailable
    """
    if not GMAIL_AVAILABLE:
        return []
    
    try:
        service = get_gmail_service()
        if not service:
            return []
        
        query = f"in:{label}"
        if unread_only:
            query += " is:unread"
        
        results = service.users().messages().list(
            userId="me",
            q=query,
            maxResults=max_results,
        ).execute()
        
        messages = results.get("messages", [])
        emails = []
        
        for msg in messages:
            full_msg = service.users().messages().get(
                userId="me",
                id=msg["id"],
            ).execute()
            parsed = _parse_email_response(full_msg)
            if parsed:
                emails.append(parsed)
        
        # Sort by date descending
        emails.sort(key=lambda e: e.get("date", datetime.min), reverse=True)
        return emails
    
    except HttpError as e:
        if e.resp.status == 401:
            console.print("[bold red]Gmail auth expired.[/bold red] [dim]Deleting token, please restart.[/dim]")
            if GMAIL_TOKEN_FILE.exists():
                GMAIL_TOKEN_FILE.unlink()
        elif e.resp.status == 403:
            console.print("[bold red]Gmail permission denied.[/bold red] [dim]Check OAuth2 scopes in Google Cloud Console.[/dim]")
        elif e.resp.status == 429:
            console.print("[bold yellow]Gmail rate limit hit.[/bold yellow] [dim]Wait a moment and try again.[/dim]")
        else:
            console.print(f"[bold red]Gmail API error:[/bold red] {e}")
        return []
    except Exception as e:
        console.print(f"[bold red]Failed to fetch emails:[/bold red] {e}")
        return []


def get_email_thread(thread_id: str) -> list:
    """Fetch all messages in a thread.

    Args:
        thread_id: Gmail thread ID

    Returns:
        List of email dicts in chronological order, or [] if Gmail unavailable
    """
    if not GMAIL_AVAILABLE:
        return []
    
    try:
        service = get_gmail_service()
        if not service:
            return []
        
        thread = service.users().threads().get(
            userId="me",
            id=thread_id,
        ).execute()
        
        emails = []
        for msg in thread.get("messages", []):
            parsed = _parse_email_response(msg)
            if parsed:
                emails.append(parsed)
        
        # Sort by date ascending (chronological)
        emails.sort(key=lambda e: e.get("date", datetime.min))
        return emails
    
    except HttpError as e:
        if e.resp.status == 401:
            console.print("[bold red]Gmail auth expired.[/bold red] [dim]Deleting token, please restart.[/dim]")
            if GMAIL_TOKEN_FILE.exists():
                GMAIL_TOKEN_FILE.unlink()
        elif e.resp.status == 403:
            console.print("[bold red]Gmail permission denied.[/bold red] [dim]Check OAuth2 scopes in Google Cloud Console.[/dim]")
        elif e.resp.status == 429:
            console.print("[bold yellow]Gmail rate limit hit.[/bold yellow] [dim]Wait a moment and try again.[/dim]")
        else:
            console.print(f"[bold red]Gmail API error:[/bold red] {e}")
        return []
    except Exception as e:
        console.print(f"[bold red]Failed to fetch thread:[/bold red] {e}")
        return []


def mark_as_read(email_id: str) -> bool:
    """Mark an email as read.

    Args:
        email_id: Gmail message ID

    Returns:
        True if successful, False otherwise
    """
    if not GMAIL_AVAILABLE:
        return False
    
    try:
        service = get_gmail_service()
        if not service:
            return False
        
        service.users().messages().modify(
            userId="me",
            id=email_id,
            body={"removeLabelIds": ["UNREAD"]},
        ).execute()
        
        return True
    
    except HttpError as e:
        if e.resp.status == 401:
            console.print("[bold red]Gmail auth expired.[/bold red] [dim]Deleting token, please restart.[/dim]")
            if GMAIL_TOKEN_FILE.exists():
                GMAIL_TOKEN_FILE.unlink()
        elif e.resp.status == 403:
            console.print("[bold red]Gmail permission denied.[/bold red] [dim]Check OAuth2 scopes in Google Cloud Console.[/dim]")
        elif e.resp.status == 429:
            console.print("[bold yellow]Gmail rate limit hit.[/bold yellow] [dim]Wait a moment and try again.[/dim]")
        else:
            console.print(f"[bold red]Gmail API error:[/bold red] {e}")
        return False
    except Exception as e:
        console.print(f"[bold red]Failed to mark email as read:[/bold red] {e}")
        return False


def send_email(to: str, subject: str, body: str, reply_to_thread_id: str = None) -> str:
    """Send an email, optionally as a reply in a thread.

    Args:
        to: Recipient email address
        subject: Email subject
        body: Email body (plain text)
        reply_to_thread_id: Optional thread ID to reply to

    Returns:
        Sent message ID on success, None on failure
    """
    if not GMAIL_AVAILABLE:
        return None
    
    try:
        service = get_gmail_service()
        if not service:
            return None
        
        # Create message
        message = MIMEText(body, "plain")
        message["to"] = to
        message["subject"] = subject
        
        # Encode and prepare for sending
        raw_message = base64.urlsafe_b64encode(message.as_bytes()).decode()
        send_body = {"raw": raw_message}
        
        # If replying to thread, add thread info
        if reply_to_thread_id:
            send_body["threadId"] = reply_to_thread_id
        
        result = service.users().messages().send(
            userId="me",
            body=send_body,
        ).execute()
        
        return result.get("id")
    
    except HttpError as e:
        if e.resp.status == 401:
            console.print("[bold red]Gmail auth expired.[/bold red] [dim]Deleting token, please restart.[/dim]")
            if GMAIL_TOKEN_FILE.exists():
                GMAIL_TOKEN_FILE.unlink()
        elif e.resp.status == 403:
            console.print("[bold red]Gmail permission denied.[/bold red] [dim]Check OAuth2 scopes in Google Cloud Console.[/dim]")
        elif e.resp.status == 429:
            console.print("[bold yellow]Gmail rate limit hit.[/bold yellow] [dim]Wait a moment and try again.[/dim]")
        else:
            console.print(f"[bold red]Gmail API error:[/bold red] {e}")
        return None
    except Exception as e:
        console.print(f"[bold red]Failed to send email:[/bold red] {e}")
        return None


def search_emails(query: str, max_results: int = 10) -> list:
    """Search emails using Gmail search syntax.

    Args:
        query: Gmail search query (e.g., "from:user@example.com subject:invoice after:2024-01-01")
        max_results: Maximum number of results (default 10)

    Returns:
        List of email dicts, or [] if Gmail unavailable
    """
    if not GMAIL_AVAILABLE:
        return []
    
    try:
        service = get_gmail_service()
        if not service:
            return []
        
        results = service.users().messages().list(
            userId="me",
            q=query,
            maxResults=max_results,
        ).execute()
        
        messages = results.get("messages", [])
        emails = []
        
        for msg in messages:
            full_msg = service.users().messages().get(
                userId="me",
                id=msg["id"],
            ).execute()
            parsed = _parse_email_response(full_msg)
            if parsed:
                emails.append(parsed)
        
        # Sort by date descending
        emails.sort(key=lambda e: e.get("date", datetime.min), reverse=True)
        return emails
    
    except HttpError as e:
        if e.resp.status == 401:
            console.print("[bold red]Gmail auth expired.[/bold red] [dim]Deleting token, please restart.[/dim]")
            if GMAIL_TOKEN_FILE.exists():
                GMAIL_TOKEN_FILE.unlink()
        elif e.resp.status == 403:
            console.print("[bold red]Gmail permission denied.[/bold red] [dim]Check OAuth2 scopes in Google Cloud Console.[/dim]")
        elif e.resp.status == 429:
            console.print("[bold yellow]Gmail rate limit hit.[/bold yellow] [dim]Wait a moment and try again.[/dim]")
        else:
            console.print(f"[bold red]Gmail API error:[/bold red] {e}")
        return []
    except Exception as e:
        console.print(f"[bold red]Failed to search emails:[/bold red] {e}")
        return []


def get_senders_summary(max_results: int = 50) -> list:
    """Fetch last N emails, group by sender with counts.

    Args:
        max_results: Maximum number of emails to analyze (default 50)

    Returns:
        List of dicts {sender, email, count, last_received} sorted by count DESC
    """
    if not GMAIL_AVAILABLE:
        return []
    
    try:
        service = get_gmail_service()
        if not service:
            return []
        
        emails = get_emails(label="INBOX", max_results=max_results)
        
        # Group by sender
        sender_info = {}
        for email in emails:
            sender = email.get("sender_email", "unknown@example.com")
            name = email.get("sender", "Unknown")
            date = email.get("date", datetime.min)
            
            if sender not in sender_info:
                sender_info[sender] = {
                    "sender": name,
                    "email": sender,
                    "count": 0,
                    "last_received": date,
                }
            
            sender_info[sender]["count"] += 1
            if date > sender_info[sender]["last_received"]:
                sender_info[sender]["last_received"] = date
        
        # Convert to list and sort by count descending
        summary = list(sender_info.values())
        summary.sort(key=lambda s: s["count"], reverse=True)
        
        return summary
    
    except Exception as e:
        console.print(f"[bold red]Failed to get senders summary:[/bold red] {e}")
        return []


# ============================================================================
# VIP Sender Management
# ============================================================================


def add_vip_sender(email_address: str, name: str) -> list:
    """Add an email address to VIP senders list.
    
    Args:
        email_address: Email address to mark as VIP
        name: Display name for VIP sender
        
    Returns:
        Updated list of VIP senders or empty list on failure
    """
    try:
        from assistant.core.memory import get_preference, save_preference
        
        # Load current VIP list
        vip_json = get_preference("vip_senders")
        vip_list = []
        
        if vip_json:
            try:
                vip_list = json.loads(vip_json)
            except json.JSONDecodeError:
                vip_list = []
        
        # Check if already exists
        for vip in vip_list:
            if vip.get("email", "").lower() == email_address.lower():
                console.print(f"[bold yellow]{email_address} already in VIP list[/bold yellow]")
                return vip_list
        
        # Add new VIP sender
        vip_list.append({
            "email": email_address,
            "name": name,
            "added_at": datetime.now().isoformat(),
        })
        
        # Save back
        save_preference("vip_senders", json.dumps(vip_list))
        console.print(f"[bold green]✓ Added {name} ({email_address}) to VIP senders[/bold green]")
        
        return vip_list
    
    except Exception as e:
        console.print(f"[bold red]Failed to add VIP sender:[/bold red] {e}")
        return []


def remove_vip_sender(email_address: str) -> list:
    """Remove an email address from VIP senders list.
    
    Args:
        email_address: Email address to remove
        
    Returns:
        Updated list of VIP senders or empty list on failure
    """
    try:
        from assistant.core.memory import get_preference, save_preference
        
        # Load current VIP list
        vip_json = get_preference("vip_senders")
        vip_list = []
        
        if vip_json:
            try:
                vip_list = json.loads(vip_json)
            except json.JSONDecodeError:
                vip_list = []
        
        # Remove sender
        original_length = len(vip_list)
        vip_list = [v for v in vip_list if v.get("email", "").lower() != email_address.lower()]
        
        if len(vip_list) == original_length:
            console.print(f"[bold yellow]{email_address} not found in VIP list[/bold yellow]")
            return vip_list
        
        # Save back
        save_preference("vip_senders", json.dumps(vip_list))
        console.print(f"[bold green]✓ Removed {email_address} from VIP senders[/bold green]")
        
        return vip_list
    
    except Exception as e:
        console.print(f"[bold red]Failed to remove VIP sender:[/bold red] {e}")
        return []


def get_vip_senders() -> list:
    """Get list of all VIP senders.
    
    Returns:
        List of {email, name, added_at} dicts
    """
    try:
        from assistant.core.memory import get_preference
        
        vip_json = get_preference("vip_senders")
        if not vip_json:
            return []
        
        vip_list = json.loads(vip_json)
        return vip_list
    
    except Exception as e:
        console.print(f"[bold yellow]Failed to load VIP senders:[/bold yellow] {e}")
        return []


def check_vip_emails(last_n_minutes: int = 30) -> list:
    """Fetch recent emails from VIP senders.
    
    Args:
        last_n_minutes: Check emails from last N minutes (default 30)
        
    Returns:
        List of email dicts from VIP senders, or [] on failure
    """
    try:
        if not GMAIL_AVAILABLE:
            return []
        
        vip_senders = get_vip_senders()
        if not vip_senders:
            return []
        
        # Build query: from any VIP sender, newer than N minutes
        vip_emails = [v.get("email", "") for v in vip_senders if v.get("email")]
        if not vip_emails:
            return []
        
        # Fetch recent emails
        service = get_gmail_service()
        if not service:
            return []
        
        # Build query for VIP emails from last N minutes
        cutoff = datetime.now() - timedelta(minutes=last_n_minutes)
        cutoff_timestamp = int(cutoff.timestamp())
        
        query_parts = [f"from:{email}" for email in vip_emails]
        query = " OR ".join(query_parts)
        query += f" newer_than:{last_n_minutes}m"
        
        results = service.users().messages().list(
            userId="me",
            q=query,
            maxResults=50,
        ).execute()
        
        messages = results.get("messages", [])
        emails = []
        
        for msg in messages:
            full_msg = service.users().messages().get(
                userId="me",
                id=msg["id"],
            ).execute()
            parsed = _parse_email_response(full_msg)
            if parsed:
                emails.append(parsed)
        
        # Sort by date descending
        emails.sort(key=lambda e: e.get("date", datetime.min), reverse=True)
        return emails
    
    except Exception as e:
        console.print(f"[bold yellow]Failed to check VIP emails:[/bold yellow] {e}")
        return []


# ============================================================================
# AI-Powered Email Analysis (Groq Integration)
# ============================================================================


def _get_groq_client():
    """Get Groq client from orchestrator (lazy import).
    
    Returns:
        Groq client object, or None if unavailable.
    """
    try:
        from assistant.core.orchestrator import client as groq_client
        return groq_client
    except Exception as e:
        console.print(f"[bold yellow]Groq client unavailable:[/bold yellow] {e}")
        return None


def score_email_urgency(email: dict) -> dict:
    """Analyze email urgency using Groq AI.
    
    Args:
        email: Email dict with subject, snippet, body
        
    Returns:
        {score: int (1-5), reason: str, category: str}
        Default on failure: {score: 2, reason: "", category: "fyi"}
    """
    try:
        client = _get_groq_client()
        if not client:
            return {"score": 2, "reason": "", "category": "fyi"}
        
        subject = email.get("subject", "")
        snippet = email.get("snippet", "")
        
        prompt = (
            f"Score this email's urgency from 1-5 where 5 is most urgent.\n"
            f"Return ONLY a JSON object: {{\"score\": int, \"reason\": str, \"category\": str}}\n"
            f"Categories: action_required, follow_up, fyi, newsletter, spam\n"
            f"No other text.\n\n"
            f"Subject: {subject}\n"
            f"Snippet: {snippet}"
        )
        
        response = client.messages.create(
            model="mixtral-8x7b-32768",
            messages=[
                {"role": "user", "content": prompt}
            ],
            temperature=0.1,
            max_tokens=200,
        )
        
        response_text = response.content[0].text.strip()
        
        # Try to extract JSON from response
        try:
            parsed = json.loads(response_text)
            
            # Validate response structure
            if not isinstance(parsed.get("score"), int) or parsed["score"] < 1 or parsed["score"] > 5:
                parsed["score"] = 2
            if not isinstance(parsed.get("reason"), str):
                parsed["reason"] = ""
            if parsed.get("category") not in ["action_required", "follow_up", "fyi", "newsletter", "spam"]:
                parsed["category"] = "fyi"
            
            return parsed
        except json.JSONDecodeError:
            # Try to extract score from text if JSON parsing fails
            for i in range(5, 0, -1):
                if str(i) in response_text:
                    return {"score": i, "reason": response_text[:100], "category": "fyi"}
            return {"score": 2, "reason": "", "category": "fyi"}
    
    except Exception as e:
        console.print(f"[bold yellow]Urgency scoring failed:[/bold yellow] {e}")
        return {"score": 2, "reason": "", "category": "fyi"}


def generate_reply_drafts(email: dict) -> list:
    """Generate 3 reply draft options using Groq AI.
    
    Args:
        email: Email dict with subject, body, sender, etc.
        
    Returns:
        List of [{tone: str, subject: str, body: str}]
        Returns empty list on failure.
    """
    try:
        client = _get_groq_client()
        if not client:
            return []
        
        subject = email.get("subject", "")
        body = email.get("body", "")[:1000]  # Limit body length
        sender = email.get("sender", "Unknown")
        
        prompt = (
            f"Generate 3 reply options for this email.\n"
            f"Return ONLY a JSON array of 3 objects: [{{\"tone\": str, \"subject\": str, \"body\": str}}]\n"
            f"Tones must be exactly: formal, friendly, brief\n"
            f"The brief reply must be under 30 words.\n"
            f"No other text, no markdown.\n\n"
            f"From: {sender}\n"
            f"Subject: {subject}\n"
            f"Body: {body}"
        )
        
        response = client.messages.create(
            model="mixtral-8x7b-32768",
            messages=[
                {"role": "user", "content": prompt}
            ],
            temperature=0.7,
            max_tokens=1000,
        )
        
        response_text = response.content[0].text.strip()
        
        # Try to extract JSON array
        try:
            parsed = json.loads(response_text)
            
            # Validate it's a list
            if not isinstance(parsed, list):
                return []
            
            # Ensure exactly 3 items with required fields
            drafts = []
            valid_tones = {"formal", "friendly", "brief"}
            
            for item in parsed[:3]:
                if isinstance(item, dict) and "tone" in item and "subject" in item and "body" in item:
                    if item["tone"] in valid_tones:
                        drafts.append({
                            "tone": item["tone"],
                            "subject": str(item["subject"])[:100],
                            "body": str(item["body"])[:500],
                        })
            
            return drafts
        
        except json.JSONDecodeError:
            return []
    
    except Exception as e:
        console.print(f"[bold yellow]Reply draft generation failed:[/bold yellow] {e}")
        return []


def summarise_thread(emails: list) -> str:
    """Summarize an email thread using Groq AI.
    
    Args:
        emails: List of email dicts in chronological order
        
    Returns:
        Summary string (2-3 sentences)
        Returns empty string on failure.
    """
    try:
        client = _get_groq_client()
        if not client or not emails:
            return ""
        
        # Build thread text
        thread_text = ""
        for email in emails[:10]:  # Limit to 10 most recent
            sender = email.get("sender", "Unknown")
            subject = email.get("subject", "")
            body = email.get("body", "")[:300]  # Limit body
            thread_text += f"\n[{sender}] {subject}\n{body}\n"
        
        prompt = (
            f"Summarise this email thread in 2-3 sentences.\n"
            f"Focus on: what was asked, what was decided, what action is needed.\n"
            f"Plain text only, no bullet points.\n\n"
            f"Thread:{thread_text}"
        )
        
        response = client.messages.create(
            model="mixtral-8x7b-32768",
            messages=[
                {"role": "user", "content": prompt}
            ],
            temperature=0.5,
            max_tokens=300,
        )
        
        summary = response.content[0].text.strip()
        return summary
    
    except Exception as e:
        console.print(f"[bold yellow]Thread summarization failed:[/bold yellow] {e}")
        return ""


def extract_followup_needed(emails: list) -> list:
    """Identify emails likely needing follow-up using Groq AI.
    
    Args:
        emails: List of email dicts sent by user
        
    Returns:
        List of [{id: str, subject: str, reason: str}]
        Returns empty list on failure.
    """
    try:
        client = _get_groq_client()
        if not client or not emails:
            return []
        
        # Build email list for analysis
        email_list = ""
        for email in emails[:15]:  # Limit to 15 most recent
            msg_id = email.get("id", "")
            subject = email.get("subject", "")
            snippet = email.get("snippet", "")[:100]
            email_list += f"\n[ID: {msg_id}] {subject}\n{snippet}"
        
        prompt = (
            f"Review these emails I sent. Identify which ones likely need a follow-up\n"
            f"because they haven't been replied to or resolved.\n"
            f"Return ONLY a JSON array: [{{\"id\": str, \"subject\": str, \"reason\": str}}]\n"
            f"Only include emails genuinely needing follow-up. Empty array if none.\n\n"
            f"Emails:{email_list}"
        )
        
        response = client.messages.create(
            model="mixtral-8x7b-32768",
            messages=[
                {"role": "user", "content": prompt}
            ],
            temperature=0.3,
            max_tokens=500,
        )
        
        response_text = response.content[0].text.strip()
        
        try:
            parsed = json.loads(response_text)
            
            if not isinstance(parsed, list):
                return []
            
            followups = []
            for item in parsed:
                if isinstance(item, dict) and "id" in item and "subject" in item and "reason" in item:
                    followups.append({
                        "id": str(item["id"])[:100],
                        "subject": str(item["subject"])[:100],
                        "reason": str(item["reason"])[:200],
                    })
            
            return followups
        
        except json.JSONDecodeError:
            return []
    
    except Exception as e:
        console.print(f"[bold yellow]Follow-up detection failed:[/bold yellow] {e}")
        return []


def classify_for_unsubscribe(emails: list) -> list:
    """Identify newsletter/marketing emails to unsubscribe from using Groq AI.
    
    Args:
        emails: Result from get_senders_summary() with sender info and counts
        
    Returns:
        List of [{sender: str, email: str, reason: str}]
        Returns empty list on failure.
    """
    try:
        client = _get_groq_client()
        if not client or not emails:
            return []
        
        # Build sender summary for analysis
        sender_list = ""
        for sender_info in emails[:20]:  # Limit to 20 most frequent
            name = sender_info.get("sender", "Unknown")
            email_addr = sender_info.get("email", "unknown@example.com")
            count = sender_info.get("count", 0)
            sender_list += f"\n{name} <{email_addr}> ({count} emails)"
        
        prompt = (
            f"Review these email senders. Identify which are likely newsletters or\n"
            f"marketing emails I probably don't read.\n"
            f"Return ONLY a JSON array: [{{\"sender\": str, \"email\": str, \"reason\": str}}]\n"
            f"Only include clear candidates. Empty array if unsure.\n\n"
            f"Senders:{sender_list}"
        )
        
        response = client.messages.create(
            model="mixtral-8x7b-32768",
            messages=[
                {"role": "user", "content": prompt}
            ],
            temperature=0.3,
            max_tokens=500,
        )
        
        response_text = response.content[0].text.strip()
        
        try:
            parsed = json.loads(response_text)
            
            if not isinstance(parsed, list):
                return []
            
            unsubscribe_list = []
            for item in parsed:
                if isinstance(item, dict) and "sender" in item and "email" in item and "reason" in item:
                    unsubscribe_list.append({
                        "sender": str(item["sender"])[:100],
                        "email": str(item["email"])[:100],
                        "reason": str(item["reason"])[:200],
                    })
            
            return unsubscribe_list
        
        except json.JSONDecodeError:
            return []
    
    except Exception as e:
        console.print(f"[bold yellow]Unsubscribe classification failed:[/bold yellow] {e}")
        return []
