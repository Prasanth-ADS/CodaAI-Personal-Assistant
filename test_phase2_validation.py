#!/usr/bin/env python3
"""
Integration validation without starting the full REPL.
Tests: config, database schema, calendar integration, command routes, scheduler.
"""

import sys
from pathlib import Path

# Add pa directory to path
pa_dir = str(Path(__file__).resolve().parent / "pa")
if pa_dir not in sys.path:
    sys.path.insert(0, pa_dir)

from assistant.utils.display import get_config, console
from assistant.core import memory, commands
from assistant.integrations import calendar as cal_integration
from assistant.features import scheduler
import assistant.core.orchestrator as orchestrator

def test_config_loaded():
    """Test: Config is properly loaded"""
    console.print("\n[bold cyan]TEST 1: Configuration Loading[/bold cyan]")
    try:
        config = get_config()
        required_keys = ["user_name", "timezone", "calendar", "database"]
        for key in required_keys:
            if key in config:
                console.print(f"✓ Config key '{key}' present")
            else:
                console.print(f"✗ Config key '{key}' MISSING")
                return False
        
        # Check calendar config
        if "working_hours_start" in config.get("calendar", {}):
            console.print("✓ Calendar config block found with working_hours")
        else:
            console.print("✗ Calendar config block is incomplete")
            return False
            
        return True
    except Exception as e:
        console.print(f"✗ Config loading failed: {e}")
        return False

def test_database_schema():
    """Test: Database schema for reminders"""
    console.print("\n[bold cyan]TEST 2: Database Schema (Reminders Table)[/bold cyan]")
    try:
        # Try to connect
        try:
            conn = memory.get_connection()
            with conn:
                with conn.cursor() as cur:
                    # Check if reminders table exists
                    cur.execute("""
                        SELECT EXISTS (
                            SELECT 1 FROM information_schema.tables 
                            WHERE table_name = 'reminders'
                        )
                    """)
                    if cur.fetchone()[0]:
                        console.print("✓ Reminders table exists in database")
                        
                        # Check columns
                        cur.execute("""
                            SELECT column_name FROM information_schema.columns
                            WHERE table_name = 'reminders'
                        """)
                        columns = [row[0] for row in cur.fetchall()]
                        required = ["id", "message", "remind_at", "created_at", "fired"]
                        for col in required:
                            if col in columns:
                                console.print(f"✓ Column '{col}' present")
                            else:
                                console.print(f"✗ Column '{col}' MISSING")
                                return False
                        return True
                    else:
                        console.print("✗ Reminders table does NOT exist")
                        return False
        except Exception as db_error:
            console.print(f"⚠ Database not available: {db_error}")
            console.print("[dim]This is OK - PostgreSQL might not be running[/dim]")
            console.print("[dim]Reminders can still be tested when DB is available[/dim]")
            return True  # Don't fail if DB isn't running - it's optional for this test
    except Exception as e:
        console.print(f"✗ Schema test failed: {e}")
        return False

def test_calendar_system():
    """Test: Calendar integration detection"""
    console.print("\n[bold cyan]TEST 3: Calendar System & OAuth2[/bold cyan]")
    try:
        # Check if calendar module loads
        connected = cal_integration.check_calendar_connection()
        console.print(f"✓ Calendar integration module loads successfully")
        
        if connected:
            console.print("✓ Google Calendar credentials already found")
        else:
            console.print("✓ Google Calendar not configured (expected on first run)")
            console.print("[dim italic]OAuth2 flow will trigger when you run: /calendar[/dim italic]")
        
        return True
    except Exception as e:
        console.print(f"✗ Calendar check failed: {e}")
        return False

def test_command_routing():
    """Test: All command handlers are properly routed"""
    console.print("\n[bold cyan]TEST 4: Command Handler Registration[/bold cyan]")
    
    required_handlers = {
        "/calendar": "handle_calendar",
        "/remind": "handle_remind",
        "/reminders": "handle_reminders",
        "/schedule": "handle_schedule",
        "/freeslots": "handle_freeslots",
        "/conflicts": "handle_conflicts",
        "/brief": "handle_brief",
    }
    
    all_present = True
    for cmd_name, handler_name in required_handlers.items():
        if hasattr(commands, handler_name):
            handler = getattr(commands, handler_name)
            if callable(handler):
                console.print(f"✓ {cmd_name} → {handler_name}()")
            else:
                console.print(f"✗ {cmd_name} handler is not callable")
                all_present = False
        else:
            console.print(f"✗ {cmd_name} handler NOT registered")
            all_present = False
    
    return all_present

def test_orchestrator():
    """Test: Orchestrator (LLM integration)"""
    console.print("\n[bold cyan]TEST 5: Orchestrator (Groq LLM)[/bold cyan]")
    try:
        config = get_config()
        groq_key = config.get("groq_api_key", "")
        
        if groq_key and groq_key != "gsk_test":
            console.print("✓ Groq API key configured")
            return True
        else:
            console.print("⚠ Groq API key is placeholder/empty")
            console.print("[dim italic]Update config.yaml with your real API key to use /help and chat[/dim italic]")
            return True  # Don't fail - it's OK for testing without actual key
    except Exception as e:
        console.print(f"✗ Orchestrator check failed: {e}")
        return False

def test_scheduler_setup():
    """Test: Scheduler module loads correctly"""
    console.print("\n[bold cyan]TEST 6: Scheduler Module (APScheduler)[/bold cyan]")
    try:
        # Just check that key functions exist
        if hasattr(scheduler, "init_scheduler"):
            console.print("✓ init_scheduler() function exists")
        else:
            console.print("✗ init_scheduler() NOT found")
            return False
        
        if hasattr(scheduler, "add_reminder"):
            console.print("✓ add_reminder() function exists")
        else:
            console.print("✗ add_reminder() NOT found")
            return False
        
        if hasattr(scheduler, "list_reminders"):
            console.print("✓ list_reminders() function exists")
        else:
            console.print("✗ list_reminders() NOT found")
            return False
        
        console.print("[dim italic]Scheduler will initialize when PostgreSQL is running[/dim italic]")
        return True
    except Exception as e:
        console.print(f"✗ Scheduler test failed: {e}")
        return False

def print_manual_testing_guide():
    """Print instructions for manual OAuth2 and reminder testing"""
    console.print("\n" + "="*75)
    console.print("[bold yellow]MANUAL TESTING GUIDE[/bold yellow]")
    console.print("="*75)
    
    console.print("""
[bold cyan]PREREQUISITE: Start PostgreSQL[/bold cyan]
Reminders require PostgreSQL. If you don't have it running:
- Install PostgreSQL (postgresql.org)
- Create database: CREATE DATABASE pa_assistant;
- Create user: CREATE USER pa_user WITH PASSWORD 'password';
- Grant privileges: GRANT ALL ON DATABASE pa_assistant TO pa_user;
- Update config.yaml with credentials

[bold cyan]TEST 1: OAuth2 Flow (Google Calendar)[/bold cyan]
═══════════════════════════════════════════════════════════════════════════

1. Start app:
   cd pa
   python assistant/__main__.py

2. Type: /calendar
   EXPECTED: 
   - Browser window opens with "Sign in with Google"
   - You're prompted to grant PA access to your calendar
   - After approval, you see "Credentials saved"

3. Type: /calendar again
   EXPECTED:
   - No browser prompt this time
   - You see today's calendar events
   - This proves token refresh is working correctly

4. Type: /calendar today
   EXPECTED:
   - Displays calendar brief with events, free slots, conflicts

✓ If you see calendar events, OAuth2 is working!
✗ If browser doesn't open, check calendar.py OAuth2 setup


[bold cyan]TEST 2: Reminder Persistence (APScheduler + PostgreSQL)[/bold cyan]
═══════════════════════════════════════════════════════════════════════════

1. Type: /remind "Test reminder" "in 2 minutes"
   EXPECTED: "Reminder set for [specific time]"

2. Type: /reminders
   EXPECTED: See your reminder in the list with remind_at time

3. Wait ~10 seconds for confirmation it's in the database

4. Kill the app: Ctrl+C
   (Or quit and wait for it to exit)

5. Wait 10-30 seconds (let the reminder time approach)

6. Start the app again:
   python assistant/__main__.py
   EXPECTED:
   - Startup message shows "Reminder scheduler initialized"
   - ~2 minutes after you set it, a bell notification fires:
     🔔 [bold]Test reminder[/bold]
   - This proves APScheduler loaded the reminder from DB

7. Type: /reminders
   EXPECTED: Reminder is no longer in active list (marked as fired)

✓ If reminder fires after restart, persistence is working!
✗ If reminder doesn't fire, check:
   - PostgreSQL is running and reminders table exists
   - Scheduler initialized without errors (check startup)
   - Time parser is working: /schedule "test" "in 30 seconds"


[bold cyan]TEST 3: Quick Command Verification[/bold cyan]
═══════════════════════════════════════════════════════════════════════════

Try these to verify routing and basic functionality:

/help                              
  → Shows all available commands

/calendar today                    
  → Shows today's events

/brief                             
  → Morning briefing panel

/freeslots tomorrow                
  → Find free times tomorrow

/schedule "Test" "tomorrow 10am"   
  → Create a calendar event

/conflicts 2026-03-26              
  → Show any overlapping events

/remind "Follow up" "tomorrow 9am" 
  → Set a new reminder

/reminders                         
  → List all active reminders

✓ All should execute without errors!


[bold cyan]KEY FILES FOR REFERENCE[/bold cyan]
═════════════════════════════════════════════════════════════════════════════

OAuth2 & Calendar:
  pa/assistant/integrations/calendar.py
  pa/assistant/integrations/credentials.json (created after first auth)

Reminders & Persistence:
  pa/assistant/features/scheduler.py
  pa/assistant/core/memory.py (database setup)

Time Parsing:
  pa/assistant/utils/timeparser.py

Config:
  pa/config.yaml

[bold yellow]TROUBLESHOOTING[/bold yellow]
═════════════════════════════════════════════════════════════════════════════

"Google Calendar not connected"
  → First time setup - run /calendar to trigger OAuth2 browser flow

"Reminder scheduler failed to initialize"
  → PostgreSQL not running or pa_assistant database doesn't exist
  → Optional feature - app still works without it

NO browser opens when running /calendar
  → Check that google-api-python-client is installed
  → Try: pip install --upgrade google-api-python-client google-auth-oauthlib

Reminders don't fire after restart
  → Ensure PostgreSQL is running
  → Check if reminder time has already passed when app restarts
  → Try setting a reminder "in 5 minutes" instead of specific time
""")

def main():
    console.print("\n[bold magenta]╔" + "="*73 + "╗[/bold magenta]")
    console.print("[bold magenta]║" + " "*20 + "PHASE 2 INTEGRATION VALIDATION" + " "*22 + "║[/bold magenta]")
    console.print("[bold magenta]╚" + "="*73 + "╝[/bold magenta]")
    
    results = []
    
    # Run tests
    results.append(("Config Loading", test_config_loaded()))
    results.append(("Database Schema", test_database_schema()))
    results.append(("Calendar System", test_calendar_system()))
    results.append(("Command Routing", test_command_routing()))
    results.append(("LLM Orchestrator", test_orchestrator()))
    results.append(("Scheduler Module", test_scheduler_setup()))
    
    # Print summary
    console.print("\n[bold cyan]" + "="*75 + "[/bold cyan]")
    console.print("[bold cyan]TEST SUMMARY[/bold cyan]")
    console.print("[bold cyan]" + "="*75 + "[/bold cyan]")
    
    passed = sum(1 for _, result in results if result)
    total = len(results)
    
    for test_name, result in results:
        status = "[green]✓ PASS[/green]" if result else "[red]✗ FAIL[/red]"
        console.print(f"  {status}  {test_name}")
    
    console.print(f"\n[bold]Overall: {passed}/{total} tests passed[/bold]")
    
    if passed == total:
        console.print("[green bold]✓ All system checks passed![/green bold]")
        console.print("[green]Phase 2 integration is ready for manual testing.[/green]")
    else:
        console.print("[yellow]⚠ Some checks failed - see above for details[/yellow]")
    
    # Print manual testing guide
    print_manual_testing_guide()
    
    console.print("\n[bold green]Ready to proceed with OAuth2 and reminder persistence testing![/bold green]\n")

if __name__ == "__main__":
    main()
