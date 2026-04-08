"""Daily journal system for the personal assistant CLI."""

from datetime import date, datetime, timedelta
from collections import Counter
from contextlib import suppress

from rich.console import Console

from assistant.core.memory import get_connection
from assistant.core.orchestrator import client as groq_client, model as groq_model

console = Console()

VALID_MOODS = {"great", "good", "meh", "bad", "terrible"}
VALID_ENERGY = {"high", "medium", "low"}

DEFAULT_JOURNAL_PROMPTS = [
    "What was the highlight of your day?",
    "What challenged you today and how did you handle it?",
    "What are you grateful for right now?",
    "What did you learn today?",
    "What would you do differently if you could redo today?",
    "What are you looking forward to tomorrow?",
    "How did you take care of yourself today?",
    "What made you smile today?",
    "What's been on your mind lately?",
    "What progress did you make on your goals today?",
]


def _normalize_mood(value):
    if value is None:
        return None
    mood = str(value).strip().lower()
    return mood if mood in VALID_MOODS else None


def _normalize_energy(value):
    if value is None:
        return None
    energy = str(value).strip().lower()
    return energy if energy in VALID_ENERGY else None


def _normalize_tags(tags):
    if not tags:
        return []
    cleaned = []
    for tag in tags:
        text = str(tag).strip()
        if text:
            cleaned.append(text)
    # Keep order but dedupe
    seen = set()
    unique = []
    for item in cleaned:
        if item not in seen:
            seen.add(item)
            unique.append(item)
    return unique


def _entry_row_to_dict(row):
    return {
        "id": row[0],
        "date": row[1],
        "content": row[2],
        "mood": row[3],
        "energy": row[4],
        "tags": row[5] or [],
        "word_count": row[6] or 0,
        "created_at": row[7],
        "updated_at": row[8],
    }


def create_entry(content, mood=None, energy=None, tags=None):
    """Create or append to today's journal entry and return entry dict."""
    text = str(content or "").strip()
    if not text:
        return None

    entry_date = date.today()
    mood = _normalize_mood(mood)
    energy = _normalize_energy(energy)
    tags = _normalize_tags(tags)

    try:
        conn = get_connection()
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT id, date, content, mood, energy, tags, word_count, created_at, updated_at
                    FROM journal_entries
                    WHERE date = %s
                    ORDER BY created_at DESC
                    LIMIT 1
                    """,
                    (entry_date,),
                )
                existing = cur.fetchone()

                if existing:
                    existing_id = existing[0]
                    merged_content = f"{existing[2]}\n\n---\n\n{text}"
                    merged_mood = mood if mood is not None else existing[3]
                    merged_energy = energy if energy is not None else existing[4]
                    merged_tags = _normalize_tags((existing[5] or []) + tags)
                    word_count = len(merged_content.split())

                    cur.execute(
                        """
                        UPDATE journal_entries
                        SET content = %s,
                            mood = %s,
                            energy = %s,
                            tags = %s,
                            word_count = %s,
                            updated_at = NOW()
                        WHERE id = %s
                        RETURNING id, date, content, mood, energy, tags, word_count, created_at, updated_at
                        """,
                        (merged_content, merged_mood, merged_energy, merged_tags, word_count, existing_id),
                    )
                    return _entry_row_to_dict(cur.fetchone())

                word_count = len(text.split())
                cur.execute(
                    """
                    INSERT INTO journal_entries (date, content, mood, energy, tags, word_count)
                    VALUES (%s, %s, %s, %s, %s, %s)
                    RETURNING id, date, content, mood, energy, tags, word_count, created_at, updated_at
                    """,
                    (entry_date, text, mood, energy, tags, word_count),
                )
                return _entry_row_to_dict(cur.fetchone())
    except Exception as e:
        console.print(f"[bold red]Journal create_entry failed:[/bold red] {e}")
        return None


def get_entry(date=None):
    """Return one journal entry for given date (default today) or None."""
    target_date = date if date is not None else datetime.now().date()

    if isinstance(target_date, datetime):
        target_date = target_date.date()

    try:
        conn = get_connection()
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT id, date, content, mood, energy, tags, word_count, created_at, updated_at
                    FROM journal_entries
                    WHERE date = %s
                    ORDER BY created_at DESC
                    LIMIT 1
                    """,
                    (target_date,),
                )
                row = cur.fetchone()
                return _entry_row_to_dict(row) if row else None
    except Exception as e:
        console.print(f"[bold red]Journal get_entry failed:[/bold red] {e}")
        return None


def get_entries(start_date=None, end_date=None, limit=30):
    """Return journal entries in optional date range sorted DESC."""
    limit = max(1, int(limit or 30))

    conditions = []
    params = []

    if start_date is not None:
        if isinstance(start_date, datetime):
            start_date = start_date.date()
        conditions.append("date >= %s")
        params.append(start_date)

    if end_date is not None:
        if isinstance(end_date, datetime):
            end_date = end_date.date()
        conditions.append("date <= %s")
        params.append(end_date)

    where_clause = ""
    if conditions:
        where_clause = "WHERE " + " AND ".join(conditions)

    params.append(limit)

    try:
        conn = get_connection()
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    f"""
                    SELECT id, date, content, mood, energy, tags, word_count, created_at, updated_at
                    FROM journal_entries
                    {where_clause}
                    ORDER BY date DESC, updated_at DESC
                    LIMIT %s
                    """,
                    tuple(params),
                )
                rows = cur.fetchall()
                return [_entry_row_to_dict(row) for row in rows]
    except Exception as e:
        console.print(f"[bold red]Journal get_entries failed:[/bold red] {e}")
        return []


def update_entry(entry_id, content=None, mood=None, energy=None, tags=None):
    """Update selected journal entry fields and refresh updated_at."""
    try:
        entry_id = int(entry_id)
    except Exception:
        return None

    updates = []
    params = []

    if content is not None:
        content = str(content).strip()
        updates.append("content = %s")
        params.append(content)
        updates.append("word_count = %s")
        params.append(len(content.split()))

    if mood is not None:
        updates.append("mood = %s")
        params.append(_normalize_mood(mood))

    if energy is not None:
        updates.append("energy = %s")
        params.append(_normalize_energy(energy))

    if tags is not None:
        updates.append("tags = %s")
        params.append(_normalize_tags(tags))

    if not updates:
        return get_entry_by_id(entry_id)

    updates.append("updated_at = NOW()")

    params.append(entry_id)

    try:
        conn = get_connection()
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    f"""
                    UPDATE journal_entries
                    SET {', '.join(updates)}
                    WHERE id = %s
                    RETURNING id, date, content, mood, energy, tags, word_count, created_at, updated_at
                    """,
                    tuple(params),
                )
                row = cur.fetchone()
                return _entry_row_to_dict(row) if row else None
    except Exception as e:
        console.print(f"[bold red]Journal update_entry failed:[/bold red] {e}")
        return None


def get_entry_by_id(entry_id):
    """Return journal entry by id or None."""
    try:
        entry_id = int(entry_id)
        conn = get_connection()
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT id, date, content, mood, energy, tags, word_count, created_at, updated_at
                    FROM journal_entries
                    WHERE id = %s
                    """,
                    (entry_id,),
                )
                row = cur.fetchone()
                return _entry_row_to_dict(row) if row else None
    except Exception:
        return None


def search_entries(query: str):
    """Full text search journal entries by content."""
    text = str(query or "").strip()
    if not text:
        return []

    try:
        conn = get_connection()
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT id, date, content, mood, energy, tags, word_count, created_at, updated_at
                    FROM journal_entries
                    WHERE to_tsvector('english', content) @@ plainto_tsquery('english', %s)
                    ORDER BY date DESC, updated_at DESC
                    LIMIT 50
                    """,
                    (text,),
                )
                rows = cur.fetchall()
                return [_entry_row_to_dict(row) for row in rows]
    except Exception as e:
        console.print(f"[bold red]Journal search_entries failed:[/bold red] {e}")
        return []


def get_streak():
    """Return number of consecutive days with entries up to today."""
    try:
        conn = get_connection()
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT DISTINCT date
                    FROM journal_entries
                    WHERE date <= CURRENT_DATE
                    ORDER BY date DESC
                    """
                )
                rows = cur.fetchall()

        dates = [row[0] for row in rows]
        if not dates:
            return 0

        streak = 0
        expected = date.today()
        for d in dates:
            if d == expected:
                streak += 1
                expected = expected - timedelta(days=1)
            elif d < expected:
                break

        return streak
    except Exception as e:
        console.print(f"[bold red]Journal get_streak failed:[/bold red] {e}")
        return 0


def get_writing_stats():
    """Return aggregate writing and streak statistics."""
    stats = {
        "total_entries": 0,
        "total_words": 0,
        "avg_words_per_entry": 0.0,
        "current_streak": 0,
        "longest_streak": 0,
        "most_common_mood": None,
        "entries_this_month": 0,
    }

    try:
        conn = get_connection()
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT COUNT(*), COALESCE(SUM(word_count), 0)
                    FROM journal_entries
                    """
                )
                total_entries, total_words = cur.fetchone()
                stats["total_entries"] = int(total_entries or 0)
                stats["total_words"] = int(total_words or 0)
                if stats["total_entries"] > 0:
                    stats["avg_words_per_entry"] = round(
                        stats["total_words"] / stats["total_entries"], 2
                    )

                cur.execute(
                    """
                    SELECT mood
                    FROM journal_entries
                    WHERE mood IS NOT NULL AND mood <> ''
                    """
                )
                moods = [row[0] for row in cur.fetchall() if row and row[0]]
                if moods:
                    stats["most_common_mood"] = Counter(moods).most_common(1)[0][0]

                cur.execute(
                    """
                    SELECT COUNT(*)
                    FROM journal_entries
                    WHERE date >= date_trunc('month', CURRENT_DATE)::date
                      AND date < (date_trunc('month', CURRENT_DATE) + INTERVAL '1 month')::date
                    """
                )
                stats["entries_this_month"] = int((cur.fetchone() or [0])[0] or 0)

                cur.execute(
                    """
                    SELECT DISTINCT date
                    FROM journal_entries
                    ORDER BY date ASC
                    """
                )
                all_dates = [row[0] for row in cur.fetchall()]

        stats["current_streak"] = get_streak()

        if all_dates:
            longest = 1
            current = 1
            for idx in range(1, len(all_dates)):
                if all_dates[idx] == all_dates[idx - 1] + timedelta(days=1):
                    current += 1
                    if current > longest:
                        longest = current
                else:
                    current = 1
            stats["longest_streak"] = longest

        return stats
    except Exception as e:
        console.print(f"[bold red]Journal get_writing_stats failed:[/bold red] {e}")
        return stats


# ---------------------------------------------------------------------------
# AI-Powered Journaling
# ---------------------------------------------------------------------------


def _seed_default_prompts_if_empty():
    """Seed default journal prompts on first run when table is empty."""
    try:
        conn = get_connection()
        with conn:
            with conn.cursor() as cur:
                cur.execute("SELECT COUNT(*) FROM journal_prompts")
                count = int((cur.fetchone() or [0])[0] or 0)
                if count > 0:
                    return

                for prompt in DEFAULT_JOURNAL_PROMPTS:
                    cur.execute(
                        """
                        INSERT INTO journal_prompts (prompt, category, used_count, last_used)
                        VALUES (%s, %s, 0, NULL)
                        """,
                        (prompt, "daily_reflection"),
                    )
    except Exception as e:
        console.print(f"[bold yellow]Journal prompt seeding skipped:[/bold yellow] {e}")


def get_daily_prompt():
    """Return least-recently-used journal prompt and update usage counters."""
    _seed_default_prompts_if_empty()

    try:
        conn = get_connection()
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT id, prompt
                    FROM journal_prompts
                    ORDER BY COALESCE(last_used, DATE '1970-01-01') ASC, used_count ASC, id ASC
                    LIMIT 1
                    """
                )
                row = cur.fetchone()
                if not row:
                    return ""

                prompt_id, prompt_text = row
                cur.execute(
                    """
                    UPDATE journal_prompts
                    SET used_count = COALESCE(used_count, 0) + 1,
                        last_used = CURRENT_DATE
                    WHERE id = %s
                    """,
                    (prompt_id,),
                )
                return str(prompt_text or "")
    except Exception as e:
        console.print(f"[bold red]Journal get_daily_prompt failed:[/bold red] {e}")
        return ""


def seed_prompts():
    """Public wrapper to seed default journal prompts when empty."""
    _seed_default_prompts_if_empty()


def get_mood_today():
    """Return today's mood snapshot from mood_logs, fallback to journal entry mood."""
    with suppress(Exception):
        conn = get_connection()
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT mood, energy, note, logged_at
                    FROM mood_logs
                    WHERE logged_date = CURRENT_DATE
                    ORDER BY logged_at DESC
                    LIMIT 1
                    """
                )
                row = cur.fetchone()
                if row:
                    return {
                        "mood": row[0],
                        "energy": row[1],
                        "note": row[2],
                        "logged_at": row[3],
                    }

    entry = get_entry(date.today())
    if not entry:
        return None

    if not (mood := entry.get("mood")):
        return None

    return {
        "mood": mood,
        "energy": entry.get("energy"),
        "note": str(entry.get("content") or "")[:200],
        "logged_at": entry.get("updated_at") or entry.get("created_at"),
    }


def generate_reflection(entry: dict):
    """Generate a brief warm reflection for a single journal entry."""
    if not groq_client:
        return ""

    content = str((entry or {}).get("content") or "").strip()
    if not content:
        return ""

    prompt = (
        "Read this journal entry and provide a brief, warm, supportive reflection.\n"
        "In 2-3 sentences: acknowledge what was shared, identify one theme or\n"
        "pattern, and offer one gentle encouraging observation.\n"
        "Do not give advice. Be empathetic and concise. Plain text only.\n\n"
        f"Journal entry:\n{content}"
    )

    try:
        completion = groq_client.chat.completions.create(
            messages=[{"role": "user", "content": prompt}],
            model=groq_model,
        )
        text = completion.choices[0].message.content if completion and completion.choices else ""
        return str(text or "").strip()
    except Exception as e:
        console.print(f"[bold yellow]Journal reflection generation failed:[/bold yellow] {e}")
        return ""


def generate_weekly_reflection(entries: list):
    """Generate weekly reflection from recent journal entries."""
    if not groq_client:
        return ""

    if not entries:
        return ""

    lines = []
    for entry in entries[:7]:
        entry_date = entry.get("date")
        date_text = entry_date.isoformat() if hasattr(entry_date, "isoformat") else str(entry_date)
        mood = str(entry.get("mood") or "")
        energy = str(entry.get("energy") or "")
        content = str(entry.get("content") or "")[:500]
        lines.append(f"Date: {date_text} | Mood: {mood} | Energy: {energy}\n{content}")

    prompt = (
        "Review these journal entries from the past week.\n"
        "Provide a weekly reflection covering:\n"
        "1. Main themes that came up this week (2-3 themes)\n"
        "2. Emotional patterns noticed\n"
        "3. Progress or growth observed\n"
        "4. One gentle suggestion for next week\n"
        "Plain text, warm tone, under 150 words.\n\n"
        f"Entries:\n{'\n\n'.join(lines)}"
    )

    try:
        completion = groq_client.chat.completions.create(
            messages=[{"role": "user", "content": prompt}],
            model=groq_model,
        )
        text = completion.choices[0].message.content if completion and completion.choices else ""
        return str(text or "").strip()
    except Exception as e:
        console.print(f"[bold yellow]Weekly reflection generation failed:[/bold yellow] {e}")
        return ""


def generate_entry_from_voice(raw_text: str):
    """Clean up dictated/raw entry while preserving author voice."""
    if not groq_client:
        return str(raw_text or "").strip()

    text = str(raw_text or "").strip()
    if not text:
        return ""

    prompt = (
        "Clean up and structure this journal entry while preserving the\n"
        "author's voice and meaning. Fix grammar, remove filler words,\n"
        "organize into paragraphs if needed. Do not add new content.\n"
        "Return only the cleaned journal entry text.\n\n"
        f"Raw entry:\n{text}"
    )

    try:
        completion = groq_client.chat.completions.create(
            messages=[{"role": "user", "content": prompt}],
            model=groq_model,
        )
        cleaned = completion.choices[0].message.content if completion and completion.choices else ""
        return str(cleaned or text).strip()
    except Exception as e:
        console.print(f"[bold yellow]Voice entry cleanup failed:[/bold yellow] {e}")
        return text


def get_mood_insights(days=30):
    """Generate short mood/energy pattern insights for last N days."""
    if not groq_client:
        return ""

    try:
        days = max(1, int(days or 30))
    except Exception:
        days = 30

    start_date = date.today() - timedelta(days=days - 1)
    entries = get_entries(start_date=start_date, end_date=date.today(), limit=1000)
    if not entries:
        return ""

    pairs = []
    for entry in entries:
        mood = str(entry.get("mood") or "")
        energy = str(entry.get("energy") or "")
        entry_date = entry.get("date")
        date_text = entry_date.isoformat() if hasattr(entry_date, "isoformat") else str(entry_date)
        pairs.append(f"{date_text}: mood={mood}, energy={energy}")

    data_blob = "\n".join(pairs)
    prompt = (
        f"Analyse this mood and energy data from the past {days} days.\n"
        f"Data: {data_blob}\n"
        "Identify: patterns, best days of week, correlation between\n"
        "mood and energy. Under 100 words. Plain text."
    )

    try:
        completion = groq_client.chat.completions.create(
            messages=[{"role": "user", "content": prompt}],
            model=groq_model,
        )
        text = completion.choices[0].message.content if completion and completion.choices else ""
        return str(text or "").strip()
    except Exception as e:
        console.print(f"[bold yellow]Mood insights generation failed:[/bold yellow] {e}")
        return ""


# Best-effort prompt seed at import time after DB is available.
try:
    _seed_default_prompts_if_empty()
except Exception:
    pass
