"""Google Calendar Integration Module."""

import sys
from pathlib import Path
from rich.console import Console
from rich.panel import Panel
from datetime import datetime, timedelta, time
try:
    import zoneinfo
except ImportError:
    zoneinfo = None
from googleapiclient.errors import HttpError
from assistant.utils.display import get_config

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from google.auth.exceptions import RefreshError

console = Console()

# If modifying these scopes, delete the file token.json.
SCOPES = ["https://www.googleapis.com/auth/calendar"]

# Paths
DATA_DIR = Path(__file__).parent.parent.parent / "data"
CREDS_FILE = DATA_DIR / "credentials.json"
TOKEN_FILE = DATA_DIR / "token.json"

def _print_setup_guide():
    """Print the rich-formatted setup guide for Google Calendar API and exit."""
    guide = (
        "[bold cyan]Setup Instructions:[/bold cyan]\n"
        "1. Go to [link=https://console.cloud.google.com]console.cloud.google.com[/link]\n"
        "2. Create a project -> Enable Google Calendar API\n"
        "3. Create OAuth2 credentials (Desktop app)\n"
        "4. Download as [bold]data/credentials.json[/bold]\n\n"
        "[italic dim]Place the file in your 'data' directory and try again.[/italic dim]"
    )
    console.print(Panel(guide, title="Google Calendar API Credentials Missing", border_style="red"))
    sys.exit(1)

def get_calendar_service(interactive: bool = True):
    """
    Authenticates and returns a Google Calendar API service object.
    If interactive is True, missing tokens trigger OAuth browser flow.
    If interactive is False, returns None if authentication fails or token is missing (useful for startup check).
    """
    creds = None
    
    # Ensure data directory exists
    DATA_DIR.mkdir(parents=True, exist_ok=True)

    # 1. Check if token.json exists and is valid
    if TOKEN_FILE.exists():
        try:
            creds = Credentials.from_authorized_user_file(str(TOKEN_FILE), SCOPES)
        except Exception:
            # Corrupt token file
            pass

    # 2. Check validity and refresh if needed
    if creds and creds.expired and creds.refresh_token:
        try:
            creds.refresh(Request())
        except RefreshError:
            # Token completely expired or revoked -> Delete token and re-authenticate
            TOKEN_FILE.unlink(missing_ok=True)
            creds = None
        except Exception:
            # Some other error renewing Token
            creds = None

    # 3. If still no valid creds, trigger OAuth flow only if interactive
    if not creds or not creds.valid:
        if not interactive:
            return None

        # Check if credentials.json is missing before attempting auth flow
        if not CREDS_FILE.exists():
            _print_setup_guide()

        try:
            flow = InstalledAppFlow.from_client_secrets_file(
                str(CREDS_FILE), SCOPES
            )
            # This launches a local server to capture the authorize code
            creds = flow.run_local_server(port=0)
            
            # Save the credentials for the next run
            with open(TOKEN_FILE, "w") as token:
                token.write(creds.to_json())
        except Exception as e:
            if not CREDS_FILE.exists():
                _print_setup_guide()
            else:
                console.print(f"[bold red]Failed to authenticate with Google Calendar:[/bold red] {e}")
                sys.exit(1)

    # Build and return the service
    try:
        service = build("calendar", "v3", credentials=creds)
        return service
    except Exception as e:
        console.print(f"[bold red]Failed to build calendar service:[/bold red] {e}")
        return None

def check_calendar_connection() -> bool:
    """
    Checks if Calendar integration is ready.
    Used by main.py startup validation.
    Returns True if token exists and valid (or renewable).
    Returns False if token is expired un-renewably or missing.
    """
    if not TOKEN_FILE.exists() or not CREDS_FILE.exists():
        return False
        
    try:
        creds = Credentials.from_authorized_user_file(str(TOKEN_FILE), SCOPES)
        if creds and creds.valid:
            return True
        if creds and creds.expired and creds.refresh_token:
            try:
                # Try renewing the token quietly
                creds.refresh(Request())
                with open(TOKEN_FILE, "w") as token:
                    token.write(creds.to_json())
                return True
            except RefreshError:
                return False
    except Exception:
        pass
        
    return False

def get_tz():
    """Return configured timezone as ZoneInfo if available, else None."""
    config = get_config()
    tz_str = config.get("timezone", "UTC")
    if zoneinfo:
        try:
            return zoneinfo.ZoneInfo(tz_str)
        except Exception:
            console.print(
                f"[bold red]Invalid timezone in config.yaml:[/bold red] '{tz_str}'. Falling back to naive datetimes."
            )
    return None


def _get_tz_name():
    """Return configured timezone name string for API calls."""
    config = get_config()
    return config.get("timezone", "UTC")


def _print_http_error(action, error):
    """Print a descriptive rich error for Google Calendar API failures."""
    status = None
    reason = None
    if getattr(error, "resp", None):
        status = getattr(error.resp, "status", None)
        reason = getattr(error.resp, "reason", None)
    details = reason or str(error)
    if status:
        console.print(
            f"[bold red]Calendar API Error during {action} (HTTP {status}):[/bold red] {details}"
        )
    else:
        console.print(f"[bold red]Calendar API Error during {action}:[/bold red] {details}")


def _parse_event_datetime(value, tz):
    """Parse RFC3339 date/dateTime from Google Calendar into datetime."""
    if not value:
        return None
    if "T" in value:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    else:
        # All-day date value (YYYY-MM-DD)
        dt = datetime.combine(datetime.fromisoformat(value).date(), time.min)
    if tz and dt.tzinfo is None:
        return dt.replace(tzinfo=tz)
    return dt

def _format_event(item):
    start = item.get('start', {}).get('dateTime', item.get('start', {}).get('date'))
    end = item.get('end', {}).get('dateTime', item.get('end', {}).get('date'))
    return {
        'event_id': item.get('id'),
        'title': item.get('summary', 'No Title'),
        'start': start,
        'end': end,
        'location': item.get('location', ''),
        'description': item.get('description', '')
    }

def get_today_events():
    """Returns list of event dicts for today."""
    try:
        service = get_calendar_service()
        if not service:
            return []
        
        tz = get_tz()
        tz_name = _get_tz_name()
        now = datetime.now(tz) if tz else datetime.now()
        start_of_day = now.replace(hour=0, minute=0, second=0, microsecond=0)
        end_of_day = start_of_day + timedelta(days=1)
        
        events_result = service.events().list(
            calendarId='primary',
            timeMin=start_of_day.isoformat(),
            timeMax=end_of_day.isoformat(),
            timeZone=tz_name,
            singleEvents=True,
            orderBy='startTime'
        ).execute()
        
        events = events_result.get('items', [])
        return [_format_event(e) for e in events]
    except HttpError as e:
        _print_http_error("fetching today's events", e)
        return []
    except Exception as e:
        console.print(f"[bold red]Unexpected Error:[/bold red] {str(e)}")
        return []

def get_upcoming_events(days=7):
    """Returns events for next N days, grouped by date."""
    try:
        service = get_calendar_service()
        if not service:
            return {}
            
        tz = get_tz()
        tz_name = _get_tz_name()
        now = datetime.now(tz) if tz else datetime.now()
        start_time = now.replace(hour=0, minute=0, second=0, microsecond=0)
        end_time = start_time + timedelta(days=days)
        
        events_result = service.events().list(
            calendarId='primary',
            timeMin=start_time.isoformat(),
            timeMax=end_time.isoformat(),
            timeZone=tz_name,
            singleEvents=True,
            orderBy='startTime'
        ).execute()
        
        events = events_result.get('items', [])
        grouped = {}
        for e in events:
            fmt = _format_event(e)
            if fmt['start']:
                date_str = fmt['start'][:10]
                if date_str not in grouped:
                    grouped[date_str] = []
                grouped[date_str].append(fmt)
                
        return grouped
    except HttpError as e:
        _print_http_error("fetching upcoming events", e)
        return {}
    except Exception as e:
        console.print(f"[bold red]Unexpected Error:[/bold red] {str(e)}")
        return {}

def create_event(title, start_dt, end_dt, description=None, location=None):
    """Creates event, returns event_id."""
    try:
        service = get_calendar_service()
        if not service:
            return None
            
        event_body = {
            'summary': title,
            'start': {'dateTime': start_dt.isoformat()},
            'end': {'dateTime': end_dt.isoformat()},
        }
        if description:
            event_body['description'] = description
        if location:
            event_body['location'] = location
            
        tz = get_tz()
        tz_name = _get_tz_name()
        if tz:
            event_body['start']['timeZone'] = tz_name
            event_body['end']['timeZone'] = tz_name

        event = service.events().insert(calendarId='primary', body=event_body).execute()
        return event.get('id')
    except HttpError as e:
        _print_http_error("creating an event", e)
        return None
    except Exception as e:
        console.print(f"[bold red]Unexpected Error:[/bold red] {str(e)}")
        return None

def delete_event(event_id):
    """Deletes by event ID, returns True/False."""
    try:
        service = get_calendar_service()
        if not service:
            return False
            
        service.events().delete(calendarId='primary', eventId=event_id).execute()
        return True
    except HttpError as e:
        _print_http_error("deleting an event", e)
        return False
    except Exception as e:
        console.print(f"[bold red]Unexpected Error:[/bold red] {str(e)}")
        return False

def check_conflicts(start_dt, end_dt):
    """Returns list of conflicting events if any exist in that window."""
    try:
        service = get_calendar_service()
        if not service:
            return []
        tz_name = _get_tz_name()
            
        events_result = service.events().list(
            calendarId='primary',
            timeMin=start_dt.isoformat(),
            timeMax=end_dt.isoformat(),
            timeZone=tz_name,
            singleEvents=True,
            orderBy='startTime'
        ).execute()
        
        events = events_result.get('items', [])
        return [_format_event(e) for e in events]
    except HttpError as e:
        _print_http_error("checking conflicts", e)
        return []
    except Exception as e:
        console.print(f"[bold red]Unexpected Error:[/bold red] {str(e)}")
        return []

def find_free_slots(date, duration_minutes=60):
    """
    Returns list of free time windows on a given date as list of {start, end} dicts,
    comparing existing events against working hours 09:00-18:00
    """
    try:
        service = get_calendar_service()
        if not service:
            return []

        tz = get_tz()
        work_start = datetime.combine(date, time(9, 0), tzinfo=tz)
        work_end = datetime.combine(date, time(18, 0), tzinfo=tz)

        tz_name = _get_tz_name()
        events_result = service.events().list(
            calendarId='primary',
            timeMin=work_start.isoformat(),
            timeMax=work_end.isoformat(),
            timeZone=tz_name,
            singleEvents=True,
            orderBy='startTime'
        ).execute()
        conflicts = [_format_event(e) for e in events_result.get('items', [])]
        
        free_slots = []
        current_time = work_start
        
        parsed_conflicts = []
        for c in conflicts:
            start_str = c.get('start')
            end_str = c.get('end')
            if not start_str or not end_str:
                continue
            try:
                c_start = _parse_event_datetime(start_str, tz)
                c_end = _parse_event_datetime(end_str, tz)
                if c_start is None or c_end is None:
                    continue

                # Clip conflicts to working window bounds.
                c_start = max(c_start, work_start)
                c_end = min(c_end, work_end)
                if c_start >= c_end:
                    continue
                parsed_conflicts.append((c_start, c_end))
            except ValueError:
                pass 
                
        parsed_conflicts.sort(key=lambda x: x[0])
        
        for p_start, p_end in parsed_conflicts:
            if current_time + timedelta(minutes=duration_minutes) <= p_start:
                free_slots.append({
                    "start": current_time,
                    "end": p_start
                })
            if p_end > current_time:
                current_time = p_end
                
        if current_time + timedelta(minutes=duration_minutes) <= work_end:
            free_slots.append({
                "start": current_time,
                "end": work_end
            })
            
        return free_slots
    except HttpError as e:
        _print_http_error("finding free slots", e)
        return []
    except Exception as e:
        console.print(f"[bold red]Unexpected Error:[/bold red] {str(e)}")
        return []


def _date_label_for(dt_obj, today):
    """Create a user-friendly label for a slot date."""
    if dt_obj.date() == today:
        return f"Today ({dt_obj.strftime('%Y-%m-%d')})"
    if dt_obj.date() == today + timedelta(days=1):
        return f"Tomorrow ({dt_obj.strftime('%Y-%m-%d')})"
    return dt_obj.strftime("%A, %Y-%m-%d")


def _pairwise_conflicts(events, tz):
    """Return overlapping event pairs for a list of event dicts."""
    parsed = []
    for event in events:
        start_dt = _parse_event_datetime(event.get("start"), tz)
        end_dt = _parse_event_datetime(event.get("end"), tz)
        if start_dt and end_dt and start_dt < end_dt:
            parsed.append((start_dt, end_dt, event))

    parsed.sort(key=lambda x: x[0])
    conflicts = []
    for i in range(len(parsed)):
        a_start, a_end, a_event = parsed[i]
        for j in range(i + 1, len(parsed)):
            b_start, b_end, b_event = parsed[j]
            if b_start >= a_end:
                break
            conflicts.append({"event_a": a_event, "event_b": b_event})
    return conflicts


def suggest_meeting_time(duration_minutes=60, within_days=7):
    """
    Find up to next 3 available free slots across the next N days.
    Prefers weekdays; falls back to weekends only if no weekday slots exist.
    """
    try:
        tz = get_tz()
        now = datetime.now(tz) if tz else datetime.now()
        start_date = now.date()

        weekday_slots = []
        weekend_slots = []

        for offset in range(max(1, within_days)):
            current_date = start_date + timedelta(days=offset)
            day_slots = find_free_slots(current_date, duration_minutes=duration_minutes)
            if not day_slots:
                continue

            for slot in day_slots:
                start_dt = slot.get("start")
                end_dt = slot.get("end")
                if not start_dt or not end_dt:
                    continue

                # Enforce 09:00-18:00 bounds even if upstream logic changes.
                if start_dt.hour < 9 or end_dt.hour > 18 or (end_dt.hour == 18 and end_dt.minute > 0):
                    continue

                slot_payload = {
                    "start": start_dt,
                    "end": end_dt,
                    "date_label": _date_label_for(start_dt, start_date),
                }
                if current_date.weekday() < 5:
                    weekday_slots.append(slot_payload)
                else:
                    weekend_slots.append(slot_payload)

        selected = weekday_slots if weekday_slots else weekend_slots
        selected.sort(key=lambda s: s["start"])
        return selected[:3]
    except HttpError as e:
        _print_http_error("suggesting meeting times", e)
        return []
    except Exception as e:
        console.print(f"[bold red]Unexpected Error:[/bold red] {str(e)}")
        return []


def add_travel_buffer(event_id, buffer_minutes=30):
    """Create a blocker event immediately before the target event."""
    try:
        service = get_calendar_service()
        if not service:
            return None

        event = service.events().get(calendarId="primary", eventId=event_id).execute()
        target = _format_event(event)
        tz = get_tz()

        target_start = _parse_event_datetime(target.get("start"), tz)
        if target_start is None:
            return None

        buffer_start = target_start - timedelta(minutes=max(1, buffer_minutes))
        buffer_end = target_start

        target_title = target.get("title", "Event")
        return create_event(
            title=f"Travel buffer - {target_title}",
            start_dt=buffer_start,
            end_dt=buffer_end,
            description=f"Buffer before event: {target_title}",
            location=target.get("location") or None,
        )
    except HttpError as e:
        _print_http_error("adding travel buffer", e)
        return None
    except Exception as e:
        console.print(f"[bold red]Unexpected Error:[/bold red] {str(e)}")
        return None


def get_day_summary(date=None):
    """
    Return structured day summary for a given date.
    """
    try:
        service = get_calendar_service()
        if not service:
            return None

        tz = get_tz()
        tz_name = _get_tz_name()

        if date is None:
            target_date = (datetime.now(tz) if tz else datetime.now()).date()
        elif isinstance(date, datetime):
            target_date = date.date()
        else:
            target_date = date

        day_start = datetime.combine(target_date, time(0, 0), tzinfo=tz)
        day_end = day_start + timedelta(days=1)

        events_result = service.events().list(
            calendarId="primary",
            timeMin=day_start.isoformat(),
            timeMax=day_end.isoformat(),
            timeZone=tz_name,
            singleEvents=True,
            orderBy="startTime",
        ).execute()

        events = [_format_event(e) for e in events_result.get("items", [])]

        parsed = []
        for e in events:
            start_dt = _parse_event_datetime(e.get("start"), tz)
            end_dt = _parse_event_datetime(e.get("end"), tz)
            if start_dt and end_dt and start_dt < end_dt:
                parsed.append((start_dt, end_dt, e))
        parsed.sort(key=lambda item: item[0])

        busy_seconds = 0
        for start_dt, end_dt, _ in parsed:
            clipped_start = max(start_dt, day_start)
            clipped_end = min(end_dt, day_end)
            if clipped_end > clipped_start:
                busy_seconds += (clipped_end - clipped_start).total_seconds()

        first_event = None
        last_event = None
        if parsed:
            first_event = {
                "title": parsed[0][2].get("title", "No Title"),
                "start": parsed[0][0].isoformat(),
            }
            last_event = {
                "title": parsed[-1][2].get("title", "No Title"),
                "end": parsed[-1][1].isoformat(),
            }

        free_slots = find_free_slots(target_date)
        conflict_pairs = _pairwise_conflicts(events, tz)

        return {
            "date": target_date.isoformat(),
            "total_events": len(events),
            "first_event": first_event,
            "last_event": last_event,
            "busy_hours": round(busy_seconds / 3600.0, 2),
            "free_slots": free_slots,
            "conflicts": conflict_pairs,
        }
    except HttpError as e:
        _print_http_error("building day summary", e)
        return None
    except Exception as e:
        console.print(f"[bold red]Unexpected Error:[/bold red] {str(e)}")
        return None


def detect_conflicts_in_range(days=7):
    """Scan next N days and return overlapping event conflicts."""
    try:
        tz = get_tz()
        now = datetime.now(tz) if tz else datetime.now()
        start_date = now.date()
        conflicts = []

        for offset in range(max(1, days)):
            target_date = start_date + timedelta(days=offset)
            summary = get_day_summary(target_date)
            if not summary:
                continue

            for pair in summary.get("conflicts", []):
                conflicts.append(
                    {
                        "date": target_date.isoformat(),
                        "event_a": pair.get("event_a"),
                        "event_b": pair.get("event_b"),
                    }
                )

        return conflicts
    except HttpError as e:
        _print_http_error("detecting conflicts", e)
        return []
    except Exception as e:
        console.print(f"[bold red]Unexpected Error:[/bold red] {str(e)}")
        return []
