"""Goal tracking system with milestones and progress updates."""

import json
from datetime import date, datetime

from rich.console import Console

from assistant.core.memory import get_connection
from assistant.core.orchestrator import client as groq_client, model as groq_model

console = Console()

VALID_STATUSES = {"active", "completed", "paused", "abandoned"}


def _coerce_goal_id(goal_id):
    try:
        return int(goal_id)
    except Exception:
        return None


def _coerce_progress(progress):
    try:
        value = int(progress)
    except Exception:
        value = 0
    return max(0, min(100, value))


def _parse_date(value):
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    if not text:
        return None
    try:
        return datetime.strptime(text, "%Y-%m-%d").date()
    except Exception:
        return None


def _milestone_row_to_dict(row):
    return {
        "id": int(row[0]),
        "goal_id": int(row[1]),
        "title": row[2],
        "due_date": row[3],
        "completed": bool(row[4]),
        "completed_at": row[5],
        "created_at": row[6],
    }


def _update_row_to_dict(row):
    return {
        "id": int(row[0]),
        "goal_id": int(row[1]),
        "update_text": row[2],
        "progress_at_update": row[3],
        "logged_at": row[4],
    }


def _get_goal_milestones(goal_id):
    try:
        conn = get_connection()
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT id, goal_id, title, due_date, completed, completed_at, created_at
                    FROM milestones
                    WHERE goal_id = %s
                    ORDER BY COALESCE(due_date, CURRENT_DATE + INTERVAL '100 years') ASC, created_at ASC
                    """,
                    (int(goal_id),),
                )
                return [_milestone_row_to_dict(row) for row in cur.fetchall()]
    except Exception as e:
        console.print(f"[bold red]Goal milestones fetch failed:[/bold red] {e}")
        return []


def _get_goal_updates(goal_id, limit=50):
    try:
        limit = max(1, int(limit or 50))
        conn = get_connection()
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT id, goal_id, update_text, progress_at_update, logged_at
                    FROM goal_updates
                    WHERE goal_id = %s
                    ORDER BY logged_at DESC
                    LIMIT %s
                    """,
                    (int(goal_id), limit),
                )
                return [_update_row_to_dict(row) for row in cur.fetchall()]
    except Exception as e:
        console.print(f"[bold red]Goal updates fetch failed:[/bold red] {e}")
        return []


def _is_goal_on_track(goal_dict, milestones):
    status = str(goal_dict.get("status") or "active").lower()
    if status == "completed" or int(goal_dict.get("progress") or 0) >= 100:
        return True
    if status in {"paused", "abandoned"}:
        return False

    today = date.today()

    if overdue_open := [
        m for m in milestones
        if m.get("due_date") is not None and m.get("due_date") < today and not m.get("completed")
    ]:
        return False

    target_date = goal_dict.get("target_date")
    created_at = goal_dict.get("created_at")
    progress = int(goal_dict.get("progress") or 0)

    if target_date is None:
        return True

    if target_date < today:
        return progress >= 100

    if not created_at:
        return True

    created_date = created_at.date() if isinstance(created_at, datetime) else created_at
    total_days = (target_date - created_date).days
    elapsed_days = (today - created_date).days

    if total_days <= 0:
        return progress >= 90

    expected_progress = int((max(0, min(elapsed_days, total_days)) / total_days) * 100)
    # Allow a small lag to avoid over-flipping to off-track.
    return progress >= max(0, expected_progress - 15)


def _goal_row_to_dict(row, include_children=True):
    goal = {
        "id": int(row[0]),
        "title": row[1],
        "description": row[2],
        "category": row[3],
        "target_date": row[4],
        "status": row[5] if row[5] in VALID_STATUSES else "active",
        "progress": _coerce_progress(row[6]),
        "created_at": row[7],
        "updated_at": row[8],
        "milestones": [],
        "updates": [],
        "days_remaining": None,
        "on_track": True,
    }

    if goal["target_date"] is not None:
        goal["days_remaining"] = (goal["target_date"] - date.today()).days

    if include_children:
        goal["milestones"] = _get_goal_milestones(goal["id"])
        goal["updates"] = _get_goal_updates(goal["id"])
        goal["on_track"] = _is_goal_on_track(goal, goal["milestones"])

    return goal


def create_goal(title, description=None, category=None, target_date=None):
    """Create a goal and return goal dict."""
    goal_title = str(title or "").strip()
    if not goal_title:
        return None

    parsed_target_date = _parse_date(target_date)

    try:
        conn = get_connection()
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO goals (title, description, category, target_date, status, progress)
                    VALUES (%s, %s, %s, %s, 'active', 0)
                    RETURNING id, title, description, category, target_date, status, progress, created_at, updated_at
                    """,
                    (goal_title, description, category, parsed_target_date),
                )
                row = cur.fetchone()
                return _goal_row_to_dict(row) if row else None
    except Exception as e:
        console.print(f"[bold red]Goal create failed:[/bold red] {e}")
        return None


def add_milestone(goal_id, title, due_date=None):
    """Add a milestone to a goal and return milestone dict."""
    goal_id_int = _coerce_goal_id(goal_id)
    milestone_title = str(title or "").strip()
    if goal_id_int is None or not milestone_title:
        return None

    parsed_due_date = _parse_date(due_date)

    try:
        conn = get_connection()
        with conn:
            with conn.cursor() as cur:
                cur.execute("SELECT id FROM goals WHERE id = %s", (goal_id_int,))
                if not cur.fetchone():
                    return None

                cur.execute(
                    """
                    INSERT INTO milestones (goal_id, title, due_date)
                    VALUES (%s, %s, %s)
                    RETURNING id, goal_id, title, due_date, completed, completed_at, created_at
                    """,
                    (goal_id_int, milestone_title, parsed_due_date),
                )
                return _milestone_row_to_dict(cur.fetchone())
    except Exception as e:
        console.print(f"[bold red]Add milestone failed:[/bold red] {e}")
        return None


def update_progress(goal_id, progress: int, update_text=None):
    """Set goal progress and log update; complete goal automatically at 100%."""
    goal_id_int = _coerce_goal_id(goal_id)
    if goal_id_int is None:
        return None

    progress_value = _coerce_progress(progress)
    status_value = "completed" if progress_value >= 100 else None
    note = (str(update_text).strip() if update_text is not None else "") or f"Progress updated to {progress_value}%."

    try:
        conn = get_connection()
        with conn:
            with conn.cursor() as cur:
                if status_value is not None:
                    cur.execute(
                        """
                        UPDATE goals
                        SET progress = %s,
                            status = %s,
                            updated_at = NOW()
                        WHERE id = %s
                        RETURNING id
                        """,
                        (progress_value, status_value, goal_id_int),
                    )
                else:
                    cur.execute(
                        """
                        UPDATE goals
                        SET progress = %s,
                            updated_at = NOW()
                        WHERE id = %s
                        RETURNING id
                        """,
                        (progress_value, goal_id_int),
                    )

                if not (updated := cur.fetchone()):
                    return None

                cur.execute(
                    """
                    INSERT INTO goal_updates (goal_id, update_text, progress_at_update)
                    VALUES (%s, %s, %s)
                    """,
                    (goal_id_int, note, progress_value),
                )

        return get_goal(goal_id_int)
    except Exception as e:
        console.print(f"[bold red]Update progress failed:[/bold red] {e}")
        return None


def complete_milestone(milestone_id):
    """Mark milestone completed and return updated goal dict."""
    try:
        milestone_id_int = int(milestone_id)
    except Exception:
        return None

    try:
        conn = get_connection()
        goal_id = None
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE milestones
                    SET completed = TRUE,
                        completed_at = NOW()
                    WHERE id = %s
                    RETURNING goal_id
                    """,
                    (milestone_id_int,),
                )
                if not (row := cur.fetchone()):
                    return None
                goal_id = int(row[0])

        # Recalculate on_track through assembled goal payload.
        return get_goal(goal_id)
    except Exception as e:
        console.print(f"[bold red]Complete milestone failed:[/bold red] {e}")
        return None


def get_goal(goal_id):
    """Return full goal dict with milestones and updates."""
    goal_id_int = _coerce_goal_id(goal_id)
    if goal_id_int is None:
        return None

    try:
        conn = get_connection()
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT id, title, description, category, target_date, status, progress, created_at, updated_at
                    FROM goals
                    WHERE id = %s
                    """,
                    (goal_id_int,),
                )
                row = cur.fetchone()
                return _goal_row_to_dict(row) if row else None
    except Exception as e:
        console.print(f"[bold red]Get goal failed:[/bold red] {e}")
        return None


def get_goals(status="active", category=None):
    """Return list of goal dicts filtered by status/category."""
    status_value = str(status or "active").strip().lower()
    if status_value not in VALID_STATUSES:
        status_value = "active"

    category_value = str(category).strip() if category is not None else None

    conditions = ["status = %s"]
    params = [status_value]

    if category_value:
        conditions.append("LOWER(category) = LOWER(%s)")
        params.append(category_value)

    where_clause = " AND ".join(conditions)

    try:
        conn = get_connection()
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    f"""
                    SELECT id, title, description, category, target_date, status, progress, created_at, updated_at
                    FROM goals
                    WHERE {where_clause}
                    ORDER BY COALESCE(target_date, CURRENT_DATE + INTERVAL '100 years') ASC, created_at DESC
                    """,
                    tuple(params),
                )
                rows = cur.fetchall()

        return [_goal_row_to_dict(row) for row in rows]
    except Exception as e:
        console.print(f"[bold red]Get goals failed:[/bold red] {e}")
        return []


def generate_goal_plan(goal: dict):
    """Generate milestone suggestions for a goal using Groq and return JSON array."""
    if not isinstance(goal, dict):
        return []

    title = str(goal.get("title") or "").strip()
    target_date = goal.get("target_date")
    description = str(goal.get("description") or "").strip()

    if not title:
        return []

    target_date_text = "unspecified"
    if isinstance(target_date, (date, datetime)):
        target_date_text = target_date.strftime("%Y-%m-%d")
    elif target_date is not None:
        target_date_text = str(target_date)

    prompt = (
        "Create a practical action plan for this goal.\n"
        f"Goal: {title} by {target_date_text}\n"
        f"Description: {description or 'No description provided.'}\n"
        "Suggest 3-5 concrete milestones with realistic timeframes.\n"
        "Return ONLY JSON array:\n"
        "[{title: str, suggested_due_date: str (YYYY-MM-DD), rationale: str}]"
    )

    if not groq_client:
        return []

    try:
        return _fetch_and_normalize_goal_plan(prompt)
    except Exception as e:
        console.print(f"[bold red]Generate goal plan failed:[/bold red] {e}")
        return []


def _request_goal_plan(prompt):
    return groq_client.chat.completions.create(
        model=groq_model,
        messages=[{"role": "user", "content": prompt}],
        temperature=0.3,
        max_completion_tokens=500,
    )


def _get_goal_plan_text(prompt):
    completion = _request_goal_plan(prompt)
    return completion.choices[0].message.content or ""


def _fetch_and_normalize_goal_plan(prompt):
    text = _get_goal_plan_text(prompt)
    cleaned = text.strip()

    if cleaned.startswith("```"):
        lines = [line for line in cleaned.splitlines() if not line.strip().startswith("```")]
        cleaned = "\n".join(lines).strip()

    parsed = json.loads(cleaned)
    if not isinstance(parsed, list):
        return []

    normalized = []
    for item in parsed:
        if not isinstance(item, dict):
            continue
        milestone_title = str(item.get("title") or "").strip()
        suggested_due_date = str(item.get("suggested_due_date") or "").strip()
        rationale = str(item.get("rationale") or "").strip()
        if not milestone_title:
            continue
        normalized.append(
            {
                "title": milestone_title,
                "suggested_due_date": suggested_due_date,
                "rationale": rationale,
            }
        )

    return normalized
