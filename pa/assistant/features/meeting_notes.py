"""Meeting notes processor that saves markdown notes and creates local tasks."""

from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from assistant.core import orchestrator
from assistant.features import task_store
from assistant.utils.timeparser import parse_datetime

MEETINGS_DIR = Path(__file__).parent.parent.parent / "data" / "meetings"


def _strip_json_fences(text: str) -> str:
    cleaned = str(text or "").strip()
    if cleaned.startswith("```"):
        lines = cleaned.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        cleaned = "\n".join(lines).strip()

    # Extract first JSON array if model adds extra wrapper text.
    start = cleaned.find("[")
    end = cleaned.rfind("]")
    if start != -1 and end != -1 and end > start:
        cleaned = cleaned[start : end + 1]

    return cleaned


def _safe_json_array(text: str) -> list[dict[str, Any]]:
    cleaned = _strip_json_fences(text)
    if not cleaned:
        return []

    try:
        payload = json.loads(cleaned)
    except Exception:
        return []

    if not isinstance(payload, list):
        return []

    normalized: list[dict[str, Any]] = []
    for item in payload:
        if not isinstance(item, dict):
            continue

        normalized.append(
            {
                "title": str(item.get("title") or "").strip(),
                "assignee": str(item.get("assignee") or "Me").strip() or "Me",
                "due_date": item.get("due_date"),
                "priority": str(item.get("priority") or "medium").strip().lower() or "medium",
                "project": (str(item.get("project") or "").strip() or None),
            }
        )

    return normalized


def _chat(prompt: str) -> str:
    client = orchestrator.client
    model = orchestrator.model
    if not client:
        return ""

    try:
        response = client.chat.completions.create(
            model=model,
            messages=[{"role": "user", "content": prompt}],
        )
        return str(response.choices[0].message.content or "").strip()
    except Exception:
        return ""


def _sanitize_title_for_filename(title: str) -> str:
    raw = str(title or "meeting").strip().lower()
    raw = re.sub(r"[^a-z0-9]+", "_", raw)
    raw = raw.strip("_")
    return raw[:60] or "meeting"


def _short_uuid() -> str:
    return uuid4().hex[:8]


def process_meeting_notes(raw_text: str) -> list[dict[str, Any]]:
    """Extract action items from notes using Groq and return normalized dict list."""
    text = str(raw_text or "").strip()
    if not text:
        return []

    prompt = (
        "Extract all action items from these meeting notes.\n"
        "For each action item identify:\n"
        "- title: clear actionable task title\n"
        "- assignee: person responsible (use 'Me' if unclear)\n"
        "- due_date: if mentioned, as YYYY-MM-DD, null if not\n"
        "- priority: high if urgent language, medium default, low if vague\n"
        "- project: context or project name if identifiable\n"
        "Return ONLY a valid JSON array of objects with these exact keys:\n"
        "title, assignee, due_date, priority, project\n"
        "No other text, no markdown code blocks.\n\n"
        f"Meeting notes:\n{text}"
    )

    response = _chat(prompt)
    return _safe_json_array(response)


def format_meeting_summary(raw_text: str) -> str:
    """Generate concise 3-5 bullet summary from meeting notes."""
    text = str(raw_text or "").strip()
    if not text:
        return "- No notes provided."

    prompt = (
        "Summarise these meeting notes in 3-5 bullet points:\n"
        "key decisions, action item count, next steps.\n"
        "Plain text, use - for bullets, no headers.\n\n"
        f"Meeting notes:\n{text}"
    )

    response = _chat(prompt)
    return response or "- Could not generate summary."


def create_tasks_from_meeting(raw_text: str, filter_assignee="Me") -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Extract action items and create markdown tasks, optionally filtered by assignee."""
    items = process_meeting_notes(raw_text)
    if not items:
        return [], []

    created: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []

    for item in items:
        title = str(item.get("title") or "").strip()
        if not title:
            skipped.append(item)
            continue

        assignee = str(item.get("assignee") or "Me").strip() or "Me"
        if filter_assignee is not None and assignee.lower() != str(filter_assignee).strip().lower():
            skipped.append(item)
            continue

        due_value = item.get("due_date")
        due_dt = parse_datetime(str(due_value)) if due_value else None

        priority = str(item.get("priority") or "medium").strip().lower()
        if priority not in {"high", "medium", "low"}:
            priority = "medium"

        project = str(item.get("project") or "").strip() or None

        task = task_store.add_task(
            title=title,
            project=project,
            due_date=due_dt,
            priority=priority,
            tags=None,
            notes=f"From meeting | assignee: {assignee}",
        )

        if task:
            created.append(task)
        else:
            skipped.append(item)

    return created, skipped


def save_meeting_notes(title: str, raw_text: str, summary: str, action_items: list) -> str:
    """Save meeting note markdown file and return absolute file path as string."""
    MEETINGS_DIR.mkdir(parents=True, exist_ok=True)

    now = datetime.now()
    safe_title = _sanitize_title_for_filename(title)
    file_name = f"{now.strftime('%Y%m%d')}_{safe_title}.md"
    file_path = MEETINGS_DIR / file_name

    attendees = sorted(
        {
            str(item.get("assignee") or "").strip()
            for item in (action_items or [])
            if str(item.get("assignee") or "").strip()
        }
    )
    attendees_line = ", ".join(attendees) if attendees else "-"

    lines = [
        f"# Meeting: {str(title or 'Untitled Meeting').strip() or 'Untitled Meeting'}",
        f"Date: {now.strftime('%Y-%m-%d %H:%M')}",
        f"Attendees: {attendees_line}",
        "",
        "## Raw Notes",
        str(raw_text or "").rstrip(),
        "",
        "## Summary",
        str(summary or "- No summary").rstrip(),
        "",
        "## Action Items",
    ]

    if action_items:
        for item in action_items:
            task_id = str(item.get("id") or "").strip()[:8] if isinstance(item, dict) else ""
            task_id = task_id or _short_uuid()
            title_text = str(item.get("title") or "Untitled Task").strip() if isinstance(item, dict) else "Untitled Task"
            project = str(item.get("project") or "").strip() if isinstance(item, dict) else ""
            due_date = str(item.get("due_date") or "").strip() if isinstance(item, dict) else ""
            priority = str(item.get("priority") or "medium").strip().lower() if isinstance(item, dict) else "medium"
            if priority not in {"high", "medium", "low"}:
                priority = "medium"

            parts = [f"- [ ] [id:{task_id}] {title_text}"]
            if project:
                parts.append(f"@{project}")
            if due_date:
                parts.append(f"due({due_date})")
            parts.append(f"priority({priority})")
            lines.append(" ".join(parts))
    else:
        lines.append("- None")

    file_path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
    return str(file_path)


def get_meeting_history(limit=10) -> list[dict[str, Any]]:
    """Return latest meeting note files sorted by date DESC with action item counts."""
    MEETINGS_DIR.mkdir(parents=True, exist_ok=True)

    files = sorted(MEETINGS_DIR.glob("*.md"), key=lambda p: p.name, reverse=True)
    max_items = max(1, int(limit or 10))

    result: list[dict[str, Any]] = []
    for path in files[:max_items]:
        title = path.stem
        date_text = ""
        item_count = 0

        try:
            content = path.read_text(encoding="utf-8")
            for line in content.splitlines():
                if line.startswith("# Meeting:"):
                    title = line.split(":", 1)[1].strip() or title
                elif line.startswith("Date:"):
                    date_text = line.split(":", 1)[1].strip()
                elif line.strip().startswith("- [") and "[id:" in line:
                    item_count += 1
        except Exception:
            pass

        if not date_text and len(path.stem) >= 8 and path.stem[:8].isdigit():
            date_text = path.stem[:8]

        result.append(
            {
                "date": date_text,
                "title": title,
                "file_path": str(path),
                "action_item_count": item_count,
            }
        )

    return result
