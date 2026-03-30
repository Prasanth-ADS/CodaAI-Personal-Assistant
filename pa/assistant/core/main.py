"""Main entry point for the assistant."""

import os
import sys
import datetime
from pathlib import Path

# Add the project root (pa directory) to sys.path so 'assistant' package can be found
project_root = str(Path(__file__).resolve().parent.parent.parent)
if project_root not in sys.path:
    sys.path.insert(0, project_root)
from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from prompt_toolkit import PromptSession
from prompt_toolkit.styles import Style

from assistant.utils.display import (
    get_config, console, print_info, print_success, 
    print_error, print_db_status, print_command_list, 
    print_assistant, print_user
)
import assistant.core.commands as commands
import assistant.core.memory as memory
import assistant.core.orchestrator as orchestrator
import assistant.features.scheduler as scheduler
from assistant.integrations.email import check_gmail_connection
from assistant.features.knowledge import init_knowledge_base, get_kb_stats
from assistant.core.handlers.email import (
    handle_email,
    handle_reply,
    handle_followups,
    handle_unsubscribe,
    handle_send,
    handle_vip,
)
from assistant.core.handlers.knowledge import (
    handle_save,
    handle_ask,
    handle_search,
    handle_notes,
    handle_research,
    handle_clip,
    handle_export_kb,
)

def process_input(input_str: str, history: list):
    """Process a single line of input, handling macros, commands, and messages."""
    parsed = commands.parse(input_str)
    ptype = parsed.get("type")
    
    if ptype == "macro":
        for step in parsed.get("args", []):
            process_input(step, history)
            
    elif ptype == "command":
        cmd = parsed.get("name")
        args = parsed.get("args", [])
        
        if cmd == "/help":
            print_command_list(commands.get_all_commands())
            
        elif cmd == "/clear":
            memory.clear_history()
            history.clear()
            print_success("History cleared.")
            
        elif cmd == "/history":
            hist = memory.get_history(20)
            table = Table(title="Conversation History")
            table.add_column("Role", style="cyan")
            table.add_column("Content")
            table.add_column("Timestamp", style="dim text")
            for msg in hist:
                ts = msg.get("timestamp", "")
                if hasattr(ts, 'strftime'):
                    ts = ts.strftime("%Y-%m-%d %H:%M:%S")
                table.add_row(str(msg.get("role")), str(msg.get("content")), str(ts))
            console.print(table)
            
        elif cmd == "/memory":
            prefs = memory.get_all_preferences()
            table = Table(title="System Memory / Preferences")
            table.add_column("Key", style="cyan")
            table.add_column("Value")
            for k, v in prefs.items():
                table.add_row(str(k), str(v))
            console.print(table)
            
        elif cmd == "/export":
            # Write session to data/exports/<YYYYMMDD_HHMMSS>.md with all messages formatted as Markdown
            export_dir = Path("data/exports")
            export_dir.mkdir(parents=True, exist_ok=True)
            timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
            export_path = export_dir / f"{timestamp}.md"
            hist = memory.get_history(100000)
            with open(export_path, "w", encoding="utf-8") as f:
                f.write(f"# Chat Export - {timestamp}\n\n")
                for msg in hist:
                    role = msg.get("role", "unknown").capitalize()
                    content = msg.get("content", "")
                    ts = msg.get("timestamp", "")
                    if hasattr(ts, 'strftime'):
                        ts = ts.strftime("%Y-%m-%d %H:%M:%S")
                    f.write(f"**{role}** ({ts}):\n{content}\n\n")
            print_success(f"Session exported to {export_path}")
            
        elif cmd == "/alias":
            # Handle /alias /x = /brief, preserving quotes
            payload = input_str.split(" ", 1)
            if len(payload) > 1 and '=' in payload[1]:
                parts = payload[1].split('=', 1)
                alias = parts[0].strip()
                target = parts[1].strip()
                commands.save_alias(alias, target)
                print_success(f"Alias '{alias}' saved -> '{target}'")
            else:
                print_error("Invalid alias format. Use: /alias /x = /brief")

        elif cmd == "/calendar":
            commands.handle_calendar(args)

        elif cmd == "/remind":
            commands.handle_remind(args)

        elif cmd == "/reminders":
            commands.handle_reminders(args)

        elif cmd == "/schedule":
            commands.handle_schedule(args)

        elif cmd == "/freeslots":
            commands.handle_freeslots(args)

        elif cmd == "/conflicts":
            commands.handle_conflicts(args)

        elif cmd == "/tasks":
            commands.handle_tasks(args)

        elif cmd == "/task":
            if args and args[0].lower() == "add":
                commands.handle_add_task(args)
            elif args and args[0].lower() == "done":
                commands.handle_complete_task(args)
            elif args and args[0].lower() == "find":
                commands.handle_task_search(args)
            else:
                print_error("Usage: /task add <title> | /task done <id> | /task find <query>")

        elif cmd == "/projects":
            commands.handle_projects(args)

        elif cmd == "/overdue":
            commands.handle_overdue(args)

        elif cmd == "/meeting":
            commands.handle_meeting(args)

        elif cmd == "/brief":
            commands.handle_brief(args)

        elif cmd == "/eod":
            commands.handle_eod(args)

        elif cmd == "/email":
            handle_email(args)

        elif cmd == "/reply":
            handle_reply(args)

        elif cmd == "/followups":
            handle_followups(args)

        elif cmd == "/unsubscribe":
            handle_unsubscribe(args)

        elif cmd == "/send":
            handle_send(args)

        elif cmd == "/vip":
            handle_vip(args)

        elif cmd == "/save":
            handle_save(args)

        elif cmd == "/ask":
            handle_ask(args)

        elif cmd == "/search":
            handle_search(args)

        elif cmd == "/notes":
            handle_notes(args)

        elif cmd == "/research":
            handle_research(args)

        elif cmd == "/clip":
            handle_clip(args)

        elif cmd == "/kb":
            handle_export_kb(args)
                
        else:
            print_info("Coming in a future phase")
            
    elif ptype == "message":
        # Save user message text to DB string
        memory.save_message("user", input_str)
        
        # Call orchestrator
        response = orchestrator.chat(input_str, history)
        
        # Save assistant message to DB
        memory.save_message("assistant", response)
        
        # Print
        print_assistant(response)
        
        # Update run-time history array with {"role": r, "content": c} (no timestamp required here)
        history.append({"role": "user", "content": input_str})
        history.append({"role": "assistant", "content": response})

def main():
    # 1. Load config
    config = get_config()
    user_name = config.get("user_name", "User")
    
    # Validate groq_api_key
    groq_key = config.get("groq_api_key", "")
    if not groq_key:
        print_error("Set GROQ_API_KEY in your environment or .env file")
        sys.exit(1)
    
    # 2. Call init_db()
    db_connected = False
    try:
        memory.init_db()
        db_connected = True
    except Exception:
        pass
        
    if not db_connected:
        print_info("\nPlease ensure PostgreSQL is installed and the 'pa_assistant' database exists.")
        print_info("Run: CREATE USER pa_user WITH PASSWORD 'yourpassword';")
        print_info("Run: GRANT ALL PRIVILEGES ON DATABASE pa_assistant TO pa_user;")
        print_info("Update config.yaml with your database credentials.")
        sys.exit(1)
        
    # 3. Print DB connection status
    print_db_status(db_connected)

    # Start reminder scheduler in background; failures are non-fatal.
    scheduler.init_scheduler()
    
    # 3.5 Check Calendar Connection
    import assistant.integrations.calendar as cal_integration
    cal_connected = cal_integration.check_calendar_connection()
    if cal_connected:
        console.print("[bold green]Google Calendar connected[/bold green]")
    else:
        console.print("[bold yellow]Google Calendar not connected (requires /calendar or setup)[/bold yellow]")
    
    # 3.6 Check Task Backend Status
    from assistant.features import task_manager
    backend_status = task_manager.get_backend_status()
    console.print(f"[bold cyan]Tasks: {backend_status}[/bold cyan]")
    
    # 3.7 Check Gmail Connection (non-fatal)
    try:
        gmail_connected = check_gmail_connection()
        if gmail_connected:
            console.print("[bold green]Gmail connected[/bold green]")
        else:
            console.print("[bold yellow]Gmail not connected[/bold yellow]")
    except Exception:
        console.print("[bold yellow]Gmail not connected[/bold yellow]")

    # 3.8 Initialize local knowledge base (non-fatal)
    try:
        kb_ready = init_knowledge_base()
        if kb_ready:
            kb_stats = get_kb_stats() or {}
            notes_count = int(kb_stats.get("notes_count") or 0)
            research_count = int(kb_stats.get("research_count") or 0)
            console.print(
                f"[bold green]Knowledge base: {notes_count} notes, {research_count} research entries[/bold green]"
            )
        else:
            console.print("[bold yellow]Knowledge base: unavailable (install sentence-transformers)[/bold yellow]")
    except Exception:
        console.print("[bold yellow]Knowledge base: unavailable (install sentence-transformers)[/bold yellow]")
        
    # Recreate commands.yaml if missing
    if not commands.COMMANDS_FILE.exists():
        with open(commands.COMMANDS_FILE, 'w', encoding='utf-8') as f:
            f.write("aliases: {}\nmacros: {}\n")
        # Ensure it is reloaded just in case
        commands.load_commands()

    
    # 4. Print welcome banner
    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    banner_text = (
        f"PA — Personal Assistant\n"
        f"Date/Time: {now}\n"
        f"User: {user_name}\n\n"
        f"[italic dim]Tip: Type /help to see all commands[/italic dim]"
    )
    console.print(Panel(banner_text, expand=False, title="Welcome", border_style="cyan"))
    
    # 5. Load last 20 messages
    history = memory.get_history(20)
    
    # Main input loop
    style = Style.from_dict({
        'prompt': 'ansicyan bold',
    })
    session = PromptSession(style=style)
    
    while True:
        try:
            # We add a trailing space per requirements: "[user_name] > "
            user_input = session.prompt([('class:prompt', f"[{user_name}] > ")])
            if not user_input.strip():
                continue
                
            process_input(user_input, history)
            
        except KeyboardInterrupt:
            console.print("\n[bold yellow]Goodbye![/bold yellow]")
            break
        except EOFError:
            console.print("\n[bold yellow]Goodbye![/bold yellow]")
            break

if __name__ == "__main__":
    main()
