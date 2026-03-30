"""Habit tracking system with streaks and analytics."""

from datetime import date, datetime, timedelta

from rich.console import Console

from assistant.core.memory import get_connection

console = Console()

VALID_FREQUENCIES = {"daily", "weekly"}


def _normalize_frequency(value: str) -> str:
    text = str(value or "daily").strip().lower()
    return text if text in VALID_FREQUENCIES else "daily"


def _parse_habit_id(habit_name_or_id):
    try:
        return int(habit_name_or_id)
    except Exception:
        return None


def _find_habit(habit_name_or_id, include_inactive: bool = False):
    """Find habit by id or partial name and return DB row."""
    habit_id = _parse_habit_id(habit_name_or_id)

    try:
        conn = get_connection()
        with conn:
            with conn.cursor() as cur:
                if habit_id is not None:
                    if include_inactive:
                        cur.execute(
                            """
                            SELECT id, name, description, frequency, target_count, color, created_at, active
                            FROM habits
                            WHERE id = %s
                            """,
                            (habit_id,),
                        )
                    else:
                        cur.execute(
                            """
                            SELECT id, name, description, frequency, target_count, color, created_at, active
                            FROM habits
                            WHERE id = %s AND active = TRUE
                            """,
                            (habit_id,),
                        )
                    return cur.fetchone()

                # Partial name match; prefer exact-ish shortest distance by created order.
                if include_inactive:
                    cur.execute(
                        """
                        SELECT id, name, description, frequency, target_count, color, created_at, active
                        FROM habits
                        WHERE LOWER(name) LIKE LOWER(%s)
                        ORDER BY active DESC, created_at ASC
                        LIMIT 1
                        """,
                        (f"%{str(habit_name_or_id).strip()}%",),
                    )
                else:
                    cur.execute(
                        """
                        SELECT id, name, description, frequency, target_count, color, created_at, active
                        FROM habits
                        WHERE active = TRUE AND LOWER(name) LIKE LOWER(%s)
                        ORDER BY created_at ASC
                        LIMIT 1
                        """,
                        (f"%{str(habit_name_or_id).strip()}%",),
                    )
                return cur.fetchone()
    except Exception as e:
        console.print(f"[bold red]Habit lookup failed:[/bold red] {e}")
        return None


def _get_last_logged(habit_id: int):
    try:
        conn = get_connection()
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT MAX(logged_date)
                    FROM habit_logs
                    WHERE habit_id = %s
                    """,
                    (int(habit_id),),
                )
                row = cur.fetchone()
                return row[0] if row else None
    except Exception:
        return None


def _get_longest_streak(habit_id: int, frequency: str = "daily") -> int:
    """Compute longest streak from historical logs."""
    try:
        conn = get_connection()
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT DISTINCT logged_date
                    FROM habit_logs
                    WHERE habit_id = %s
                    ORDER BY logged_date ASC
                    """,
                    (int(habit_id),),
                )
                days = [row[0] for row in cur.fetchall()]

        if not days:
            return 0

        step_days = 7 if _normalize_frequency(frequency) == "weekly" else 1
        longest = 1
        current = 1
        for idx in range(1, len(days)):
            if days[idx] == days[idx - 1] + timedelta(days=step_days):
                current += 1
                if current > longest:
                    longest = current
            else:
                current = 1
        return longest
    except Exception:
        return 0


def get_habit_streak(habit_id) -> int:
    """Count consecutive logged periods up to today for a habit."""
    habit_row = _find_habit(habit_id, include_inactive=True)
    if not habit_row:
        return 0

    habit_id_int = int(habit_row[0])
    frequency = _normalize_frequency(habit_row[3])
    step_days = 7 if frequency == "weekly" else 1

    try:
        conn = get_connection()
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT DISTINCT logged_date
                    FROM habit_logs
                    WHERE habit_id = %s AND logged_date <= CURRENT_DATE
                    ORDER BY logged_date DESC
                    """,
                    (habit_id_int,),
                )
                logged_dates = [row[0] for row in cur.fetchall()]

        if not logged_dates:
            return 0

        streak = 0
        expected = date.today()
        for day in logged_dates:
            if day == expected:
                streak += 1
                expected = expected - timedelta(days=step_days)
            elif day < expected:
                break

        return streak
    except Exception as e:
        console.print(f"[bold red]Habit streak calculation failed:[/bold red] {e}")
        return 0


def get_completion_rate(habit_id, days: int = 30) -> float:
    """Return completion rate (0.0-1.0) over last N days."""
    habit_row = _find_habit(habit_id, include_inactive=True)
    if not habit_row:
        return 0.0

    habit_id_int = int(habit_row[0])
    frequency = _normalize_frequency(habit_row[3])
    target_count = int(habit_row[4] or 1)

    days = max(1, int(days or 30))
    start_date = date.today() - timedelta(days=days - 1)

    try:
        conn = get_connection()
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT logged_date, count
                    FROM habit_logs
                    WHERE habit_id = %s
                      AND logged_date >= %s
                      AND logged_date <= CURRENT_DATE
                    ORDER BY logged_date ASC
                    """,
                    (habit_id_int, start_date),
                )
                logs = cur.fetchall()

        log_map = {row[0]: int(row[1] or 0) for row in logs}

        if frequency == "weekly":
            # Evaluate by week buckets ending today.
            weeks = max(1, (days + 6) // 7)
            completed = 0
            for idx in range(weeks):
                week_end = date.today() - timedelta(days=idx * 7)
                week_start = week_end - timedelta(days=6)
                total = 0
                cur_day = week_start
                while cur_day <= week_end:
                    total += log_map.get(cur_day, 0)
                    cur_day += timedelta(days=1)
                if total >= target_count:
                    completed += 1
            return round(completed / weeks, 4)

        # Daily
        completed_days = 0
        cur_day = start_date
        while cur_day <= date.today():
            if log_map.get(cur_day, 0) >= target_count:
                completed_days += 1
            cur_day += timedelta(days=1)

        return round(completed_days / days, 4)
    except Exception as e:
        console.print(f"[bold red]Habit completion rate failed:[/bold red] {e}")
        return 0.0


def _habit_row_to_dict(row) -> dict:
    habit_id = int(row[0])
    frequency = _normalize_frequency(row[3])
    current_streak = get_habit_streak(habit_id)
    longest_streak = _get_longest_streak(habit_id, frequency)
    completion_rate_30d = get_completion_rate(habit_id, 30)
    last_logged = _get_last_logged(habit_id)

    return {
        "id": habit_id,
        "name": row[1],
        "description": row[2],
        "frequency": frequency,
        "target_count": int(row[4] or 1),
        "color": row[5] or "blue",
        "current_streak": current_streak,
        "longest_streak": longest_streak,
        "completion_rate_30d": completion_rate_30d,
        "last_logged": last_logged,
        "logged_today": bool(last_logged == date.today()),
    }


def create_habit(name, description=None, frequency="daily", target_count=1, color="blue"):
    """Create a new habit and return habit dict."""
    habit_name = str(name or "").strip()
    if not habit_name:
        return None

    try:
        target_count = max(1, int(target_count or 1))
    except Exception:
        target_count = 1

    frequency = _normalize_frequency(frequency)
    color = str(color or "blue").strip() or "blue"

    try:
        conn = get_connection()
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO habits (name, description, frequency, target_count, color, active)
                    VALUES (%s, %s, %s, %s, %s, TRUE)
                    RETURNING id, name, description, frequency, target_count, color, created_at, active
                    """,
                    (habit_name, description, frequency, target_count, color),
                )
                row = cur.fetchone()
                return _habit_row_to_dict(row) if row else None
    except Exception as e:
        console.print(f"[bold red]Habit create failed:[/bold red] {e}")
        return None


def log_habit(habit_name_or_id, count=1, note=None, date=None):
    """Upsert a habit log for date (default today), then return updated habit dict."""
    row = _find_habit(habit_name_or_id, include_inactive=False)
    if not row:
        return None

    habit_id = int(row[0])
    target_date = date or datetime.now().date()
    if isinstance(target_date, datetime):
        target_date = target_date.date()

    try:
        count = max(1, int(count or 1))
    except Exception:
        count = 1

    try:
        conn = get_connection()
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO habit_logs (habit_id, logged_date, count, note)
                    VALUES (%s, %s, %s, %s)
                    ON CONFLICT (habit_id, logged_date)
                    DO UPDATE SET
                        count = EXCLUDED.count,
                        note = COALESCE(EXCLUDED.note, habit_logs.note),
                        logged_at = NOW()
                    """,
                    (habit_id, target_date, count, note),
                )

                cur.execute(
                    """
                    SELECT id, name, description, frequency, target_count, color, created_at, active
                    FROM habits
                    WHERE id = %s
                    """,
                    (habit_id,),
                )
                updated_row = cur.fetchone()
                return _habit_row_to_dict(updated_row) if updated_row else None
    except Exception as e:
        console.print(f"[bold red]Habit log failed:[/bold red] {e}")
        return None


def get_habits(active_only: bool = True):
    """Return habit dicts with computed streak and analytics fields."""
    try:
        conn = get_connection()
        with conn:
            with conn.cursor() as cur:
                if active_only:
                    cur.execute(
                        """
                        SELECT id, name, description, frequency, target_count, color, created_at, active
                        FROM habits
                        WHERE active = TRUE
                        ORDER BY created_at ASC
                        """
                    )
                else:
                    cur.execute(
                        """
                        SELECT id, name, description, frequency, target_count, color, created_at, active
                        FROM habits
                        ORDER BY active DESC, created_at ASC
                        """
                    )
                rows = cur.fetchall()

        return [_habit_row_to_dict(row) for row in rows]
    except Exception as e:
        console.print(f"[bold red]Habit get_habits failed:[/bold red] {e}")
        return []


def get_today_habits():
    """Return active habits sorted with unlogged first, then logged."""
    habits = get_habits(active_only=True)
    habits.sort(key=lambda h: (h.get("logged_today", False), h.get("name", "").lower()))
    return habits


def get_habit_history(habit_id, days: int = 30):
    """Return per-day history for last N days including unlogged days."""
    row = _find_habit(habit_id, include_inactive=True)
    if not row:
        return []

    habit_id_int = int(row[0])
    days = max(1, int(days or 30))
    start_date = date.today() - timedelta(days=days - 1)

    try:
        conn = get_connection()
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT logged_date, count, note
                    FROM habit_logs
                    WHERE habit_id = %s
                      AND logged_date >= %s
                      AND logged_date <= CURRENT_DATE
                    ORDER BY logged_date ASC
                    """,
                    (habit_id_int, start_date),
                )
                logs = cur.fetchall()

        log_map = {row[0]: {"count": int(row[1] or 0), "note": row[2]} for row in logs}

        history = []
        cur_day = start_date
        while cur_day <= date.today():
            if cur_day in log_map:
                history.append(
                    {
                        "date": cur_day,
                        "count": log_map[cur_day]["count"],
                        "note": log_map[cur_day]["note"],
                        "logged": True,
                    }
                )
            else:
                history.append(
                    {
                        "date": cur_day,
                        "count": 0,
                        "note": None,
                        "logged": False,
                    }
                )
            cur_day += timedelta(days=1)

        return history
    except Exception as e:
        console.print(f"[bold red]Habit history failed:[/bold red] {e}")
        return []


def delete_habit(habit_name_or_id):
    """Soft-delete habit by setting active=False and preserve log history."""
    row = _find_habit(habit_name_or_id, include_inactive=True)
    if not row:
        return False

    habit_id = int(row[0])

    try:
        conn = get_connection()
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE habits
                    SET active = FALSE
                    WHERE id = %s
                    """,
                    (habit_id,),
                )
        return True
    except Exception as e:
        console.print(f"[bold red]Habit delete failed:[/bold red] {e}")
        return False


def get_habit_stats():
    """Return high-level habit analytics summary."""
    stats = {
        "total_habits": 0,
        "completed_today": 0,
        "pending_today": 0,
        "best_streak_habit": None,
        "best_streak_days": 0,
        "overall_completion_30d": 0.0,
    }

    habits = get_habits(active_only=True)
    if not habits:
        return stats

    stats["total_habits"] = len(habits)

    completed_today = 0
    pending_today = 0
    for habit in habits:
        if habit.get("logged_today"):
            completed_today += 1
        else:
            pending_today += 1
    stats["completed_today"] = completed_today
    stats["pending_today"] = pending_today

    best = max(habits, key=lambda h: int(h.get("longest_streak") or 0))
    stats["best_streak_habit"] = best.get("name")
    stats["best_streak_days"] = int(best.get("longest_streak") or 0)

    if habits:
        total_rate = 0.0
        for habit in habits:
            total_rate += float(habit.get("completion_rate_30d") or 0.0)
        stats["overall_completion_30d"] = round(total_rate / len(habits), 4)

    return stats
