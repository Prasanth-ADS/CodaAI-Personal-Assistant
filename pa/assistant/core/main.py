"""Main entry point for the assistant."""

import os
import sys
import datetime
import threading
import yaml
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
import assistant.utils.display as display_module
from assistant.utils import voice
import assistant.core.commands as commands
import assistant.core.memory as memory
import assistant.core.orchestrator as orchestrator
import assistant.core.plugin_system as plugin_system
import assistant.features.scheduler as scheduler
from assistant.integrations.email import check_gmail_connection
from assistant.integrations.slack import check_slack_connection
from assistant.integrations.telegram import check_telegram_connection, send_notification as send_telegram_notification
from assistant.features.knowledge import init_knowledge_base, get_kb_stats
from assistant.features.habits import get_habit_stats, get_today_habits
from assistant.features.journal import get_mood_today
from assistant.features.briefing import run_weekly_review
from assistant.features import task_store
from assistant.core.handlers.email import (
    handle_email,
    handle_reply,
    handle_followups,
    handle_unsubscribe,
    handle_send,
    handle_vip,
)
from assistant.core.handlers.tracking import (
    handle_journal,
    handle_habit,
    handle_mood,
    handle_goal,
)
from assistant.core.handlers.slack import handle_slack
from assistant.core.handlers.telegram_handler import handle_telegram, handle_notify as handle_telegram_notify
from assistant.core.handlers.workflows import handle_workflow
from assistant.core.handlers.tasks import (
    handle_tasks,
    handle_task,
    handle_timer,
    handle_projects,
    handle_kanban,
    handle_meeting,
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

def _set_voice_enabled(enabled: bool) -> bool:
    """Persist voice.enabled in config.yaml and refresh in-memory config cache."""
    config_path = Path(project_root) / "config.yaml"
    try:
        with open(config_path, "r", encoding="utf-8") as f:
            cfg = yaml.safe_load(f) or {}

        voice_cfg = cfg.get("voice") or {}
        voice_cfg["enabled"] = enabled
        cfg["voice"] = voice_cfg

        with open(config_path, "w", encoding="utf-8") as f:
            yaml.safe_dump(cfg, f, sort_keys=False)

        display_module._config = None
        return True
    except Exception:
        return False


def handle_voice(args: list, runtime_state: dict | None = None):
    """Handle /voice command for toggle and test operations."""
    cmd_args = args or []
    if cmd_args and str(cmd_args[0]).strip().lower() == "test":
        if not voice.VOICE_AVAILABLE and not voice.init_voice():
            print_error("Voice input is unavailable")
            return

        audio = voice.record_audio(seconds=5)
        if text := voice.transcribe(audio):
            print_info(f"Voice test result: {text}")
        else:
            print_error("No transcription captured")
        return

    current_enabled = bool((runtime_state or {}).get("voice_enabled", False))
    new_enabled = not current_enabled

    if new_enabled and not voice.VOICE_AVAILABLE and not voice.init_voice():
        print_error("Voice input could not be enabled")
        return

    if not _set_voice_enabled(new_enabled):
        print_error("Could not update config.yaml")
        return

    if runtime_state is not None:
        runtime_state["voice_enabled"] = new_enabled
        if new_enabled and runtime_state.get("voice_listener") is None:
            runtime_state["voice_listener"] = voice.listen_for_trigger(runtime_state.get("voice_callback"))
        elif not new_enabled:
            voice.stop_trigger_listener()
            runtime_state["voice_listener"] = None

    print_success(f"Voice input {'enabled' if new_enabled else 'disabled'}")


def process_input(input_str: str, history: list, runtime_state: dict | None = None):
    """Process a single line of input, handling macros, commands, and messages."""
    parsed = commands.parse(input_str)
    ptype = parsed.get("type")
    
    if ptype == "macro":
        for step in parsed.get("args", []):
            process_input(step, history, runtime_state)
            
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
            handle_tasks(args)

        elif cmd == "/task":
            handle_task(args)

        elif cmd == "/timer":
            handle_timer(args)

        elif cmd == "/projects":
            handle_projects(args)

        elif cmd == "/kanban":
            handle_kanban(args)

        elif cmd == "/overdue":
            commands.handle_overdue(args)

        elif cmd == "/meeting":
            if args and str(args[0]).strip().lower() == "history":
                handle_meeting(["history"])
            else:
                handle_meeting(args)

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

        elif cmd == "/journal":
            handle_journal(args)

        elif cmd == "/habit":
            handle_habit(args)

        elif cmd == "/mood":
            handle_mood(args)

        elif cmd == "/goal":
            handle_goal(args)

        elif cmd == "/slack":
            handle_slack(args)

        elif cmd == "/telegram":
            handle_telegram(args)

        elif cmd == "/notify":
            handle_telegram_notify(args)

        elif cmd == "/workflow":
            handle_workflow(args)

        elif cmd == "/weekly":
            run_weekly_review()

        elif cmd == "/voice":
            handle_voice(args, runtime_state)
            return
                
        else:
            if not plugin_system.dispatch_to_plugin(cmd, args):
                print_info("Coming in a future phase")
            
    elif ptype == "message":
        plugin_system.broadcast_message(input_str)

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
    voice_cfg = config.get("voice", {}) or {}
    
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

    # 4. Check Calendar Connection
    import assistant.integrations.calendar as cal_integration
    cal_connected = cal_integration.check_calendar_connection()
    if cal_connected:
        console.print("[bold green]Google Calendar connected[/bold green]")
    else:
        console.print("[bold yellow]Google Calendar not connected (requires /calendar or setup)[/bold yellow]")

    # 5. Start reminder scheduler in background; failures are non-fatal.
    scheduler.init_scheduler()
    
    # 6. Initialize markdown task store and show backend status.
    task_store.init_task_store()
    console.print("[bold cyan]Tasks: Markdown (data/tasks/tasks.md)[/bold cyan]")

    active_timer = task_store.get_active_timer()
    if isinstance(active_timer, dict):
        timer_title = str(active_timer.get("task_title") or "Untitled Task")
        console.print(
            f"[bold yellow]Timer still running from last session: {timer_title} - type /timer stop[/bold yellow]"
        )
    
    # 7. Check Gmail Connection (non-fatal)
    try:
        gmail_connected = check_gmail_connection()
        if gmail_connected:
            console.print("[bold green]Gmail connected[/bold green]")
        else:
            console.print("[bold yellow]Gmail not connected[/bold yellow]")
    except Exception:
        console.print("[bold yellow]Gmail not connected[/bold yellow]")

    # 8. Initialize local knowledge base (non-fatal)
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

    # 9. Check Slack connection (non-fatal)
    try:
        slack_connected = check_slack_connection()
        if slack_connected:
            console.print("[bold green]Slack connected[/bold green]")
        else:
            console.print("[bold yellow]Slack not connected[/bold yellow]")
    except Exception:
        console.print("[bold yellow]Slack not connected[/bold yellow]")

    telegram_cfg = config.get("telegram", {}) or {}
    telegram_enabled = bool(telegram_cfg.get("enabled", False))
    telegram_notify_on_startup = bool(telegram_cfg.get("notify_on_startup", False))
    telegram_connected = False
    if telegram_enabled:
        try:
            telegram_connected = check_telegram_connection()
            if telegram_connected:
                console.print("[bold green]Telegram connected[/bold green]")
                if telegram_notify_on_startup:
                    send_telegram_notification(
                        "Personal Assistant started",
                        f"User: {user_name}\nTime: {datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
                        urgency="success",
                    )
            else:
                console.print("[bold yellow]Telegram not connected[/bold yellow]")
        except Exception:
            console.print("[bold yellow]Telegram not connected[/bold yellow]")
    else:
        console.print("[bold cyan]Telegram disabled[/bold cyan]")

    startup_voice_enabled = bool(voice_cfg.get("enabled", False))
    voice_ready = False

    # 10. Initialize voice if enabled (non-fatal)
    if startup_voice_enabled:
        if voice.init_voice() and voice.VOICE_AVAILABLE:
            voice_ready = True
            console.print("[bold green]Voice connected[/bold green]")
        else:
            console.print("[bold yellow]Voice unavailable[/bold yellow]")
    else:
        console.print("[bold cyan]Voice disabled[/bold cyan]")

    # 11. Load plugins from assistant/plugins at startup.
    loaded_plugins = plugin_system.load_all_plugins()
    if loaded_plugins:
        names = ", ".join(sorted(loaded_plugins.keys()))
        console.print(f"[bold green]Plugins loaded ({len(loaded_plugins)}):[/bold green] {names}")
    else:
        console.print("[bold cyan]Plugins loaded: 0[/bold cyan]")

    # Quick tracking status (non-fatal and silent on failures)
    try:
        done_today = 0
        total_habits = 0
        mood_label = "not logged"

        try:
            today_habits = get_today_habits() or []
            total_habits = len(today_habits)
            done_today = len([h for h in today_habits if h.get("logged_today")])

            if total_habits == 0:
                stats = get_habit_stats() or {}
                done_today = int(stats.get("completed_today") or 0)
                pending = int(stats.get("pending_today") or 0)
                total_habits = done_today + pending
        except Exception:
            pass

        try:
            mood = get_mood_today()
            if mood and mood.get("mood"):
                mood_label = str(mood.get("mood"))
        except Exception:
            pass

        console.print(f"[bold cyan]Habits: {done_today}/{total_habits} done today  |  Mood: {mood_label}[/bold cyan]")
    except Exception:
        pass
        
    # Recreate commands.yaml if missing
    if not commands.COMMANDS_FILE.exists():
        with open(commands.COMMANDS_FILE, 'w', encoding='utf-8') as f:
            f.write("aliases: {}\nmacros: {}\n")
        # Ensure it is reloaded just in case
        commands.load_commands()

    
    # 12. Print welcome banner
    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    banner_text = (
        f"PA — Personal Assistant\n"
        f"Date/Time: {now}\n"
        f"User: {user_name}\n\n"
        f"[italic dim]Tip: Type /help to see all commands[/italic dim]"
    )
    console.print(Panel(banner_text, expand=False, title="Welcome", border_style="cyan"))
    
    # 13. Load last 20 messages
    history = memory.get_history(20)
    history_lock = threading.Lock()

    runtime_state = {
        "voice_enabled": startup_voice_enabled and voice_ready,
        "voice_listener": None,
        "voice_callback": None,
    }

    def _voice_callback(transcribed_text: str):
        if not transcribed_text or not runtime_state.get("voice_enabled"):
            return

        with history_lock:
            console.print(f"[bold cyan]Voice:[/bold cyan] {transcribed_text}")
            process_input(transcribed_text, history, runtime_state)

    runtime_state["voice_callback"] = _voice_callback

    if runtime_state["voice_enabled"]:
        runtime_state["voice_listener"] = voice.listen_for_trigger(_voice_callback)
    
    # 14. Main input loop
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
                
            with history_lock:
                process_input(user_input, history, runtime_state)
            
        except KeyboardInterrupt:
            console.print("\n[bold yellow]Goodbye![/bold yellow]")
            break
        except EOFError:
            console.print("\n[bold yellow]Goodbye![/bold yellow]")
            break

if __name__ == "__main__":
    main()
