#!/usr/bin/env python3
"""
Comprehensive test for Phase 2 integration:
1. OAuth2 flow (calendar integration)
2. Reminder persistence across restarts
3. Command routing validation
"""

import sys
import time
import datetime
from pathlib import Path

# Add pa directory to path
pa_dir = str(Path(__file__).resolve().parent / "pa")
if pa_dir not in sys.path:
    sys.path.insert(0, pa_dir)

from assistant.utils.display import get_config, console
from assistant.core import memory, commands
from assistant.integrations import calendar as cal_integration
from assistant.features import scheduler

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
            console.print("✓ Calendar config block found")
        else:
            console.print("✗ Calendar config block is incomplete")
            return False
            
        return True
    except Exception as e:
        console.print(f"✗ Config loading failed: {e}")
        return False

def test_database_connection():
    """Test: Database connection and schema"""
    console.print("\n[bold cyan]TEST 2: Database Connection & Schema[/bold cyan]")
    try:
        memory.init_db()
        console.print("✓ Database connected")
        
        # Check if reminders table exists
        conn = memory.get_connection()
        with conn:
            with conn.cursor() as cur:
                cur.execute("""
                    SELECT EXISTS (
                        SELECT 1 FROM information_schema.tables 
                        WHERE table_name = 'reminders'
                    )
                """)
                exists = cur.fetchone()[0]
                if exists:
                    console.print("✓ Reminders table exists")
                    return True
                else:
                    console.print("✗ Reminders table NOT found")
                    return False
    except Exception as e:
        console.print(f"✗ Database test failed: {e}")
        return False

def test_calendar_integration():
    """Test: Calendar integration detection"""
    console.print("\n[bold cyan]TEST 3: Calendar Integration[/bold cyan]")
    try:
        connected = cal_integration.check_calendar_connection()
        if connected:
            console.print("✓ Google Calendar credentials found")
            console.print("[dim italic]Note: Browser auth will trigger on first /calendar command[/dim italic]")
        else:
            console.print("⚠ Google Calendar not configured (expected on first run)")
            console.print("[dim italic]This is OK - OAuth2 flow will trigger when you run /calendar[/dim italic]")
        return True
    except Exception as e:
        console.print(f"✗ Calendar check failed: {e}")
        return False

def test_command_handlers():
    """Test: All command handlers are registered"""
    console.print("\n[bold cyan]TEST 4: Command Handler Registration[/bold cyan]")
    
    required_handlers = {
        "/calendar": commands.handle_calendar,
        "/remind": commands.handle_remind,
        "/reminders": commands.handle_reminders,
        "/schedule": commands.handle_schedule,
        "/freeslots": commands.handle_freeslots,
        "/conflicts": commands.handle_conflicts,
        "/brief": commands.handle_brief,
    }
    
    all_present = True
    for cmd_name, handler in required_handlers.items():
        if callable(handler):
            console.print(f"✓ {cmd_name} handler registered")
        else:
            console.print(f"✗ {cmd_name} handler NOT found")
            all_present = False
    
    return all_present

def test_scheduler_initialization():
    """Test: Scheduler can initialize"""
    console.print("\n[bold cyan]TEST 5: Scheduler Initialization[/bold cyan]")
    try:
        scheduler.init_scheduler()
        console.print("✓ APScheduler initialized successfully")
        console.print("[dim italic]Scheduler is running in background[/dim italic]")
        return True
    except Exception as e:
        console.print(f"⚠ Scheduler init warning: {e}")
        console.print("[dim italic]This may be OK if PostgreSQL isn't running[/dim italic]")
        return False

def print_test_instructions():
    """Print manual test instructions"""
    console.print("\n" + "="*70)
    console.print("[bold yellow]MANUAL TESTING INSTRUCTIONS[/bold yellow]")
    console.print("="*70)
    
    console.print("\n[bold cyan]Test 1: OAuth2 Flow[/bold cyan]")
    console.print("""
1. Start the app: python -m assistant
2. Type: /calendar
3. EXPECTED: Browser window opens with Google login prompt
4. Sign in with your Google account and grant calendar access
5. EXPECTED: Tokens saved to credentials.json
6. Type: /calendar again
7. EXPECTED: No browser prompt (token refresh worked)
8. You should see today's events

[yellow]Why this matters:[/yellow] This proves Google Calendar OAuth2 is working correctly.
""")
    
    console.print("\n[bold cyan]Test 2: Reminder Persistence[/bold cyan]")
    console.print("""
1. Start the app: python -m assistant
2. Type: /remind "Test reminder" "in 2 minutes"
3. EXPECTED: "Reminder set for [time]"
4. Type: /reminders
5. EXPECTED: Your test reminder appears in the list
6. Kill the app (Ctrl+C)
7. Wait ~20 seconds
8. Start the app again
9. EXPECTED: Bell notification fires with "Test reminder" message
10. Type: /reminders
11. EXPECTED: Reminder marked as fired (off the active list)

[yellow]Why this matters:[/yellow] This proves APScheduler is persisting reminders 
to PostgreSQL and reloading them correctly on startup.
""")
    
    console.print("\n[bold cyan]Test 3: Quick Command Verification[/bold cyan]")
    console.print("""
Try these commands to verify routing is working:

/help                              - Show all commands
/brief                             - Calendar briefing
/calendar today                    - Today's events
/schedule "Meeting" "tomorrow 2pm" - Schedule event
/freeslots thursday                - Find free time
/conflicts 2026-03-26              - Show conflicts

All should work without errors.
""")

def main():
    console.print("[bold magenta]" + "="*70 + "[/bold magenta]")
    console.print("[bold magenta]PHASE 2 INTEGRATION TEST SUITE[/bold magenta]")
    console.print("[bold magenta]" + "="*70 + "[/bold magenta]")
    
    results = []
    
    # Run automated tests
    results.append(("Config Loading", test_config_loaded()))
    results.append(("Database Connection", test_database_connection()))
    results.append(("Calendar Integration", test_calendar_integration()))
    results.append(("Command Hand lers", test_command_handlers()))
    results.append(("Scheduler Init", test_scheduler_initialization()))
    
    # Print summary
    console.print("\n[bold cyan]" + "="*70 + "[/bold cyan]")
    console.print("[bold cyan]AUTOMATED TEST SUMMARY[/bold cyan]")
    console.print("[bold cyan]" + "="*70 + "[/bold cyan]")
    
    passed = sum(1 for _, result in results if result)
    total = len(results)
    
    for test_name, result in results:
        status = "[green]✓ PASS[/green]" if result else "[red]✗ FAIL[/red]"
        console.print(f"{status} {test_name}")
    
    console.print(f"\n[bold]Result: {passed}/{total} passed[/bold]")
    
    if passed == total:
        console.print("[green]All automated tests passed![/green]")
    else:
        console.print("[yellow]Some tests failed - see details above[/yellow]")
    
    # Print manual testing instructions
    print_test_instructions()
    
    console.print("\n[bold green]Setup complete! Ready for manual testing.[/bold green]")
    console.print("[dim]For questions or issues, check the README.md[/dim]\n")

if __name__ == "__main__":
    main()
