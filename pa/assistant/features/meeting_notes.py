"""Meeting notes processor — extracts action items and creates tasks."""

import json
from typing import Any

from groq import Groq, AuthenticationError, RateLimitError, APIConnectionError

from assistant.utils.display import get_config, console, print_error, print_info
from assistant.utils.timeparser import parse_datetime
from assistant.features import task_manager

config = get_config()
api_key = config.get("groq_api_key", "")
model = config.get("model", "") or "llama3-70b-8192"

client = Groq(api_key=api_key) if api_key else None


def _call_groq(system_prompt: str, user_message: str) -> str:
    """Call Groq API with specified system and user prompts."""
    if not client:
        print_error("Groq client not initialized. Set GROQ_API_KEY in your environment or .env file.")
        return ""

    try:
        response = client.chat.completions.create(
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_message},
            ],
            model=model,
        )
        return response.choices[0].message.content
    except AuthenticationError:
        print_error("Invalid Groq API key. Check GROQ_API_KEY in your environment or .env file.")
        return ""
    except RateLimitError:
        print_error("Rate limit hit. Please wait a moment.")
        return ""
    except APIConnectionError:
        print_error("Cannot reach Groq API. Check your internet connection.")
        return ""
    except Exception as e:
        print_error(f"Unexpected Groq error: {str(e)}")
        return ""


def process_meeting_notes(raw_text: str) -> list[dict[str, Any]]:
    """
    Extract action items from meeting notes using Groq.
    Returns list of dicts with keys: title, assignee, due_date, priority, project
    """
    if not raw_text or not raw_text.strip():
        return []

    system_prompt = (
        "You are a meeting notes processor. Extract all action items from the provided "
        "meeting notes. For each action item identify:\n"
        "- The task title (clear, actionable)\n"
        "- The assignee if mentioned (or 'Me' if unclear)\n"
        "- The due date if mentioned (or null)\n"
        "- The priority (high if urgent language used, medium default, low if vague)\n"
        "- The project/context if identifiable\n"
        "Return ONLY a JSON array of objects with keys: title, assignee, due_date, priority, project\n"
        "No other text, no markdown, just the JSON array."
    )

    response = _call_groq(system_prompt, raw_text)
    if not response:
        return []

    try:
        cleaned = response.strip()
        if cleaned.startswith("```json"):
            cleaned = cleaned.split("```json")[1].split("```")[0].strip()
        elif cleaned.startswith("```"):
            cleaned = cleaned.split("```")[1].split("```")[0].strip()

        items = json.loads(cleaned)
        if not isinstance(items, list):
            return []

        return items
    except json.JSONDecodeError:
        print_error("Could not parse action items from Groq response")
        return []
    except Exception as e:
        print_error(f"Error processing action items: {str(e)}")
        return []


def create_tasks_from_meeting(
    raw_text: str, filter_assignee: str = "Me"
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """
    Process meeting notes and create tasks for matching assignees.
    Returns tuple: (created_tasks, skipped_items)
    """
    action_items = process_meeting_notes(raw_text)
    if not action_items:
        return [], []

    created = []
    skipped = []

    for item in action_items:
        assignee = str(item.get("assignee") or "").strip() or "Me"

        # Filter by assignee if specified
        if filter_assignee is not None:
            if assignee.lower() != filter_assignee.lower():
                skipped.append(item)
                continue

        title = str(item.get("title") or "").strip()
        if not title:
            skipped.append(item)
            continue

        # Parse due date
        due_date_raw = item.get("due_date")
        due_date = None
        if due_date_raw:
            due_date = parse_datetime(str(due_date_raw))

        priority = str(item.get("priority") or "medium").lower()
        if priority not in {"high", "medium", "low"}:
            priority = "medium"

        project = item.get("project")
        if project:
            project = str(project).strip() or None

        # Create task via task_manager
        task = task_manager.add_task(
            title=title,
            project=project,
            due_date=due_date,
            priority=priority,
            tags=None,
            notes=f"From meeting: {item.get('assignee', 'Unassigned')}",
        )

        if task:
            created.append(task)
        else:
            skipped.append(item)

    return created, skipped


def format_meeting_summary(raw_text: str) -> str:
    """
    Generate a concise summary of meeting notes.
    Returns summary as plain text.
    """
    if not raw_text or not raw_text.strip():
        return "No notes provided."

    system_prompt = (
        "Summarise these meeting notes in 3-5 bullet points covering: "
        "key decisions made, action items count, next steps. "
        "Be concise, use plain text, no headers."
    )

    response = _call_groq(system_prompt, raw_text)
    return response if response else "Could not generate summary."
