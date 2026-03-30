"""Local markdown-backed task storage used when Notion is unavailable."""

from __future__ import annotations

import os
import re
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

DATA_DIR = Path(__file__).parent.parent.parent / "data"
TASKS_FILE = DATA_DIR / "tasks.md"

_HEADER = (
    "<!-- Local fallback task store (used when Notion is unavailable). -->\n"
    "<!-- Format: - [ ] Title @project(Name) #tag due(YYYY-MM-DD) id(uuid4) priority(high) -->\n"
)

_TASK_LINE_RE = re.compile(r"^\s*-\s*\[(?P<checked>[ xX])\]\s+(?P<body>.+?)\s*$")
_METADATA_RE = re.compile(
    r"(?P<key>@project|#tag|due|id|priority|completed|created|status|notes)"
    r"(?:\((?P<value>[^)]*)\))?"
)


def _ensure_store_exists() -> None:
    """Create tasks file with a header if it does not exist."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    if not TASKS_FILE.exists():
        _atomic_write(_HEADER)


def _atomic_write(content: str) -> None:
    """Write content to tasks.md atomically using a temp file and os.replace."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    tmp_path = TASKS_FILE.with_suffix(".md.tmp")
    with open(tmp_path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(content)
    os.replace(tmp_path, TASKS_FILE)


def _parse_datetime(value: str | None) -> datetime | None:
    """Parse date/datetime strings into datetime, supporting YYYY-MM-DD and ISO8601."""
    if not value:
        return None

    text = str(value).strip()
    if not text:
        return None

    try:
        if len(text) == 10:
            return datetime.fromisoformat(text)
        return datetime.fromisoformat(text.replace("Z", "+00:00"))
    except Exception:
        return None


def _format_datetime(value: datetime | None) -> str | None:
    """Serialize datetime as YYYY-MM-DD when time is midnight, otherwise full ISO."""
    if value is None:
        return None

    if (
        value.hour == 0
        and value.minute == 0
        and value.second == 0
        and value.microsecond == 0
        and value.tzinfo is None
    ):
        return value.date().isoformat()
    return value.isoformat()


def _to_task_line(task: dict[str, Any]) -> str:
    """Convert a task dict to markdown checkbox line format."""
    title = str(task.get("title") or "").strip() or "Untitled Task"

    status = str(task.get("status") or "todo")
    checked = "x" if status == "done" else " "

    parts = [f"- [{checked}] {title}"]

    project = task.get("project")
    if project:
        parts.append(f"@project({project})")

    tags = task.get("tags") or []
    for tag in tags:
        tag_text = str(tag).strip().replace(" ", "-")
        if tag_text:
            parts.append(f"#{tag_text}")

    due_date = _format_datetime(task.get("due_date"))
    if due_date:
        parts.append(f"due({due_date})")

    task_id = str(task.get("id") or uuid4())
    parts.append(f"id({task_id})")

    priority = str(task.get("priority") or "medium").lower()
    if priority not in {"high", "medium", "low"}:
        priority = "medium"
    parts.append(f"priority({priority})")

    if status == "in_progress":
        parts.append("status(in_progress)")

    completed_at = _format_datetime(task.get("completed_at"))
    if status == "done" and completed_at:
        parts.append(f"completed({completed_at})")

    created_at = _format_datetime(task.get("created_at"))
    if created_at:
        parts.append(f"created({created_at})")

    notes = task.get("notes")
    if notes:
        safe_notes = str(notes).replace(")", "]")
        parts.append(f"notes({safe_notes})")

    return " ".join(parts)


def _parse_task_line(line: str) -> dict[str, Any] | None:
    """Parse one markdown checkbox line into a normalized task dict."""
    match = _TASK_LINE_RE.match(line)
    if not match:
        return None

    checked = match.group("checked").lower() == "x"
    body = match.group("body")

    metadata: dict[str, Any] = {
        "project": None,
        "tags": [],
        "due_date": None,
        "priority": "medium",
        "status": "done" if checked else "todo",
        "completed_at": None,
        "created_at": datetime.now(),
        "notes": None,
    }

    for item in _METADATA_RE.finditer(body):
        key = item.group("key")
        value = (item.group("value") or "").strip()

        if key == "@project":
            metadata["project"] = value or None
        elif key == "#tag":
            # Accept explicit #tag(value) token if present in future exports.
            if value:
                metadata["tags"].append(value)
        elif key.startswith("#") and key != "#tag":
            # Defensive branch; not expected with current regex.
            if key[1:]:
                metadata["tags"].append(key[1:])
        elif key == "due":
            metadata["due_date"] = _parse_datetime(value)
        elif key == "id":
            metadata["id"] = value or str(uuid4())
        elif key == "priority":
            priority = value.lower()
            metadata["priority"] = priority if priority in {"high", "medium", "low"} else "medium"
        elif key == "completed":
            metadata["completed_at"] = _parse_datetime(value)
        elif key == "created":
            created = _parse_datetime(value)
            if created:
                metadata["created_at"] = created
        elif key == "status":
            normalized = value.lower()
            if normalized in {"todo", "in_progress", "done"}:
                metadata["status"] = normalized
        elif key == "notes":
            metadata["notes"] = value or None

    # Collect simple #tag tokens such as #work or #deep-focus.
    for raw_tag in re.findall(r"#([A-Za-z0-9_-]+)", body):
        if raw_tag not in metadata["tags"]:
            metadata["tags"].append(raw_tag)

    # Remove metadata fragments to recover title text.
    stripped_body = body
    stripped_body = re.sub(r"@project\([^)]*\)", "", stripped_body)
    stripped_body = re.sub(r"#([A-Za-z0-9_-]+)", "", stripped_body)
    stripped_body = re.sub(r"\b(due|id|priority|completed|created|status|notes)\([^)]*\)", "", stripped_body)
    title = re.sub(r"\s+", " ", stripped_body).strip()

    task_id = metadata.get("id") or str(uuid4())

    # Checkbox takes precedence for completed status.
    status = "done" if checked else metadata.get("status", "todo")
    completed_at = metadata.get("completed_at")
    if status == "done" and completed_at is None:
        completed_at = datetime.now()

    return {
        "id": str(task_id),
        "title": title or "Untitled Task",
        "project": metadata.get("project"),
        "tags": list(metadata.get("tags") or []),
        "due_date": metadata.get("due_date"),
        "priority": metadata.get("priority", "medium"),
        "status": status,
        "completed_at": completed_at,
        "created_at": metadata.get("created_at") or datetime.now(),
        "notes": metadata.get("notes"),
    }


def load_tasks() -> list[dict[str, Any]]:
    """Load and parse tasks.md into normalized task dicts."""
    _ensure_store_exists()

    tasks: list[dict[str, Any]] = []
    with open(TASKS_FILE, "r", encoding="utf-8") as handle:
        for line in handle:
            task = _parse_task_line(line.rstrip("\n"))
            if task:
                tasks.append(task)
    return tasks


def save_tasks(tasks: list[dict[str, Any]]) -> None:
    """Write all tasks back to tasks.md atomically."""
    _ensure_store_exists()

    lines = [_HEADER.rstrip("\n")]
    for task in tasks:
        lines.append(_to_task_line(task))

    content = "\n".join(lines).rstrip() + "\n"
    _atomic_write(content)


def add_task(
    title: str,
    project: str | None = None,
    due_date: datetime | str | None = None,
    priority: str = "medium",
    tags: list[str] | None = None,
) -> dict[str, Any]:
    """Create a new task, persist it, and return the created task dict."""
    tasks = load_tasks()

    now = datetime.now()
    parsed_due = due_date if isinstance(due_date, datetime) else _parse_datetime(due_date)
    normalized_priority = str(priority or "medium").lower()
    if normalized_priority not in {"high", "medium", "low"}:
        normalized_priority = "medium"

    task = {
        "id": str(uuid4()),
        "title": (title or "").strip() or "Untitled Task",
        "project": (project or "").strip() or None,
        "tags": [str(tag).strip() for tag in (tags or []) if str(tag).strip()],
        "due_date": parsed_due,
        "priority": normalized_priority,
        "status": "todo",
        "completed_at": None,
        "created_at": now,
        "notes": None,
    }

    tasks.append(task)
    save_tasks(tasks)
    return task


def update_task(task_id: str, **kwargs: Any) -> dict[str, Any] | None:
    """Update a task by id, persist the change, and return updated task."""
    tasks = load_tasks()
    target_id = str(task_id)

    for idx, task in enumerate(tasks):
        if task.get("id") != target_id:
            continue

        updated = dict(task)
        for key, value in kwargs.items():
            if key not in {
                "title",
                "project",
                "tags",
                "due_date",
                "priority",
                "status",
                "completed_at",
                "notes",
            }:
                continue

            if key == "due_date" and isinstance(value, str):
                updated[key] = _parse_datetime(value)
            elif key == "completed_at" and isinstance(value, str):
                updated[key] = _parse_datetime(value)
            elif key == "priority":
                priority = str(value or "medium").lower()
                updated[key] = priority if priority in {"high", "medium", "low"} else "medium"
            elif key == "status":
                status = str(value or "todo").lower()
                updated[key] = status if status in {"todo", "in_progress", "done"} else "todo"
            elif key == "tags":
                updated[key] = [str(tag).strip() for tag in (value or []) if str(tag).strip()]
            elif key in {"title", "project", "notes"}:
                text = str(value).strip() if value is not None else ""
                updated[key] = text or None
            else:
                updated[key] = value

        if updated.get("status") == "done" and not updated.get("completed_at"):
            updated["completed_at"] = datetime.now()
        if updated.get("status") != "done":
            updated["completed_at"] = None

        if not updated.get("title"):
            updated["title"] = task.get("title") or "Untitled Task"

        updated["id"] = target_id
        updated["created_at"] = task.get("created_at") or datetime.now()

        tasks[idx] = updated
        save_tasks(tasks)
        return updated

    return None


def delete_task(task_id: str) -> bool:
    """Delete a task by id and persist changes."""
    tasks = load_tasks()
    target_id = str(task_id)

    filtered = [task for task in tasks if task.get("id") != target_id]
    if len(filtered) == len(tasks):
        return False

    save_tasks(filtered)
    return True


def complete_task(task_id: str) -> dict[str, Any] | None:
    """Mark a task as done and stamp completion time."""
    return update_task(task_id, status="done", completed_at=datetime.now())


def get_tasks(
    status: str | None = None,
    project: str | None = None,
    due_before: datetime | str | None = None,
    priority: str | None = None,
) -> list[dict[str, Any]]:
    """Return tasks filtered by optional status/project/due_before/priority."""
    tasks = load_tasks()

    normalized_due_before = (
        due_before if isinstance(due_before, datetime) else _parse_datetime(due_before)
    )
    normalized_status = status.lower() if isinstance(status, str) else None
    normalized_project = project.strip().lower() if isinstance(project, str) else None
    normalized_priority = priority.lower() if isinstance(priority, str) else None

    filtered: list[dict[str, Any]] = []
    for task in tasks:
        if normalized_status and task.get("status") != normalized_status:
            continue

        if normalized_project:
            task_project = str(task.get("project") or "").strip().lower()
            if task_project != normalized_project:
                continue

        if normalized_due_before:
            due = task.get("due_date")
            if not isinstance(due, datetime) or due > normalized_due_before:
                continue

        if normalized_priority and task.get("priority") != normalized_priority:
            continue

        filtered.append(task)

    return filtered


def get_overdue_tasks() -> list[dict[str, Any]]:
    """Return all tasks with due_date before now and not completed."""
    now = datetime.now()
    tasks = load_tasks()
    return [
        task
        for task in tasks
        if isinstance(task.get("due_date"), datetime)
        and task.get("due_date") < now
        and task.get("status") != "done"
    ]


def get_due_today() -> list[dict[str, Any]]:
    """Return tasks whose due_date falls on today's date."""
    today = datetime.now().date()
    tasks = load_tasks()
    return [
        task
        for task in tasks
        if isinstance(task.get("due_date"), datetime)
        and task.get("due_date").date() == today
    ]
