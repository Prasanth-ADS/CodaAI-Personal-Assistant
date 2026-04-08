"""Memory module for handling context and history based on PostgreSQL."""

import traceback
from contextlib import suppress
import psycopg2
from psycopg2.extras import Json
from rich.console import Console
from assistant.utils.display import get_config

console = Console()
_conn = None

def get_connection():
    """Return a psycopg2 connection using config, reconnecting if needed."""
    global _conn
    if _conn is not None and _conn.closed == 0:
        return _conn

    config = get_config()
    db_config = config.get('database', {})
    try:
        _conn = psycopg2.connect(
            host=db_config.get('host', 'localhost'),
            port=db_config.get('port', 5432),
            dbname=db_config.get('name', ''),
            user=db_config.get('user', ''),
            password=db_config.get('password', '')
        )
        return _conn
    except psycopg2.OperationalError:
        console.print("[bold red]Could not connect to PostgreSQL. Is the server running? Check config.yaml.[/bold red]")
        raise
    except Exception as e:
        console.print(f"[bold red]An unexpected database error occurred:[/bold red] {e}")
        console.print(traceback.format_exc())
        raise

def init_db():
    """Create necessary tables if they do not exist.

    Task data stored in data/tasks/ as Markdown.
    """
    should_seed_journal_prompts = False
    try:
        conn = get_connection()
        with conn:
            with conn.cursor() as cur:
                cur.execute('''
                    CREATE TABLE IF NOT EXISTS conversations (
                        id SERIAL PRIMARY KEY,
                        role VARCHAR(20),
                        content TEXT,
                        timestamp TIMESTAMPTZ DEFAULT NOW()
                    )
                ''')
                cur.execute('''
                    CREATE TABLE IF NOT EXISTS preferences (
                        key VARCHAR(100) PRIMARY KEY,
                        value TEXT,
                        updated_at TIMESTAMPTZ DEFAULT NOW()
                    )
                ''')
                cur.execute('''
                    CREATE TABLE IF NOT EXISTS contacts (
                        id SERIAL PRIMARY KEY,
                        name VARCHAR(200) UNIQUE,
                        context JSONB,
                        updated_at TIMESTAMPTZ DEFAULT NOW()
                    )
                ''')
                cur.execute('''
                    CREATE TABLE IF NOT EXISTS reminders (
                        id SERIAL PRIMARY KEY,
                        message TEXT NOT NULL,
                        remind_at TIMESTAMPTZ NOT NULL,
                        created_at TIMESTAMPTZ DEFAULT NOW(),
                        fired BOOLEAN DEFAULT FALSE
                    )
                ''')
                cur.execute('''
                    CREATE TABLE IF NOT EXISTS nudge_log (
                        id SERIAL PRIMARY KEY,
                        task_id VARCHAR(100),
                        nudge_type VARCHAR(20),
                        fired_at TIMESTAMPTZ DEFAULT NOW()
                    )
                ''')
                cur.execute('''
                    CREATE TABLE IF NOT EXISTS journal_entries (
                        id SERIAL PRIMARY KEY,
                        date DATE NOT NULL,
                        content TEXT NOT NULL,
                        mood VARCHAR(20),
                        energy VARCHAR(20),
                        tags TEXT[],
                        word_count INT,
                        created_at TIMESTAMPTZ DEFAULT NOW(),
                        updated_at TIMESTAMPTZ DEFAULT NOW()
                    )
                ''')
                cur.execute('''
                    CREATE TABLE IF NOT EXISTS journal_prompts (
                        id SERIAL PRIMARY KEY,
                        prompt TEXT NOT NULL,
                        category VARCHAR(50),
                        used_count INT DEFAULT 0,
                        last_used DATE
                    )
                ''')
                cur.execute('''
                    CREATE TABLE IF NOT EXISTS mood_logs (
                        id SERIAL PRIMARY KEY,
                        logged_date DATE NOT NULL DEFAULT CURRENT_DATE,
                        mood VARCHAR(20) NOT NULL,
                        energy VARCHAR(20),
                        note TEXT,
                        logged_at TIMESTAMPTZ DEFAULT NOW()
                    )
                ''')
                cur.execute('''
                    CREATE TABLE IF NOT EXISTS habits (
                        id SERIAL PRIMARY KEY,
                        name VARCHAR(200) NOT NULL,
                        description TEXT,
                        frequency VARCHAR(20) DEFAULT 'daily',
                        target_count INT DEFAULT 1,
                        color VARCHAR(20) DEFAULT 'blue',
                        created_at TIMESTAMPTZ DEFAULT NOW(),
                        active BOOLEAN DEFAULT TRUE
                    )
                ''')
                cur.execute('''
                    CREATE TABLE IF NOT EXISTS habit_logs (
                        id SERIAL PRIMARY KEY,
                        habit_id INT REFERENCES habits(id),
                        logged_date DATE NOT NULL,
                        count INT DEFAULT 1,
                        note TEXT,
                        logged_at TIMESTAMPTZ DEFAULT NOW(),
                        UNIQUE(habit_id, logged_date)
                    )
                ''')
                cur.execute('''
                    CREATE TABLE IF NOT EXISTS goals (
                        id SERIAL PRIMARY KEY,
                        title VARCHAR(200) NOT NULL,
                        description TEXT,
                        category VARCHAR(100),
                        target_date DATE,
                        status VARCHAR(20) DEFAULT 'active',
                        progress INT DEFAULT 0,
                        created_at TIMESTAMPTZ DEFAULT NOW(),
                        updated_at TIMESTAMPTZ DEFAULT NOW()
                    )
                ''')
                cur.execute('''
                    CREATE TABLE IF NOT EXISTS milestones (
                        id SERIAL PRIMARY KEY,
                        goal_id INT REFERENCES goals(id),
                        title VARCHAR(200) NOT NULL,
                        due_date DATE,
                        completed BOOLEAN DEFAULT FALSE,
                        completed_at TIMESTAMPTZ,
                        created_at TIMESTAMPTZ DEFAULT NOW()
                    )
                ''')
                cur.execute('''
                    CREATE TABLE IF NOT EXISTS goal_updates (
                        id SERIAL PRIMARY KEY,
                        goal_id INT REFERENCES goals(id),
                        update_text TEXT NOT NULL,
                        progress_at_update INT,
                        logged_at TIMESTAMPTZ DEFAULT NOW()
                    )
                ''')
                cur.execute('''
                    CREATE TABLE IF NOT EXISTS workflows (
                        id SERIAL PRIMARY KEY,
                        name VARCHAR(200) NOT NULL,
                        trigger_type VARCHAR(50) NOT NULL,
                        trigger_config JSONB NOT NULL,
                        action_type VARCHAR(50) NOT NULL,
                        action_config JSONB NOT NULL,
                        active BOOLEAN DEFAULT TRUE,
                        run_count INT DEFAULT 0,
                        last_run TIMESTAMPTZ,
                        created_at TIMESTAMPTZ DEFAULT NOW()
                    )
                ''')
                cur.execute('''
                    CREATE TABLE IF NOT EXISTS workflow_logs (
                        id SERIAL PRIMARY KEY,
                        workflow_id INT REFERENCES workflows(id),
                        triggered_at TIMESTAMPTZ DEFAULT NOW(),
                        success BOOLEAN,
                        result TEXT
                    )
                ''')

                # Clean up legacy Notion-specific tables from older task backends.
                cur.execute("DROP TABLE IF EXISTS notion_tasks")
                cur.execute("DROP TABLE IF EXISTS notion_projects")
                cur.execute("DROP TABLE IF EXISTS notion_sync_log")
                cur.execute("DROP TABLE IF EXISTS notion_cache")

                # Phase 4 safety check: verify all required tables exist.
                required_tables = [
                    "conversations",
                    "preferences",
                    "contacts",
                    "reminders",
                    "nudge_log",
                    "journal_entries",
                    "journal_prompts",
                    "mood_logs",
                    "habits",
                    "habit_logs",
                    "goals",
                    "milestones",
                    "goal_updates",
                    "workflows",
                    "workflow_logs",
                ]
                cur.execute(
                    """
                    SELECT table_name
                    FROM information_schema.tables
                    WHERE table_schema = 'public'
                      AND table_name = ANY(%s)
                    """,
                    (required_tables,),
                )
                existing = {row[0] for row in cur.fetchall()}
                if missing := [name for name in required_tables if name not in existing]:
                    raise RuntimeError(f"Missing required tables after init_db: {', '.join(missing)}")

                cur.execute("SELECT COUNT(*) FROM journal_prompts")
                prompt_count = int((cur.fetchone() or [0])[0] or 0)
                should_seed_journal_prompts = prompt_count == 0

        if should_seed_journal_prompts:
            with suppress(Exception):
                from assistant.features import journal

                journal.seed_prompts()
    except Exception as e:
        if not isinstance(e, psycopg2.OperationalError):
            console.print(f"[bold red]Database error during init_db:[/bold red] {e}")
            console.print(traceback.format_exc())
            raise

def save_message(role, content):
    """Save a message to the conversations table."""
    try:
        conn = get_connection()
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO conversations (role, content) VALUES (%s, %s)",
                    (role, content)
                )
    except Exception as e:
        if not isinstance(e, psycopg2.OperationalError):
            console.print(f"[bold red]Database error during save_message:[/bold red] {e}")
            console.print(traceback.format_exc())

def get_history(limit=20):
    """Return the last `limit` messages, ordered by timestamp ascending."""
    try:
        conn = get_connection()
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT role, content, timestamp FROM (SELECT role, content, timestamp FROM conversations ORDER BY timestamp DESC LIMIT %s) sub ORDER BY timestamp ASC",
                    (limit,)
                )
                rows = cur.fetchall()
                return [{"role": row[0], "content": row[1], "timestamp": row[2]} for row in rows]
    except Exception as e:
        if not isinstance(e, psycopg2.OperationalError):
            console.print(f"[bold red]Database error during get_history:[/bold red] {e}")
            console.print(traceback.format_exc())
        return []

def clear_history():
    """Delete all rows from the conversations table."""
    try:
        conn = get_connection()
        with conn:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM conversations")
    except Exception as e:
        if not isinstance(e, psycopg2.OperationalError):
            console.print(f"[bold red]Database error during clear_history:[/bold red] {e}")
            console.print(traceback.format_exc())

def save_preference(key, value):
    """Upsert a preference into the preferences table."""
    try:
        conn = get_connection()
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO preferences (key, value) VALUES (%s, %s) ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = NOW()",
                    (key, str(value))
                )
    except Exception as e:
        if not isinstance(e, psycopg2.OperationalError):
            console.print(f"[bold red]Database error during save_preference:[/bold red] {e}")
            console.print(traceback.format_exc())

def get_preference(key):
    """Return the value for a preference key, or None if not found."""
    try:
        conn = get_connection()
        with conn:
            with conn.cursor() as cur:
                cur.execute("SELECT value FROM preferences WHERE key = %s", (key,))
                row = cur.fetchone()
                return row[0] if row else None
    except Exception as e:
        if not isinstance(e, psycopg2.OperationalError):
            console.print(f"[bold red]Database error during get_preference:[/bold red] {e}")
            console.print(traceback.format_exc())
        return None

def get_all_preferences():
    """Return all preferences as a dictionary."""
    try:
        conn = get_connection()
        with conn:
            with conn.cursor() as cur:
                cur.execute("SELECT key, value FROM preferences")
                rows = cur.fetchall()
                return {row[0]: row[1] for row in rows}
    except Exception as e:
        if not isinstance(e, psycopg2.OperationalError):
            console.print(f"[bold red]Database error during get_all_preferences:[/bold red] {e}")
            console.print(traceback.format_exc())
        return {}

def save_contact(name, context):
    """Upsert a contact with a JSONB context."""
    try:
        conn = get_connection()
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO contacts (name, context) VALUES (%s, %s) ON CONFLICT (name) DO UPDATE SET context = EXCLUDED.context, updated_at = NOW()",
                    (name, Json(context))
                )
    except Exception as e:
        if not isinstance(e, psycopg2.OperationalError):
            console.print(f"[bold red]Database error during save_contact:[/bold red] {e}")
            console.print(traceback.format_exc())

def get_contact(name):
    """Return the context dictionary for a contact, or None."""
    try:
        conn = get_connection()
        with conn:
            with conn.cursor() as cur:
                cur.execute("SELECT context FROM contacts WHERE name = %s", (name,))
                row = cur.fetchone()
                return row[0] if row else None
    except Exception as e:
        if not isinstance(e, psycopg2.OperationalError):
            console.print(f"[bold red]Database error during get_contact:[/bold red] {e}")
            console.print(traceback.format_exc())
        return None

def save_nudge_log(task_id, nudge_type):
    """Log a nudge firing to prevent duplicates on same day."""
    try:
        conn = get_connection()
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO nudge_log (task_id, nudge_type) VALUES (%s, %s)",
                    (str(task_id), nudge_type)
                )
    except Exception as e:
        if not isinstance(e, psycopg2.OperationalError):
            console.print(f"[bold red]Database error during save_nudge_log:[/bold red] {e}")
            console.print(traceback.format_exc())

def was_nudged_today(task_id):
    """Check if task was already nudged today (since 00:00 local time)."""
    try:
        from datetime import datetime, date
        conn = get_connection()
        with conn:
            with conn.cursor() as cur:
                today_start = datetime.combine(date.today(), datetime.min.time())
                cur.execute(
                    """
                    SELECT COUNT(*) FROM nudge_log
                    WHERE task_id = %s AND fired_at >= %s
                    """,
                    (str(task_id), today_start)
                )
                row = cur.fetchone()
                return row[0] > 0 if row else False
    except Exception as e:
        if not isinstance(e, psycopg2.OperationalError):
            console.print(f"[bold red]Database error during was_nudged_today:[/bold red] {e}")
            console.print(traceback.format_exc())
        return False
