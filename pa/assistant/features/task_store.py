"""Local markdown task and project storage engine."""

from __future__ import annotations

import os
import json
import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import uuid4

from dateutil import parser as date_parser

DATA_ROOT = Path(__file__).parent.parent.parent / "data"
TASKS_DIR = DATA_ROOT / "tasks"
TASKS_FILE = TASKS_DIR / "tasks.md"
PROJECTS_FILE = TASKS_DIR / "projects.md"
ARCHIVE_FILE = TASKS_DIR / "archive.md"
TIMER_FILE = TASKS_DIR / ".timer.json"

TASKS_HEADER = (
    "<!-- PA local task storage -->\n"
    "<!-- One task per line: - [ ] [id:abcd1234] Title @project #tag due(...) priority(...) tracked(...) created(...) -->\n"
)

PROJECTS_HEADER = (
    "<!-- PA local projects storage -->\n"
    "<!-- Format: ## [id:abcd1234] Project Name | status(active) | color(blue) -->\n"
)

ARCHIVE_HEADER = (
    "<!-- PA archived completed tasks (older than 7 days) -->\n"
)

_TASK_LINE_RE = re.compile(r"^\s*-\s*\[(?P<checked>[ xX])\]\s+\[id:(?P<id>[A-Za-z0-9]{1,64})\]\s+(?P<body>.+?)\s*$")
_TOKEN_RE = re.compile(r"(?P<key>due|priority|tracked|created|completed|status|notes)\((?P<value>[^)]*)\)")
_PROJECT_RE = re.compile(r"@(?P<project>[A-Za-z0-9_.\-]+)")
_TAG_RE = re.compile(r"#(?P<tag>[A-Za-z0-9_.\-]+)")

_PROJECT_HEADER_RE = re.compile(
    r"^##\s+\[id:(?P<id>[A-Za-z0-9]{1,64})\]\s+(?P<name>.+?)\s*\|\s*status\((?P<status>[^)]*)\)\s*\|\s*color\((?P<color>[^)]*)\)\s*$"
)
_CREATED_RE = re.compile(r"^created\((?P<created>[^)]*)\)\s*$")

_VALID_PRIORITY = {"high", "medium", "low"}
_VALID_STATUS = {"todo", "in_progress", "done"}
_VALID_PROJECT_STATUS = {"active", "on_hold", "completed"}


def _now() -> datetime:
    return datetime.now()


def _short_uuid() -> str:
    return uuid4().hex[:8]


def _parse_datetime(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value

    text = str(value).strip()
    if not text:
        return None

    try:
        return date_parser.isoparse(text)
    except Exception:
        try:
            return date_parser.parse(text)
        except Exception:
            return None


def _format_datetime(value: datetime | None) -> str | None:
    if not isinstance(value, datetime):
        return None
    return value.isoformat()


def _normalize_priority(value: Any) -> str:
    normalized = str(value or "medium").strip().lower()
    return normalized if normalized in _VALID_PRIORITY else "medium"


def _normalize_task_status(value: Any) -> str:
    normalized = str(value or "todo").strip().lower()
    return normalized if normalized in _VALID_STATUS else "todo"


def _normalize_project_status(value: Any) -> str:
    normalized = str(value or "active").strip().lower()
    return normalized if normalized in _VALID_PROJECT_STATUS else "active"


def _normalize_tags(value: Any) -> list[str]:
    if value is None:
        return []

    if isinstance(value, str):
        raw = [v.strip() for v in value.split(",")]
    elif isinstance(value, list):
        raw = [str(v).strip() for v in value]
    else:
        raw = [str(value).strip()]

    tags = []
    for item in raw:
        if not item:
            continue
        clean = item.lstrip("#").strip()
        if clean and clean not in tags:
            tags.append(clean)
    return tags


def _normalize_project_name(value: Any) -> str | None:
    text = str(value or "").strip().lstrip("@")
    return text or None


def _atomic_write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    with open(tmp_path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(content)
    os.replace(tmp_path, path)


def _tracked_minutes(task: dict[str, Any] | None) -> int:
    """Read tracked minutes from task using time_tracked/tracked compatibility."""
    if not isinstance(task, dict):
        return 0

    raw_value = task.get("time_tracked", task.get("tracked", 0))
    try:
        return max(0, int(raw_value or 0))
    except Exception:
        return 0


def _read_timer_state() -> dict[str, Any] | None:
    if not TIMER_FILE.exists():
        return None

    try:
        with open(TIMER_FILE, "r", encoding="utf-8") as handle:
            data = json.load(handle)
            if not isinstance(data, dict):
                return None
            return data
    except Exception:
        return None


def _write_timer_state(state: dict[str, Any]) -> None:
    content = json.dumps(state, indent=2, sort_keys=False)
    _atomic_write(TIMER_FILE, content + "\n")


def init_task_store() -> None:
    """Create data/tasks and all markdown files with headers when missing."""
    TASKS_DIR.mkdir(parents=True, exist_ok=True)

    if not TASKS_FILE.exists():
        _atomic_write(TASKS_FILE, TASKS_HEADER)

    if not PROJECTS_FILE.exists():
        _atomic_write(PROJECTS_FILE, PROJECTS_HEADER)

    if not ARCHIVE_FILE.exists():
        _atomic_write(ARCHIVE_FILE, ARCHIVE_HEADER)


def parse_task_line(line: str) -> dict[str, Any] | None:
    """Parse one markdown task line into task dict; return None for non-task lines."""
    text = str(line or "").strip()
    if not text or text.startswith("<!--") or text.startswith("#"):
        return None

    match = _TASK_LINE_RE.match(text)
    if not match:
        return None

    checked = str(match.group("checked") or " ").lower() == "x"
    task_id = str(match.group("id") or "").strip() or _short_uuid()
    body = str(match.group("body") or "").strip()

    project = None
    if project_match := _PROJECT_RE.search(body):
        project = _normalize_project_name(project_match.group("project"))

    tags = [m.group("tag") for m in _TAG_RE.finditer(body) if m.group("tag")]
    tags = _normalize_tags(tags)

    token_values: dict[str, str] = {}
    for token_match in _TOKEN_RE.finditer(body):
        key = str(token_match.group("key") or "").strip().lower()
        value = str(token_match.group("value") or "").strip()
        if key:
            token_values[key] = value

    cleaned = body
    cleaned = _PROJECT_RE.sub("", cleaned)
    cleaned = _TAG_RE.sub("", cleaned)
    cleaned = _TOKEN_RE.sub("", cleaned)
    title = re.sub(r"\s+", " ", cleaned).strip() or "Untitled Task"

    due_date = _parse_datetime(token_values.get("due"))
    created_at = _parse_datetime(token_values.get("created")) or _now()
    completed_at = _parse_datetime(token_values.get("completed"))

    tracked_value = 0
    try:
        tracked_value = max(0, int(token_values.get("tracked", "0") or 0))
    except Exception:
        tracked_value = 0

    status = _normalize_task_status(token_values.get("status"))
    if checked:
        status = "done"
    elif status == "done":
        status = "todo"

    if status == "done" and completed_at is None:
        completed_at = _now()
    if status != "done":
        completed_at = None

    priority = _normalize_priority(token_values.get("priority"))
    notes = token_values.get("notes") or None

    return {
        "id": task_id[:8],
        "title": title,
        "project": project,
        "tags": tags,
        "due_date": due_date,
        "priority": priority,
        "status": status,
        "time_tracked": tracked_value,
        "created_at": created_at,
        "completed_at": completed_at,
        "notes": notes,
    }


def format_task_line(task: dict[str, Any]) -> str:
    """Convert task dict to one markdown task line."""
    task_id = str(task.get("id") or _short_uuid()).strip()[:8]
    title = str(task.get("title") or "Untitled Task").strip() or "Untitled Task"

    status = _normalize_task_status(task.get("status"))
    checked = "x" if status == "done" else " "

    parts = [f"- [{checked}] [id:{task_id}] {title}"]

    if project := _normalize_project_name(task.get("project")):
        parts.append(f"@{project}")

    for tag in _normalize_tags(task.get("tags")):
        parts.append(f"#{tag}")

    if due_text := _format_datetime(_parse_datetime(task.get("due_date"))):
        parts.append(f"due({due_text})")

    parts.append(f"priority({_normalize_priority(task.get('priority'))})")

    tracked = 0
    try:
        tracked = max(0, int(task.get("time_tracked") or 0))
    except Exception:
        tracked = 0
    parts.append(f"tracked({tracked})")

    created_at = _parse_datetime(task.get("created_at")) or _now()
    parts.append(f"created({created_at.isoformat()})")

    if status == "done":
        completed_at = _parse_datetime(task.get("completed_at")) or _now()
        parts.append(f"completed({completed_at.isoformat()})")

    if status == "in_progress":
        parts.append("status(in_progress)")

    notes = task.get("notes")
    if notes:
        safe_notes = str(notes).replace(")", "]")
        parts.append(f"notes({safe_notes})")

    return " ".join(parts)


def load_tasks(include_archive: bool = False) -> list[dict[str, Any]]:
    """Load tasks from tasks.md and optionally archive.md."""
    init_task_store()

    sources = [TASKS_FILE]
    if include_archive:
        sources.append(ARCHIVE_FILE)

    tasks: list[dict[str, Any]] = []
    for source in sources:
        with open(source, "r", encoding="utf-8") as handle:
            for line in handle:
                if task := parse_task_line(line):
                    tasks.append(task)

    return tasks


def _split_active_and_archive(tasks: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    cutoff = _now() - timedelta(days=7)
    active: list[dict[str, Any]] = []
    archive: list[dict[str, Any]] = []

    for raw_task in tasks:
        task = dict(raw_task or {})

        task["id"] = str(task.get("id") or _short_uuid())[:8]
        task["title"] = str(task.get("title") or "Untitled Task").strip() or "Untitled Task"
        task["project"] = _normalize_project_name(task.get("project"))
        task["tags"] = _normalize_tags(task.get("tags"))
        task["due_date"] = _parse_datetime(task.get("due_date"))
        task["priority"] = _normalize_priority(task.get("priority"))
        task["status"] = _normalize_task_status(task.get("status"))

        try:
            task["time_tracked"] = max(0, int(task.get("time_tracked") or 0))
        except Exception:
            task["time_tracked"] = 0

        task["created_at"] = _parse_datetime(task.get("created_at")) or _now()
        task["completed_at"] = _parse_datetime(task.get("completed_at"))
        task["notes"] = (str(task.get("notes")).strip() if task.get("notes") is not None else None) or None

        if task["status"] == "done" and task["completed_at"] is None:
            task["completed_at"] = _now()

        should_archive = (
            task["status"] == "done"
            and isinstance(task["completed_at"], datetime)
            and task["completed_at"] < cutoff
        )

        if should_archive:
            archive.append(task)
        else:
            active.append(task)

    return active, archive


def save_tasks(tasks: list[dict[str, Any]]) -> None:
    """Save active tasks and move old completed tasks to archive atomically."""
    init_task_store()

    current_archive = load_tasks(include_archive=True)
    current_archive_only = {t["id"]: t for t in current_archive if t.get("id") not in {x.get("id") for x in tasks}}

    active_tasks, to_archive = _split_active_and_archive(tasks)
    merged_archive = dict(current_archive_only)
    for task in to_archive:
        merged_archive[str(task.get("id"))] = task

    task_lines = [TASKS_HEADER.rstrip("\n")]
    task_lines.extend(format_task_line(task) for task in active_tasks)
    _atomic_write(TASKS_FILE, "\n".join(task_lines).rstrip() + "\n")

    archive_lines = [ARCHIVE_HEADER.rstrip("\n")]
    archive_lines.extend(format_task_line(task) for task in merged_archive.values())
    _atomic_write(ARCHIVE_FILE, "\n".join(archive_lines).rstrip() + "\n")


def load_projects() -> list[dict[str, Any]]:
    """Parse projects.md and return project dicts."""
    init_task_store()

    with open(PROJECTS_FILE, "r", encoding="utf-8") as handle:
        lines = [line.rstrip("\n") for line in handle]

    projects: list[dict[str, Any]] = []
    idx = 0
    while idx < len(lines):
        line = lines[idx].strip()
        idx += 1

        if not line or line.startswith("<!--"):
            continue

        header_match = _PROJECT_HEADER_RE.match(line)
        if not header_match:
            continue

        project_id = str(header_match.group("id") or "").strip()[:8] or _short_uuid()
        name = str(header_match.group("name") or "").strip() or "Untitled Project"
        status = _normalize_project_status(header_match.group("status"))
        color = str(header_match.group("color") or "blue").strip() or "blue"

        description_lines: list[str] = []
        created_at = _now()

        while idx < len(lines):
            current = lines[idx].rstrip()
            stripped = current.strip()
            if not stripped:
                idx += 1
                if description_lines:
                    break
                continue

            if stripped.startswith("## "):
                break

            if created_match := _CREATED_RE.match(stripped):
                created_at = _parse_datetime(created_match.group("created")) or created_at
                idx += 1
                break

            description_lines.append(current)
            idx += 1

        description = "\n".join(description_lines).strip() or None

        projects.append(
            {
                "id": project_id,
                "name": name,
                "description": description,
                "status": status,
                "color": color,
                "created_at": created_at,
            }
        )

    return projects


def save_projects(projects: list[dict[str, Any]]) -> None:
    """Write projects.md atomically using project markdown block format."""
    init_task_store()

    lines = [PROJECTS_HEADER.rstrip("\n")]

    for raw_project in projects:
        project = dict(raw_project or {})
        project_id = str(project.get("id") or _short_uuid()).strip()[:8]
        name = str(project.get("name") or "Untitled Project").strip() or "Untitled Project"
        description = (str(project.get("description")).strip() if project.get("description") is not None else "")
        status = _normalize_project_status(project.get("status"))
        color = str(project.get("color") or "blue").strip() or "blue"
        created_at = _parse_datetime(project.get("created_at")) or _now()

        lines.append(f"## [id:{project_id}] {name} | status({status}) | color({color})")
        if description:
            lines.append(description)
        lines.append(f"created({created_at.isoformat()})")
        lines.append("")

    _atomic_write(PROJECTS_FILE, "\n".join(lines).rstrip() + "\n")


def _priority_rank(value: Any) -> int:
    priority = _normalize_priority(value)
    return {"high": 0, "medium": 1, "low": 2}.get(priority, 1)


def _task_sort_key(task: dict[str, Any]) -> tuple:
    now = _now()
    due = _parse_datetime(task.get("due_date"))
    status = _normalize_task_status(task.get("status"))
    overdue_rank = 0 if isinstance(due, datetime) and due < now and status != "done" else 1
    due_rank = due or datetime.max
    title_rank = str(task.get("title") or "").lower()
    return (overdue_rank, _priority_rank(task.get("priority")), due_rank, title_rank)


def _resolve_task_candidates(task_id_or_title: str, tasks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    query = str(task_id_or_title or "").strip()
    if not query:
        return []

    # Exact short-ID match first.
    by_id = [task for task in tasks if str(task.get("id") or "").strip() == query]
    if by_id:
        return by_id

    query_lower = query.lower()
    return [
        task
        for task in tasks
        if query_lower in str(task.get("title") or "").lower()
    ]


def add_task(
    title: str,
    project: str | None = None,
    due_date: datetime | str | None = None,
    priority: str = "medium",
    tags: list[str] | None = None,
    notes: str | None = None,
) -> dict[str, Any]:
    """Create and persist a task, returning the task dict."""
    tasks = load_tasks()

    task = {
        "id": _short_uuid(),
        "title": str(title or "").strip() or "Untitled Task",
        "project": _normalize_project_name(project),
        "tags": _normalize_tags(tags),
        "due_date": _parse_datetime(due_date),
        "priority": _normalize_priority(priority),
        "status": "todo",
        "time_tracked": 0,
        "created_at": _now(),
        "completed_at": None,
        "notes": (str(notes).strip() if notes is not None else None) or None,
    }

    tasks.append(task)
    save_tasks(tasks)
    return task


def get_task(task_id_or_title: str) -> dict[str, Any] | list[dict[str, Any]] | None:
    """Find task by exact ID or partial title; return dict, list, or None."""
    tasks = load_tasks()
    matches = _resolve_task_candidates(task_id_or_title, tasks)
    if not matches:
        return None
    if len(matches) == 1:
        return matches[0]
    return sorted(matches, key=_task_sort_key)


def update_task(task_id: str, **kwargs: Any) -> dict[str, Any] | None:
    """Update task by ID and persist; returns updated task when found."""
    target = str(task_id or "").strip()
    if not target:
        return None

    tasks = load_tasks()
    for idx, task in enumerate(tasks):
        if str(task.get("id")) != target:
            continue

        updated = dict(task)

        if "title" in kwargs:
            updated["title"] = str(kwargs.get("title") or "").strip() or updated.get("title") or "Untitled Task"
        if "project" in kwargs:
            updated["project"] = _normalize_project_name(kwargs.get("project"))
        if "tags" in kwargs:
            updated["tags"] = _normalize_tags(kwargs.get("tags"))
        if "due_date" in kwargs:
            updated["due_date"] = _parse_datetime(kwargs.get("due_date"))
        if "priority" in kwargs:
            updated["priority"] = _normalize_priority(kwargs.get("priority"))
        if "status" in kwargs:
            updated["status"] = _normalize_task_status(kwargs.get("status"))
        if "time_tracked" in kwargs:
            try:
                updated["time_tracked"] = max(0, int(kwargs.get("time_tracked") or 0))
            except Exception:
                updated["time_tracked"] = 0
        if "tracked" in kwargs and "time_tracked" not in kwargs:
            try:
                updated["time_tracked"] = max(0, int(kwargs.get("tracked") or 0))
            except Exception:
                updated["time_tracked"] = 0
        if "notes" in kwargs:
            updated["notes"] = (str(kwargs.get("notes")).strip() if kwargs.get("notes") is not None else None) or None

        if "completed_at" in kwargs:
            updated["completed_at"] = _parse_datetime(kwargs.get("completed_at"))

        if updated.get("status") == "done" and not updated.get("completed_at"):
            updated["completed_at"] = _now()
        if updated.get("status") != "done":
            updated["completed_at"] = None

        updated["id"] = str(updated.get("id") or target)[:8]
        updated["created_at"] = _parse_datetime(updated.get("created_at")) or _now()

        tasks[idx] = updated
        save_tasks(tasks)
        return updated

    return None


def complete_task(task_id_or_title: str) -> dict[str, Any] | None:
    """Mark task done by ID or partial title and stamp completion timestamp."""
    result = get_task(task_id_or_title)
    if result is None or isinstance(result, list):
        return None
    return update_task(str(result.get("id") or ""), status="done", completed_at=_now())


def delete_task(task_id_or_title: str) -> bool:
    """Delete task by ID or partial title and persist changes."""
    result = get_task(task_id_or_title)
    if result is None or isinstance(result, list):
        return False

    target = str(result.get("id") or "").strip()
    tasks = load_tasks()
    filtered = [task for task in tasks if str(task.get("id")) != target]
    if len(filtered) == len(tasks):
        return False

    save_tasks(filtered)
    return True


def get_tasks(
    status: str | None = None,
    project: str | None = None,
    priority: str | None = None,
    due_before: datetime | str | None = None,
    tag: str | None = None,
) -> list[dict[str, Any]]:
    """Return filtered tasks sorted by overdue, priority, then due date."""
    tasks = load_tasks()

    normalized_status = _normalize_task_status(status) if status else None
    normalized_project = _normalize_project_name(project)
    normalized_priority = _normalize_priority(priority) if priority else None
    normalized_due_before = _parse_datetime(due_before)
    normalized_tag = str(tag or "").strip().lstrip("#").lower() or None

    filtered: list[dict[str, Any]] = []
    for task in tasks:
        if normalized_status and task.get("status") != normalized_status:
            continue

        if normalized_project:
            if _normalize_project_name(task.get("project")) != normalized_project:
                continue

        if normalized_due_before:
            due = _parse_datetime(task.get("due_date"))
            if not isinstance(due, datetime) or due > normalized_due_before:
                continue

        if normalized_priority and _normalize_priority(task.get("priority")) != normalized_priority:
            continue

        if normalized_tag:
            task_tags = [t.lower() for t in _normalize_tags(task.get("tags"))]
            if normalized_tag not in task_tags:
                continue

        filtered.append(task)

    return sorted(filtered, key=_task_sort_key)


def get_overdue_tasks() -> list[dict[str, Any]]:
    """Return tasks that are due before now and not done."""
    overdue = [
        task
        for task in load_tasks()
        if isinstance(_parse_datetime(task.get("due_date")), datetime)
        and _parse_datetime(task.get("due_date")) < _now()
        and task.get("status") != "done"
    ]
    return sorted(overdue, key=_task_sort_key)


def get_due_today() -> list[dict[str, Any]]:
    """Return tasks with due_date on current local date."""
    today = _now().date()
    result: list[dict[str, Any]] = []
    for task in load_tasks():
        due = _parse_datetime(task.get("due_date"))
        if isinstance(due, datetime) and due.date() == today:
            result.append(task)
    return sorted(result, key=_task_sort_key)


def get_due_this_week() -> list[dict[str, Any]]:
    """Return tasks due in next 7 days (including today), excluding done."""
    now = _now()
    end = now + timedelta(days=7)

    result: list[dict[str, Any]] = []
    for task in load_tasks():
        due = _parse_datetime(task.get("due_date"))
        if not isinstance(due, datetime):
            continue
        if task.get("status") == "done":
            continue
        if now.date() <= due.date() <= end.date():
            result.append(task)

    return sorted(result, key=_task_sort_key)


def search_tasks(query: str) -> list[dict[str, Any]]:
    """Search tasks across title, notes, tags, and project with match_field."""
    needle = str(query or "").strip().lower()
    if not needle:
        return []

    results: list[dict[str, Any]] = []
    for task in load_tasks():
        title = str(task.get("title") or "").lower()
        notes = str(task.get("notes") or "").lower()
        project = str(task.get("project") or "").lower()
        tags = [t.lower() for t in _normalize_tags(task.get("tags"))]

        match_field = None
        if needle in title:
            match_field = "title"
        elif needle in notes:
            match_field = "notes"
        elif any(needle in tag for tag in tags):
            match_field = "tags"
        elif needle in project:
            match_field = "project"

        if not match_field:
            continue

        item = dict(task)
        item["match_field"] = match_field
        results.append(item)

    return sorted(results, key=_task_sort_key)


def add_project(
    name: str,
    description: str | None = None,
    status: str = "active",
    color: str = "blue",
) -> dict[str, Any]:
    """Create a project and persist to projects.md."""
    projects = load_projects()
    project = {
        "id": _short_uuid(),
        "name": str(name or "").strip() or "Untitled Project",
        "description": (str(description).strip() if description is not None else None) or None,
        "status": _normalize_project_status(status),
        "color": str(color or "blue").strip() or "blue",
        "created_at": _now(),
    }
    projects.append(project)
    save_projects(projects)
    return project


def get_projects(status: str | None = None) -> list[dict[str, Any]]:
    """Return projects, optionally filtered by project status."""
    projects = load_projects()
    if not status:
        return projects

    normalized = _normalize_project_status(status)
    return [p for p in projects if _normalize_project_status(p.get("status")) == normalized]


def get_project_tasks(project_name: str) -> list[dict[str, Any]]:
    """Return tasks where project name partially matches (case-insensitive)."""
    needle = str(project_name or "").strip().lower()
    if not needle:
        return []

    result = [
        task
        for task in load_tasks()
        if needle in str(task.get("project") or "").lower()
    ]
    return sorted(result, key=_task_sort_key)


def archive_old_tasks() -> int:
    """Move completed tasks older than 7 days from tasks.md to archive.md."""
    active_tasks = load_tasks()
    cutoff = _now() - timedelta(days=7)

    archive_count = 0
    for task in active_tasks:
        if task.get("status") != "done":
            continue
        completed_at = _parse_datetime(task.get("completed_at"))
        if isinstance(completed_at, datetime) and completed_at < cutoff:
            archive_count += 1

    save_tasks(active_tasks)
    return archive_count


def start_timer(task_id_or_title: str) -> dict[str, Any] | None:
    """Start a single active timer for a task, optionally switching from current timer."""
    result = get_task(task_id_or_title)
    if result is None or isinstance(result, list):
        return None

    task_id = str(result.get("id") or "").strip()
    task_title = str(result.get("title") or "Untitled Task")
    if not task_id:
        return None

    active = _read_timer_state()
    if active:
        active_task_id = str(active.get("task_id") or "").strip()
        if active_task_id == task_id:
            return get_active_timer()

        current_title = str(active.get("task_title") or active_task_id or "current task")
        answer = input(f"Timer already running for '{current_title}'. Switch to '{task_title}'? (y/n): ").strip().lower()
        if answer not in {"y", "yes"}:
            return None
        stop_timer()

    started_at = _now()
    state = {
        "task_id": task_id,
        "task_title": task_title,
        "started_at": started_at.isoformat(),
        "session_minutes_so_far": 0,
    }
    _write_timer_state(state)

    return {
        "task_id": task_id,
        "task_title": task_title,
        "started_at": state["started_at"],
    }


def stop_timer() -> dict[str, Any] | None:
    """Stop active timer, add elapsed minutes to task tracked time, and clear timer state."""
    state = _read_timer_state()
    if not state:
        return None

    task_id = str(state.get("task_id") or "").strip()
    task_title = str(state.get("task_title") or "Untitled Task")
    started_at = _parse_datetime(state.get("started_at")) or _now()

    try:
        session_minutes_so_far = max(0, int(state.get("session_minutes_so_far") or 0))
    except Exception:
        session_minutes_so_far = 0

    elapsed_seconds = max(0.0, (_now() - started_at).total_seconds())
    elapsed_minutes = max(1, int((elapsed_seconds + 59) // 60))
    elapsed_total = session_minutes_so_far + elapsed_minutes

    total_tracked = elapsed_total
    if task_id:
        task_result = get_task(task_id)
        if isinstance(task_result, dict):
            existing = _tracked_minutes(task_result)
            total_tracked = existing + elapsed_total
            updated = update_task(task_id, time_tracked=total_tracked)
            if isinstance(updated, dict):
                task_title = str(updated.get("title") or task_title)
                total_tracked = _tracked_minutes(updated)

    if TIMER_FILE.exists():
        os.remove(TIMER_FILE)

    return {
        "task_id": task_id,
        "task_title": task_title,
        "elapsed_minutes": elapsed_total,
        "total_tracked": total_tracked,
    }


def get_active_timer() -> dict[str, Any] | None:
    """Return active timer state with computed elapsed minutes, if any."""
    state = _read_timer_state()
    if not state:
        return None

    started_at = _parse_datetime(state.get("started_at"))
    if not isinstance(started_at, datetime):
        return None

    try:
        session_minutes_so_far = max(0, int(state.get("session_minutes_so_far") or 0))
    except Exception:
        session_minutes_so_far = 0

    elapsed_seconds = max(0.0, (_now() - started_at).total_seconds())
    elapsed_minutes = max(1, int((elapsed_seconds + 59) // 60))

    return {
        "task_id": str(state.get("task_id") or "").strip(),
        "task_title": str(state.get("task_title") or "Untitled Task"),
        "started_at": started_at.isoformat(),
        "elapsed_minutes": session_minutes_so_far + elapsed_minutes,
    }


def get_time_stats(days: int = 7) -> dict[str, Any]:
    """Return aggregate tracked-time stats from active+archived tasks."""
    days_analyzed = max(1, int(days or 7))
    window_start = _now() - timedelta(days=days_analyzed)

    all_tasks = load_tasks(include_archive=True)
    included: list[dict[str, Any]] = []
    for task in all_tasks:
        created_at = _parse_datetime(task.get("created_at"))
        completed_at = _parse_datetime(task.get("completed_at"))
        anchor = completed_at or created_at
        if isinstance(anchor, datetime) and anchor < window_start:
            continue
        included.append(task)

    total_minutes = 0
    by_project: dict[str, int] = {}
    by_priority: dict[str, int] = {"high": 0, "medium": 0, "low": 0}
    most_title = None
    most_minutes = 0

    for task in included:
        tracked = _tracked_minutes(task)
        total_minutes += tracked

        project_name = str(task.get("project") or "No Project").strip() or "No Project"
        by_project[project_name] = int(by_project.get(project_name, 0)) + tracked

        priority = _normalize_priority(task.get("priority"))
        by_priority[priority] = int(by_priority.get(priority, 0)) + tracked

        if tracked > most_minutes:
            most_minutes = tracked
            most_title = str(task.get("title") or "Untitled Task")

    return {
        "total_minutes": int(total_minutes),
        "total_hours": round(total_minutes / 60.0, 2),
        "by_project": by_project,
        "by_priority": by_priority,
        "most_tracked_task": {
            "title": most_title,
            "minutes": int(most_minutes),
        },
        "avg_minutes_per_day": round(total_minutes / float(days_analyzed), 2),
        "days_analyzed": days_analyzed,
    }


def format_duration(minutes: int) -> str:
    """Return human-readable duration (e.g., 45m, 1h 30m, 2h)."""
    total = max(0, int(minutes or 0))
    hours = total // 60
    mins = total % 60

    if hours <= 0:
        return f"{mins}m"
    if mins <= 0:
        return f"{hours}h"
    return f"{hours}h {mins}m"


def get_task_time_log(task_id: str) -> dict[str, Any] | None:
    """Return task-level time context including weekly percentage share."""
    result = get_task(task_id)
    if not isinstance(result, dict):
        return None

    tracked = _tracked_minutes(result)
    weekly_total = int(get_time_stats(days=7).get("total_minutes") or 0)
    pct = round((tracked / weekly_total) * 100.0, 2) if weekly_total > 0 else 0.0

    return {
        "task": result,
        "tracked_minutes": tracked,
        "tracked_formatted": format_duration(tracked),
        "pct_of_week_total": pct,
    }
