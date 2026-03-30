"""Time parser utility for natural language date and time extraction."""

import re
from datetime import datetime, timedelta
import dateparser
import pytz
from assistant.utils.display import get_config

def get_tz_str() -> str:
    """Get timezone string from config."""
    config = get_config()
    tz = config.get("timezone", "UTC")
    return tz if tz else "UTC"


def _normalize_time_hints(text: str) -> str:
    """Inject default times for broad periods like morning/afternoon."""
    normalized = text
    # Apply defaults only when phrases do not already contain explicit clock time.
    if not re.search(r"\d{1,2}:\d{2}|\d{1,2}\s*(am|pm)\b", normalized):
        normalized = re.sub(r"\bmorning\b", "9:00 am", normalized)
        normalized = re.sub(r"\bafternoon\b", "2:00 pm", normalized)
        normalized = re.sub(r"\bevening\b", "6:00 pm", normalized)
        normalized = re.sub(r"\bnight\b", "8:00 pm", normalized)
    return normalized


def _to_tz_aware(dt: datetime, tz_name: str):
    """Ensure datetime is timezone-aware in configured timezone."""
    try:
        tz = pytz.timezone(tz_name)
        if dt.tzinfo is None:
            return tz.localize(dt)
        return dt.astimezone(tz)
    except Exception:
        return None

def parse_datetime(text: str) -> datetime:
    """
    Returns a timezone-aware Python datetime or None if unparsable.
    Handles 'tomorrow at 3pm', 'Friday afternoon', 'in 2 hours', etc.
    """
    try:
        if not text:
            return None
            
        text_lower = text.lower().strip()
        if not text_lower:
            return None

        tz_name = get_tz_str()
        text_lower = _normalize_time_hints(text_lower)

        try:
            tz = pytz.timezone(tz_name)
        except Exception:
            tz_name = "UTC"
            tz = pytz.UTC

        settings = {
            'PREFER_DATES_FROM': 'future',
            'RETURN_AS_TIMEZONE_AWARE': True,
            'TIMEZONE': tz_name,
            'RELATIVE_BASE': datetime.now(tz),
        }
        
        parsed = dateparser.parse(text_lower, settings=settings)
        if parsed is None:
            return None

        return _to_tz_aware(parsed, tz_name)
    except Exception:
        return None

def parse_duration(text: str):
    """
    Returns duration in minutes as int or None.
    Handles '30 minutes', '1 hour', '1.5 hours', '45 mins'.
    """
    try:
        if not text:
            return None
            
        text = text.lower().strip()
        if not text:
            return None
        
        hours = 0.0
        minutes = 0.0
        
        hour_match = re.search(r'([\d.]+)\s*(h|hr|hrs|hour|hours)', text)
        if hour_match:
            hours = float(hour_match.group(1))
            
        min_match = re.search(r'([\d.]+)\s*(m|min|mins|minute|minutes)\b', text)
        if min_match:
            minutes = float(min_match.group(1))
            
        if hours == 0.0 and minutes == 0.0:
            return None
            
        total_mins = int(hours * 60 + minutes)
        return total_mins if total_mins > 0 else None
    except Exception:
        return None

def format_datetime(dt: datetime) -> str:
    """
    Returns human-friendly string:
    'Today at 3:00 PM', 'Tomorrow at 10:30 AM', 'Monday, Apr 7 at 2:00 PM'
    """
    try:
        if not dt:
            return ""
            
        tz_name = get_tz_str()
        try:
            tz = pytz.timezone(tz_name)
        except Exception:
            tz = pytz.UTC
        now = datetime.now(tz)
        
        # Convert dt to local timezone if needed
        if dt.tzinfo is None:
            dt_local = tz.localize(dt)
        else:
            dt_local = dt.astimezone(tz)
        
        # Cross-platform way to cleanly strip leading zeros from time format mapping
        time_str = dt_local.strftime("%I:%M %p").lstrip('0')
        
        date_diff = dt_local.date() - now.date()
        
        if date_diff.days == 0:
            return f"Today at {time_str}"
        elif date_diff.days == 1:
            return f"Tomorrow at {time_str}"
        elif date_diff.days == -1:
            return f"Yesterday at {time_str}"
        else:
            date_str = f"{dt_local.strftime('%A, %b')} {dt_local.day}"
            return f"{date_str} at {time_str}"
    except Exception:
        return ""

def format_duration(minutes: int) -> str:
    """
    Returns '30 minutes', '1 hour', '1 hour 30 minutes'
    """
    try:
        if minutes is None or not isinstance(minutes, (int, float)) or minutes < 0:
            return ""
            
        minutes = int(minutes)
        if minutes == 0:
            return "0 minutes"
            
        hours = minutes // 60
        remaining_mins = minutes % 60
        
        parts = []
        if hours == 1:
            parts.append("1 hour")
        elif hours > 1:
            parts.append(f"{hours} hours")
            
        if remaining_mins == 1:
            parts.append("1 minute")
        elif remaining_mins > 1 or (hours == 0 and remaining_mins > 0):
            parts.append(f"{remaining_mins} minutes")
            
        return " ".join(parts)
    except Exception:
        return ""
