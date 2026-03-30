"""Notion Integration Module."""

from datetime import datetime

from rich.console import Console
from rich.panel import Panel

from assistant.utils.display import get_config

console = Console()

try:
    from notion_client import Client
    from notion_client.errors import APIResponseError, HTTPResponseError
except Exception:
    Client = None

    class APIResponseError(Exception):
        """Fallback placeholder when notion-client is unavailable."""

    class HTTPResponseError(Exception):
        """Fallback placeholder when notion-client is unavailable."""


NOTION_AVAILABLE = False
_NOTION_CLIENT = None
_PROJECT_NAME_CACHE = {}


def _print_notion_warning(message: str) -> None:
    """Print a rich-formatted non-fatal Notion warning."""
    console.print(f"[bold yellow]Notion warning:[/bold yellow] {message}")


def _print_notion_setup_guide():
    """Print a setup guide when Notion API key is missing or placeholder."""
    guide = (
        "[bold cyan]Setup Instructions:[/bold cyan]\n"
        "1. Go to [link=https://www.notion.so/my-integrations]notion.so/my-integrations[/link]\n"
        "2. Create a new integration, then copy the secret token\n"
        "3. Add token to [bold]config.yaml[/bold] under [bold]notion.api_key[/bold]\n"
        "4. Share your Notion databases with the integration"
    )
    console.print(Panel(guide, title="Notion API Setup Required", border_style="yellow"))


def _get_notion_config() -> dict:
    """Return the notion config block from config.yaml."""
    config = get_config()
    notion_cfg = config.get("notion", {})
    if isinstance(notion_cfg, dict):
        return notion_cfg
    return {}


def _is_missing_or_placeholder(api_key: str) -> bool:
    """Return True when Notion key is unset or looks like placeholder text."""
    if not api_key:
        return True

    lowered = str(api_key).strip().lower()
    if not lowered:
        return True

    placeholder_markers = [
        "your_notion_integration_token",
        "your_database_id",
        "placeholder",
        "replace_me",
        "changeme",
    ]
    return any(marker in lowered for marker in placeholder_markers)


def _parse_datetime(value):
    """Parse datetime values from Notion/date strings into datetime."""
    if value is None:
        return None

    if isinstance(value, datetime):
        return value

    text = str(value).strip()
    if not text:
        return None

    try:
        if len(text) == 10:
            return datetime.fromisoformat(text)
        return datetime.fromisoformat(text.replace("Z", "+00:00"))
    except Exception:
        return None


def _to_notion_date(value):
    """Convert datetime/string input to Notion date payload."""
    parsed = _parse_datetime(value)
    if not parsed:
        return None

    if (
        parsed.hour == 0
        and parsed.minute == 0
        and parsed.second == 0
        and parsed.microsecond == 0
        and parsed.tzinfo is None
    ):
        return parsed.date().isoformat()
    return parsed.isoformat()


def _status_to_notion(status: str) -> str:
    """Map standard task status to Notion select label."""
    mapping = {
        "todo": "To Do",
        "in_progress": "In Progress",
        "done": "Done",
    }
    return mapping.get(str(status or "todo").lower(), "To Do")


def _status_from_notion(status_name: str) -> str:
    """Map Notion status label to standard task status."""
    lowered = str(status_name or "").strip().lower()
    if lowered == "in progress":
        return "in_progress"
    if lowered == "done":
        return "done"
    return "todo"


def _priority_to_notion(priority: str) -> str:
    """Map standard priority to Notion select label."""
    mapping = {"high": "High", "medium": "Medium", "low": "Low"}
    return mapping.get(str(priority or "medium").lower(), "Medium")


def _priority_from_notion(priority_name: str) -> str:
    """Map Notion priority select label to standard priority."""
    lowered = str(priority_name or "").strip().lower()
    if lowered in {"high", "medium", "low"}:
        return lowered
    return "medium"


def _get_notion_database_id(key_name: str):
    """Fetch database id from config and validate placeholders."""
    notion_cfg = _get_notion_config()
    database_id = str(notion_cfg.get(key_name, "") or "").strip()
    if _is_missing_or_placeholder(database_id):
        _print_notion_warning(f"Missing Notion config value: notion.{key_name}")
        return None
    return database_id


def _extract_title_from_property(page: dict):
    """Extract title text from Name property or first title property found."""
    properties = page.get("properties", {}) or {}

    name_prop = properties.get("Name")
    if isinstance(name_prop, dict) and name_prop.get("type") == "title":
        title_parts = name_prop.get("title", [])
        return "".join(part.get("plain_text", "") for part in title_parts).strip()

    for prop in properties.values():
        if isinstance(prop, dict) and prop.get("type") == "title":
            title_parts = prop.get("title", [])
            return "".join(part.get("plain_text", "") for part in title_parts).strip()

    return ""


def _extract_notes(page: dict):
    """Extract plain text from Notes rich_text property."""
    properties = page.get("properties", {}) or {}
    notes_prop = properties.get("Notes", {}) or {}
    if notes_prop.get("type") != "rich_text":
        return None

    rich_text = notes_prop.get("rich_text", [])
    text = "".join(part.get("plain_text", "") for part in rich_text).strip()
    return text or None


def _resolve_project_name(client, project_page_id: str):
    """Resolve project page id to project name with a lightweight in-memory cache."""
    if not project_page_id:
        return None

    cached = _PROJECT_NAME_CACHE.get(project_page_id)
    if cached:
        return cached

    if not client:
        return project_page_id

    try:
        project_page = client.pages.retrieve(page_id=project_page_id)
        project_name = _extract_title_from_property(project_page) or project_page_id
        _PROJECT_NAME_CACHE[project_page_id] = project_name
        return project_name
    except APIResponseError as exc:
        _print_notion_warning(f"Notion API error while resolving project name: {exc}")
        return project_page_id
    except Exception:
        return project_page_id


def _extract_project(page: dict, client=None):
    """Extract project from Project relation/select property."""
    properties = page.get("properties", {}) or {}
    project_prop = properties.get("Project", {}) or {}
    prop_type = project_prop.get("type")

    if prop_type == "select":
        selected = project_prop.get("select")
        if isinstance(selected, dict):
            return selected.get("name")
        return None

    if prop_type == "relation":
        relation = project_prop.get("relation", [])
        if relation:
            return _resolve_project_name(client, relation[0].get("id"))
        return None

    return None


def _task_from_notion_page(page: dict, client=None):
    """Map a Notion page into standard task dict shape."""
    properties = page.get("properties", {}) or {}

    status_prop = properties.get("Status", {}) or {}
    status_name = ((status_prop.get("select") or {}).get("name") if status_prop else None)
    status = _status_from_notion(status_name)

    priority_prop = properties.get("Priority", {}) or {}
    priority_name = ((priority_prop.get("select") or {}).get("name") if priority_prop else None)
    priority = _priority_from_notion(priority_name)

    due_prop = properties.get("Due Date", {}) or {}
    due_raw = ((due_prop.get("date") or {}).get("start") if due_prop else None)
    due_date = _parse_datetime(due_raw)

    tags_prop = properties.get("Tags", {}) or {}
    tags = []
    for entry in tags_prop.get("multi_select", []) if tags_prop.get("type") == "multi_select" else []:
        name = entry.get("name")
        if name:
            tags.append(name)

    notes = _extract_notes(page)
    completed_at = None
    if notes:
        for line in notes.splitlines():
            marker = "Completed:"
            if line.strip().startswith(marker):
                completed_at = _parse_datetime(line.split(marker, 1)[1].strip())
                break

    created_at = _parse_datetime(page.get("created_time")) or datetime.now()

    return {
        "id": page.get("id"),
        "title": _extract_title_from_property(page) or "Untitled Task",
        "project": _extract_project(page, client=client),
        "tags": tags,
        "due_date": due_date,
        "priority": priority,
        "status": status,
        "completed_at": completed_at,
        "created_at": created_at,
        "notes": notes,
    }


def _get_tasks_project_type(client):
    """Return Project property type from tasks database schema."""
    tasks_db_id = _get_notion_database_id("tasks_database_id")
    if not tasks_db_id:
        return None

    db = get_database(tasks_db_id)
    if not db:
        return None

    project_prop = (db.get("properties", {}) or {}).get("Project", {}) or {}
    return project_prop.get("type")


def _append_paged_query_results(client, database_id, payload):
    """Query Notion database and return all pages across pagination."""
    pages = []
    query_payload = dict(payload)
    while True:
        response = client.databases.query(database_id=database_id, **query_payload)
        pages.extend(response.get("results", []))
        if not response.get("has_more"):
            break
        query_payload["start_cursor"] = response.get("next_cursor")
    return pages


def get_notion_client():
    """Return authenticated Notion client, or None when unavailable."""
    global NOTION_AVAILABLE, _NOTION_CLIENT

    if Client is None:
        console.print(
            "[bold yellow]Notion integration unavailable:[/bold yellow] notion-client not installed."
        )
        return None

    if _NOTION_CLIENT is not None:
        return _NOTION_CLIENT

    notion_cfg = _get_notion_config()
    api_key = notion_cfg.get("api_key", "")

    if _is_missing_or_placeholder(api_key):
        _print_notion_setup_guide()
        return None

    try:
        _NOTION_CLIENT = Client(auth=api_key)
        return _NOTION_CLIENT
    except APIResponseError as exc:
        console.print(f"[bold red]Notion API error:[/bold red] {exc}")
        _NOTION_CLIENT = None
    except HTTPResponseError as exc:
        console.print(f"[bold red]Notion connection error:[/bold red] {exc}")
        _NOTION_CLIENT = None
    except Exception as exc:
        console.print(f"[bold yellow]Notion warning:[/bold yellow] {exc}")
        NOTION_AVAILABLE = False
        _NOTION_CLIENT = None

    return None


def check_notion_connection() -> bool:
    """Return True if Notion API is reachable with current credentials."""
    global NOTION_AVAILABLE, _NOTION_CLIENT

    client = get_notion_client()
    if not client:
        NOTION_AVAILABLE = False
        return False

    try:
        # Lightweight sanity check: requires auth and network.
        client.users.list(page_size=1)
        NOTION_AVAILABLE = True
        return True
    except Exception:
        # Silent by design for startup validation.
        NOTION_AVAILABLE = False
        _NOTION_CLIENT = None
        return False


def get_database(database_id):
    """Return Notion database metadata as dict, or None on failure."""
    global NOTION_AVAILABLE, _NOTION_CLIENT

    if not NOTION_AVAILABLE:
        return None

    if not database_id:
        console.print("[bold yellow]Notion warning:[/bold yellow] database_id is missing.")
        return None

    client = get_notion_client()
    if not client:
        NOTION_AVAILABLE = False
        return None

    try:
        return client.databases.retrieve(database_id=database_id)
    except APIResponseError as exc:
        console.print(f"[bold red]Notion API error while retrieving database:[/bold red] {exc}")
    except HTTPResponseError as exc:
        console.print(f"[bold red]Notion connection error:[/bold red] {exc}")
        NOTION_AVAILABLE = False
        _NOTION_CLIENT = None
    except Exception as exc:
        console.print(f"[bold yellow]Notion warning:[/bold yellow] {exc}")
        NOTION_AVAILABLE = False
        _NOTION_CLIENT = None

    return None


def get_tasks(status=None, project=None, due_before=None, priority=None):
    """Query tasks database and return normalized task dicts."""
    if not NOTION_AVAILABLE:
        return []

    client = get_notion_client()
    tasks_db_id = _get_notion_database_id("tasks_database_id")
    if not client or not tasks_db_id:
        return []

    filters = []
    if status:
        filters.append({"property": "Status", "select": {"equals": _status_to_notion(status)}})
    if priority:
        filters.append({"property": "Priority", "select": {"equals": _priority_to_notion(priority)}})

    due_before_value = _to_notion_date(due_before)
    if due_before_value:
        filters.append({"property": "Due Date", "date": {"before": due_before_value}})

    project_type = _get_tasks_project_type(client)
    if project and project_type == "select":
        filters.append({"property": "Project", "select": {"equals": str(project)}})

    payload = {}
    if len(filters) == 1:
        payload["filter"] = filters[0]
    elif len(filters) > 1:
        payload["filter"] = {"and": filters}

    try:
        pages = _append_paged_query_results(client, tasks_db_id, payload)
        tasks = [_task_from_notion_page(page, client=client) for page in pages]

        # Apply local filtering for relation-based project matching.
        if project:
            normalized_project = str(project).strip().lower()
            tasks = [
                task
                for task in tasks
                if str(task.get("project") or "").strip().lower() == normalized_project
            ]

        return tasks
    except APIResponseError as exc:
        _print_notion_warning(f"Notion API error while querying tasks: {exc}")
        return []
    except HTTPResponseError as exc:
        _print_notion_warning(f"Notion connection error while querying tasks: {exc}")
        return []
    except Exception as exc:
        _print_notion_warning(f"Unexpected Notion error while querying tasks: {exc}")
        return []


def create_task(
    title,
    project=None,
    due_date=None,
    priority="medium",
    tags=None,
    notes=None,
):
    """Create a Notion task page and return normalized task dict."""
    if not NOTION_AVAILABLE:
        return None

    client = get_notion_client()
    tasks_db_id = _get_notion_database_id("tasks_database_id")
    if not client or not tasks_db_id:
        return None

    project_type = _get_tasks_project_type(client)

    properties = {
        "Name": {"title": [{"text": {"content": str(title or "Untitled Task")}}]},
        "Status": {"select": {"name": "To Do"}},
        "Priority": {"select": {"name": _priority_to_notion(priority)}},
    }

    due_value = _to_notion_date(due_date)
    if due_value:
        properties["Due Date"] = {"date": {"start": due_value}}

    if project:
        if project_type == "relation":
            properties["Project"] = {"relation": [{"id": str(project)}]}
        else:
            properties["Project"] = {"select": {"name": str(project)}}

    tag_entries = [{"name": str(tag)} for tag in (tags or []) if str(tag).strip()]
    if tag_entries:
        properties["Tags"] = {"multi_select": tag_entries}

    if notes:
        properties["Notes"] = {
            "rich_text": [{"type": "text", "text": {"content": str(notes)}}]
        }

    try:
        page = client.pages.create(parent={"database_id": tasks_db_id}, properties=properties)
        return _task_from_notion_page(page, client=client)
    except APIResponseError as exc:
        _print_notion_warning(f"Notion API error while creating task: {exc}")
        return None
    except HTTPResponseError as exc:
        _print_notion_warning(f"Notion connection error while creating task: {exc}")
        return None
    except Exception as exc:
        _print_notion_warning(f"Unexpected Notion error while creating task: {exc}")
        return None


def update_task(notion_page_id, **kwargs):
    """Patch a Notion task page and return normalized task dict."""
    if not NOTION_AVAILABLE:
        return None

    client = get_notion_client()
    if not client:
        return None

    project_type = _get_tasks_project_type(client)
    properties = {}

    if "title" in kwargs:
        properties["Name"] = {
            "title": [{"text": {"content": str(kwargs.get("title") or "Untitled Task")}}]
        }

    if "status" in kwargs:
        properties["Status"] = {"select": {"name": _status_to_notion(kwargs.get("status"))}}

    if "priority" in kwargs:
        properties["Priority"] = {"select": {"name": _priority_to_notion(kwargs.get("priority"))}}

    if "due_date" in kwargs:
        due_value = _to_notion_date(kwargs.get("due_date"))
        properties["Due Date"] = {"date": {"start": due_value}} if due_value else {"date": None}

    if "project" in kwargs:
        project = kwargs.get("project")
        if not project:
            if project_type == "relation":
                properties["Project"] = {"relation": []}
            else:
                properties["Project"] = {"select": None}
        elif project_type == "relation":
            properties["Project"] = {"relation": [{"id": str(project)}]}
        else:
            properties["Project"] = {"select": {"name": str(project)}}

    if "tags" in kwargs:
        tag_entries = [{"name": str(tag)} for tag in (kwargs.get("tags") or []) if str(tag).strip()]
        properties["Tags"] = {"multi_select": tag_entries}

    if "notes" in kwargs:
        notes_text = kwargs.get("notes")
        if notes_text:
            properties["Notes"] = {
                "rich_text": [{"type": "text", "text": {"content": str(notes_text)}}]
            }
        else:
            properties["Notes"] = {"rich_text": []}

    try:
        page = client.pages.update(page_id=notion_page_id, properties=properties)
        return _task_from_notion_page(page, client=client)
    except APIResponseError as exc:
        _print_notion_warning(f"Notion API error while updating task: {exc}")
        return None
    except HTTPResponseError as exc:
        _print_notion_warning(f"Notion connection error while updating task: {exc}")
        return None
    except Exception as exc:
        _print_notion_warning(f"Unexpected Notion error while updating task: {exc}")
        return None


def complete_task(notion_page_id):
    """Mark task as Done and stamp completion time into Notes."""
    if not NOTION_AVAILABLE:
        return None

    client = get_notion_client()
    if not client:
        return None

    try:
        page = client.pages.retrieve(page_id=notion_page_id)
        existing_notes = _extract_notes(page) or ""
        completed_stamp = f"Completed: {datetime.now().isoformat()}"
        merged_notes = f"{existing_notes}\n{completed_stamp}".strip()

        updated = client.pages.update(
            page_id=notion_page_id,
            properties={
                "Status": {"select": {"name": "Done"}},
                "Notes": {
                    "rich_text": [{"type": "text", "text": {"content": merged_notes}}]
                },
            },
        )
        return _task_from_notion_page(updated, client=client)
    except APIResponseError as exc:
        _print_notion_warning(f"Notion API error while completing task: {exc}")
        return None
    except HTTPResponseError as exc:
        _print_notion_warning(f"Notion connection error while completing task: {exc}")
        return None
    except Exception as exc:
        _print_notion_warning(f"Unexpected Notion error while completing task: {exc}")
        return None


def delete_task(notion_page_id):
    """Soft-delete a Notion task by archiving its page."""
    if not NOTION_AVAILABLE:
        return None

    client = get_notion_client()
    if not client:
        return None

    try:
        client.pages.update(page_id=notion_page_id, archived=True)
        return True
    except APIResponseError as exc:
        _print_notion_warning(f"Notion API error while deleting task: {exc}")
        return None
    except HTTPResponseError as exc:
        _print_notion_warning(f"Notion connection error while deleting task: {exc}")
        return None
    except Exception as exc:
        _print_notion_warning(f"Unexpected Notion error while deleting task: {exc}")
        return None


def get_projects():
    """Query projects database and return lightweight project summaries."""
    if not NOTION_AVAILABLE:
        return []

    client = get_notion_client()
    projects_db_id = _get_notion_database_id("projects_database_id")
    if not client or not projects_db_id:
        return []

    try:
        pages = _append_paged_query_results(client, projects_db_id, {})
        projects = []
        for page in pages:
            properties = page.get("properties", {}) or {}

            status_prop = properties.get("Status", {}) or {}
            status_name = ((status_prop.get("select") or {}).get("name") if status_prop else None)

            due_prop = properties.get("Due Date", {}) or {}
            due_raw = ((due_prop.get("date") or {}).get("start") if due_prop else None)

            task_count = 0
            relation_tasks = properties.get("Tasks", {}) or {}
            if relation_tasks.get("type") == "relation":
                task_count = len(relation_tasks.get("relation", []) or [])
            elif (properties.get("Task Count", {}) or {}).get("type") == "number":
                task_count = int((properties.get("Task Count") or {}).get("number") or 0)

            projects.append(
                {
                    "id": page.get("id"),
                    "name": _extract_title_from_property(page) or "Untitled Project",
                    "status": status_name,
                    "task_count": task_count,
                    "due_date": _parse_datetime(due_raw),
                }
            )

        return projects
    except APIResponseError as exc:
        _print_notion_warning(f"Notion API error while querying projects: {exc}")
        return []
    except HTTPResponseError as exc:
        _print_notion_warning(f"Notion connection error while querying projects: {exc}")
        return []
    except Exception as exc:
        _print_notion_warning(f"Unexpected Notion error while querying projects: {exc}")
        return []


def get_project_tasks(project_name):
    """Return all tasks for a given project name."""
    if not NOTION_AVAILABLE:
        return []
    return get_tasks(project=project_name)


def get_overdue_tasks():
    """Return tasks where due date is before now and status is not done."""
    if not NOTION_AVAILABLE:
        return []

    now = datetime.now()
    tasks = get_tasks()
    return [
        task
        for task in tasks
        if isinstance(task.get("due_date"), datetime)
        and task.get("due_date") < now
        and task.get("status") != "done"
    ]


def get_due_today():
    """Return tasks where due date is today."""
    if not NOTION_AVAILABLE:
        return []

    today = datetime.now().date()
    tasks = get_tasks()
    return [
        task
        for task in tasks
        if isinstance(task.get("due_date"), datetime)
        and task.get("due_date").date() == today
    ]


# Only mark availability True when startup connection check succeeds.
NOTION_AVAILABLE = check_notion_connection()
