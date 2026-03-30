"""Email command handlers for the personal assistant CLI."""

from datetime import datetime
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from assistant.integrations.email import (
    get_unread_emails,
    get_emails,
    get_email_thread,
    mark_as_read,
    send_email,
    score_email_urgency,
    generate_reply_drafts,
    extract_followup_needed,
    get_senders_summary,
    classify_for_unsubscribe,
    add_vip_sender,
    remove_vip_sender,
    get_vip_senders,
)
from assistant.utils.timeparser import format_datetime
from assistant.utils.display import print_success, print_error, print_info, console
from assistant.features.task_manager import add_task

# Rich console for direct output
_console = Console()


def _get_urgency_style(score: int) -> tuple:
    """Return (color, label) for urgency score."""
    if score >= 4:
        return ("red", "🔴 Action Required")
    elif score == 3:
        return ("yellow", "🟡 Follow Up")
    else:
        return ("dim", "⚪ FYI / Info")


def _format_email_entry(email: dict, show_reason: bool = False) -> str:
    """Format a single email for display."""
    sender = email.get("sender", "Unknown")
    subject = email.get("subject", "(no subject)")
    snippet = email.get("snippet", "")[:100]
    reason = email.get("_urgency_reason", "")
    
    entry = f"[bold]{sender}[/bold]\n"
    entry += f"  {subject}\n"
    if snippet:
        entry += f"  [dim]{snippet}[/dim]"
    if show_reason and reason:
        entry += f"\n  [red]{reason}[/red]"
    
    return entry


def handle_email(args: list):
    """Handle /email command for email management.
    
    Subcommands:
    - /email                → Morning digest with AI urgency scoring
    - /email unread         → List unread without scoring
    - /email read <id>      → Read full email
    - /email thread <id>    → Read full thread with summary
    """
    if not args or args[0] == "":
        # /email → morning digest with urgency scoring
        _email_digest_with_scoring()
    
    elif args[0] == "unread":
        # /email unread → list without scoring
        _email_digest_no_scoring()
    
    elif args[0] == "read" and len(args) > 1:
        # /email read <id>
        email_id = args[1]
        _email_read_full(email_id)
    
    elif args[0] == "thread" and len(args) > 1:
        # /email thread <id>
        thread_id = args[1]
        _email_show_thread(thread_id)
    
    else:
        print_error("Usage: /email | /email unread | /email read <id> | /email thread <id>")


def _email_digest_with_scoring():
    """Fetch unread emails, score urgency, and display in grouped panels."""
    print_info("Fetching unread emails with AI analysis...")
    
    emails = get_unread_emails(max_results=20)
    if not emails:
        print_info("No unread emails.")
        return
    
    # Score each email
    grouped = {"action_required": [], "follow_up": [], "fyi": []}
    
    for email in emails:
        urgency = score_email_urgency(email)
        email["_urgency_score"] = urgency.get("score", 2)
        email["_urgency_reason"] = urgency.get("reason", "")
        email["_urgency_category"] = urgency.get("category", "fyi")
        
        # Group by urgency
        category = "action_required" if urgency.get("score", 2) >= 4 else (
            "follow_up" if urgency.get("score", 2) == 3 else "fyi"
        )
        grouped[category].append(email)
    
    # Display action required
    if grouped["action_required"]:
        content = "\n\n".join(
            _format_email_entry(e, show_reason=True)
            for e in grouped["action_required"]
        )
        _console.print(Panel(
            content,
            title="🔴 Action Required",
            border_style="red",
        ))
    
    # Display follow up
    if grouped["follow_up"]:
        content = "\n\n".join(
            _format_email_entry(e, show_reason=True)
            for e in grouped["follow_up"]
        )
        _console.print(Panel(
            content,
            title="🟡 Follow Up",
            border_style="yellow",
        ))
    
    # Display FYI
    if grouped["fyi"]:
        content = "\n\n".join(
            _format_email_entry(e, show_reason=True)
            for e in grouped["fyi"]
        )
        _console.print(Panel(
            content,
            title="⚪ FYI / Info",
            border_style="dim white",
        ))
    
    # Footer
    total = len(emails)
    _console.print(
        f"\n[dim]Total unread: {total} | "
        f"Type [cyan]/email read <id>[/cyan] to open an email[/dim]"
    )


def _email_digest_no_scoring():
    """Fetch unread emails without AI scoring, simple list."""
    print_info("Fetching unread emails...")
    
    emails = get_unread_emails(max_results=20)
    if not emails:
        print_info("No unread emails.")
        return
    
    table = Table(title="Unread Emails", show_header=True, header_style="bold")
    table.add_column("From", style="cyan")
    table.add_column("Subject", style="white")
    table.add_column("Snippet", style="dim")
    table.add_column("ID", style="dim")
    
    for email in emails:
        sender = email.get("sender", "Unknown")
        subject = email.get("subject", "(no subject)")
        snippet = email.get("snippet", "")[:50]
        msg_id = email.get("id", "")[:8]
        
        table.add_row(sender, subject, snippet, msg_id)
    
    _console.print(table)
    _console.print(
        f"\n[dim]Type [cyan]/email read <id>[/cyan] to open an email[/dim]"
    )


def _email_read_full(email_id: str):
    """Fetch and display full email content."""
    print_info(f"Fetching email {email_id}...")
    
    # Fetch the email - we need to get it from a list
    # Since we only have the API to fetch unread or from label, we'll search
    emails = get_emails(label="INBOX", max_results=50)
    if not emails:
        print_error("Could not fetch email.")
        return
    
    email = None
    for e in emails:
        if e.get("id", "").startswith(email_id) or e.get("id") == email_id:
            email = e
            break
    
    if not email:
        print_error(f"Email {email_id} not found.")
        return
    
    # Mark as read
    mark_as_read(email_id)
    
    # Display
    from_addr = email.get("sender_email", "unknown@example.com")
    sender_name = email.get("sender", "Unknown")
    to_addrs = ", ".join(email.get("recipients", []))
    date = email.get("date", datetime.now())
    subject = email.get("subject", "(no subject)")
    body = email.get("body", "")
    
    header = (
        f"[bold]From:[/bold] {sender_name} <{from_addr}>\n"
        f"[bold]To:[/bold] {to_addrs}\n"
        f"[bold]Date:[/bold] {format_datetime(date)}\n"
        f"[bold]Subject:[/bold] {subject}"
    )
    
    _console.print(Panel(
        header,
        title="📧 Email",
        border_style="blue",
    ))
    
    _console.print(Panel(body, border_style="dim", expand=False))
    print_success("Email marked as read")


def _email_show_thread(thread_id: str):
    """Fetch and display full email thread."""
    print_info(f"Fetching thread {thread_id}...")
    
    emails = get_email_thread(thread_id)
    if not emails:
        print_error("Thread not found or empty.")
        return
    
    # Generate summary
    from assistant.integrations.email import summarise_thread
    summary = summarise_thread(emails)
    
    # Display summary
    if summary:
        _console.print(Panel(
            f"[italic]{summary}[/italic]",
            title="📋 Thread Summary",
            border_style="cyan",
        ))
    
    # Display each message
    for idx, email in enumerate(emails, 1):
        sender = email.get("sender", "Unknown")
        date = email.get("date", datetime.now())
        body = email.get("body", "")[:500]
        
        header = f"{sender} • {format_datetime(date)}"
        _console.print(Panel(
            header,
            title=f"Message {idx}",
            border_style="dim",
        ))
        _console.print(Panel(body, border_style="dim", expand=False))


def handle_reply(args: list):
    """Handle /reply command for replying to emails.
    
    Usage: /reply <email_id>
    """
    if not args or len(args) < 1:
        print_error("Usage: /reply <email_id>")
        return
    
    email_id = args[0]
    
    # Fetch the email
    print_info(f"Fetching email {email_id}...")
    emails = get_emails(label="INBOX", max_results=50)
    
    email = None
    for e in emails:
        if e.get("id", "").startswith(email_id) or e.get("id") == email_id:
            email = e
            break
    
    if not email:
        print_error(f"Email {email_id} not found.")
        return
    
    # Generate reply drafts
    print_info("Generating reply options...")
    drafts = generate_reply_drafts(email)
    
    if not drafts:
        print_error("Could not generate reply options.")
        return
    
    # Display drafts as numbered panels
    for idx, draft in enumerate(drafts, 1):
        tone = draft.get("tone", "").capitalize()
        subject = draft.get("subject", "")
        body = draft.get("body", "")
        
        _console.print(Panel(
            f"[bold]Subject:[/bold] {subject}\n\n{body}",
            title=f"Option {idx} ({tone})",
            border_style="blue",
        ))
    
    # Prompt for choice
    choice = input("\nChoose a draft (1/2/3), edit (e), or cancel (c): ").strip().lower()
    
    if choice == "c":
        print_info("Cancelled.")
        return
    
    if choice == "e":
        # Edit mode
        draft_choice = input("Edit which draft? (1/2/3): ").strip()
        if draft_choice not in ["1", "2", "3"]:
            print_error("Invalid choice.")
            return
        
        draft_idx = int(draft_choice) - 1
        if draft_idx >= len(drafts):
            print_error("Invalid draft number.")
            return
        
        draft = drafts[draft_idx]
        subject = input(f"Subject [{draft['subject']}]: ").strip() or draft['subject']
        
        # Multi-line body input
        print_info("Enter reply body (type 'END' on a new line to finish):")
        lines = []
        while True:
            line = input()
            if line.strip().upper() == "END":
                break
            lines.append(line)
        
        body = "\n".join(lines)
        
    elif choice in ["1", "2", "3"]:
        draft_idx = int(choice) - 1
        if draft_idx >= len(drafts):
            print_error("Invalid draft number.")
            return
        
        draft = drafts[draft_idx]
        subject = draft.get("subject", "")
        body = draft.get("body", "")
    
    else:
        print_error("Invalid choice.")
        return
    
    # Confirm send
    to_email = email.get("sender_email", "unknown@example.com")
    confirm = input(f"Send to {to_email}? (y/n): ").strip().lower()
    
    if confirm != "y":
        print_info("Cancelled.")
        return
    
    # Send email
    thread_id = email.get("thread_id", "")
    msg_id = send_email(to=to_email, subject=subject, body=body, reply_to_thread_id=thread_id)
    
    if msg_id:
        print_success("Email sent!")
    else:
        print_error("Failed to send email.")


def handle_followups(args: list):
    """Handle /followups command to find emails needing follow-up.
    
    Usage: /followups
    """
    print_info("Analyzing sent emails for follow-ups needed...")
    
    # Fetch sent emails
    sent_emails = get_emails(label="SENT", max_results=50)
    if not sent_emails:
        print_info("No sent emails found.")
        return
    
    # Extract follow-ups
    followups = extract_followup_needed(sent_emails)
    
    if not followups:
        print_info("No follow-ups needed.")
        return
    
    # Display as table
    table = Table(title="Follow-ups Needed", show_header=True, header_style="bold")
    table.add_column("Subject", style="cyan")
    table.add_column("Reason", style="yellow")
    table.add_column("ID", style="dim")
    
    for followup in followups:
        subject = followup.get("subject", "")
        reason = followup.get("reason", "")
        msg_id = followup.get("id", "")[:8]
        table.add_row(subject, reason, msg_id)
    
    _console.print(table)
    
    # Prompt to create tasks
    create = input(f"\nCreate tasks for these {len(followups)} follow-ups? (y/n): ").strip().lower()
    
    if create != "y":
        print_info("Cancelled.")
        return
    
    # Create tasks
    created = 0
    for followup in followups:
        subject = followup.get("subject", "")
        reason = followup.get("reason", "")
        
        task = add_task(
            title=f"Follow up: {subject}",
            priority="high",
            notes=f"Reason: {reason}",
        )
        
        if task:
            created += 1
    
    print_success(f"Created {created} task(s).")


def handle_unsubscribe(args: list):
    """Handle /unsubscribe command to find newsletters to unsubscribe from.
    
    Usage: /unsubscribe
    """
    print_info("Analyzing email senders for newsletter/marketing emails...")
    
    # Get sender summary
    senders = get_senders_summary(max_results=50)
    if not senders:
        print_info("No senders found.")
        return
    
    # Classify for unsubscribe
    candidates = classify_for_unsubscribe(senders)
    
    if not candidates:
        print_info("No clear newsletter/marketing email candidates found.")
        return
    
    # Display as table
    table = Table(title="Newsletter / Marketing Email Candidates", show_header=True, header_style="bold")
    table.add_column("Sender", style="cyan")
    table.add_column("Email", style="white")
    table.add_column("Reason", style="yellow")
    
    for candidate in candidates:
        sender = candidate.get("sender", "Unknown")
        email_addr = candidate.get("email", "")
        reason = candidate.get("reason", "")
        table.add_row(sender, email_addr, reason)
    
    _console.print(table)
    
    # Note
    print_info(
        "[italic]These are suggestions only — each must be unsubscribed manually "
        "or via filters in Gmail[/italic]"
    )


def handle_send(args: list):
    """Handle /send command to compose and send new emails.
    
    Usage: /send <to_email> <subject>
    """
    if not args or len(args) < 2:
        print_error("Usage: /send <to_email> <subject>")
        return
    
    to_email = args[0]
    subject = " ".join(args[1:])
    
    # Get reply body
    print_info("Enter email body (type 'END' on a new line to finish):")
    lines = []
    while True:
        line = input()
        if line.strip().upper() == "END":
            break
        lines.append(line)
    
    body = "\n".join(lines)
    
    if not body.strip():
        print_error("Email body cannot be empty.")
        return
    
    # Confirm
    confirm = input(f"Send to {to_email}? (y/n): ").strip().lower()
    
    if confirm != "y":
        print_info("Cancelled.")
        return
    
    # Send
    msg_id = send_email(to=to_email, subject=subject, body=body)
    
    if msg_id:
        print_success(f"Email sent to {to_email}!")
    else:
        print_error("Failed to send email.")


def handle_vip(args: list):
    """Handle /vip command for VIP sender management.
    
    Usage:
    - /vip              → List all VIP senders
    - /vip add <email> <name>  → Add VIP sender
    - /vip remove <email>      → Remove VIP sender
    """
    if not args or args[0] == "":
        # /vip → list all VIP senders
        _vip_list_all()
    
    elif args[0] == "add" and len(args) >= 3:
        # /vip add <email> <name>
        email = args[1]
        name = " ".join(args[2:])
        _vip_add(email, name)
    
    elif args[0] == "remove" and len(args) >= 2:
        # /vip remove <email>
        email = args[1]
        _vip_remove(email)
    
    else:
        print_error("Usage: /vip | /vip add <email> <name> | /vip remove <email>")


def _vip_list_all():
    """List all VIP senders."""
    vip_senders = get_vip_senders()
    
    if not vip_senders:
        print_info("No VIP senders configured.")
        return
    
    table = Table(title="VIP Senders", show_header=True, header_style="bold")
    table.add_column("Name", style="cyan")
    table.add_column("Email", style="white")
    table.add_column("Added", style="dim")
    
    for vip in vip_senders:
        name = vip.get("name", "Unknown")
        email = vip.get("email", "")
        added_at = vip.get("added_at", "")
        
        # Format date
        if added_at:
            try:
                from datetime import datetime
                dt = datetime.fromisoformat(added_at)
                added_str = format_datetime(dt)
            except Exception:
                added_str = added_at[:10]
        else:
            added_str = "N/A"
        
        table.add_row(name, email, added_str)
    
    _console.print(table)


def _vip_add(email: str, name: str):
    """Add a VIP sender."""
    confirm = input(f"Add {name} ({email}) as VIP? (y/n): ").strip().lower()
    
    if confirm != "y":
        print_info("Cancelled.")
        return
    
    result = add_vip_sender(email, name)
    if result:
        print_success(f"Added {name} to VIP senders")
    else:
        print_error("Failed to add VIP sender")


def _vip_remove(email: str):
    """Remove a VIP sender."""
    vip_senders = get_vip_senders()
    
    # Find the sender
    vip = None
    for v in vip_senders:
        if v.get("email", "").lower() == email.lower():
            vip = v
            break
    
    if not vip:
        print_error(f"{email} not found in VIP senders")
        return
    
    name = vip.get("name", email)
    confirm = input(f"Remove {name} ({email}) from VIP? (y/n): ").strip().lower()
    
    if confirm != "y":
        print_info("Cancelled.")
        return
    
    result = remove_vip_sender(email)
    if result is not None:  # Empty list is OK
        print_success(f"Removed {name} from VIP senders")
    else:
        print_error("Failed to remove VIP sender")
