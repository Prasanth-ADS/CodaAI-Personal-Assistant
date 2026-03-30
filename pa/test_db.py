#!/usr/bin/env python
"""Test PostgreSQL connection using credentials from config.yaml."""

import sys
from pathlib import Path

try:
    import psycopg2
except ImportError:
    print("Run: pip install psycopg2-binary")
    sys.exit(1)

try:
    import yaml
except ImportError:
    print("Run: pip install pyyaml")
    sys.exit(1)

try:
    from rich.console import Console
except ImportError:
    print("Run: pip install rich")
    sys.exit(1)

console = Console()


def find_config():
    """Find config.yaml, handling both pa/ and root execution."""
    # Try config in current directory first
    current_dir = Path.cwd()
    config_path = current_dir / "config.yaml"
    if config_path.exists():
        return config_path

    # Try parent/pa directory
    pa_dir = current_dir / "pa"
    config_in_pa = pa_dir / "config.yaml"
    if config_in_pa.exists():
        return config_in_pa

    # Try from script location parent
    script_dir = Path(__file__).parent
    config_in_script = script_dir / "config.yaml"
    if config_in_script.exists():
        return config_in_script

    return None


def load_database_config():
    """Load database credentials from config.yaml."""
    config_path = find_config()
    if not config_path:
        console.print("config.yaml not found. Make sure you're running from the pa/ directory.")
        return None

    try:
        with open(config_path, "r") as f:
            config = yaml.safe_load(f) or {}
        db_config = config.get("database", {})
        return db_config
    except Exception as e:
        console.print(f"[red]Error loading config.yaml:[/red] {e}")
        return None


def test_connection():
    """Test PostgreSQL connection and report status."""
    db_config = load_database_config()
    if not db_config:
        return

    host = db_config.get("host", "localhost")
    port = db_config.get("port", 5432)
    name = db_config.get("name", "pa_assistant")
    user = db_config.get("user", "pa_user")
    password = db_config.get("password", "")

    try:
        conn = psycopg2.connect(
            host=host,
            port=port,
            database=name,
            user=user,
            password=password,
        )
        cursor = conn.cursor()

        # Success message
        console.print("[green]PostgreSQL connected successfully![/green]")

        # Server version
        cursor.execute("SELECT version();")
        version = cursor.fetchone()[0]
        console.print(f"[cyan]Server Version:[/cyan] {version}")

        # List tables
        cursor.execute(
            """
            SELECT table_name FROM information_schema.tables
            WHERE table_schema = 'public' ORDER BY table_name;
            """
        )
        tables = [row[0] for row in cursor.fetchall()]

        if tables:
            console.print(f"\n[cyan]Tables in '{name}':[/cyan]")
            for table_name in tables:
                cursor.execute(f"SELECT COUNT(*) FROM {table_name};")
                row_count = cursor.fetchone()[0]
                console.print(f"  • {table_name}: {row_count} rows")
        else:
            console.print(f"\n[yellow]No tables found in '{name}'[/yellow]")

        cursor.close()
        conn.close()

    except psycopg2.OperationalError as e:
        error_msg = str(e)
        console.print(f"\n[red]Connection Error:[/red] {error_msg}")

        # Provide targeted fix suggestions
        if "password authentication failed" in error_msg.lower():
            console.print(
                "[yellow]Fix:[/yellow] Check password in config.yaml. "
                "Run in psql: ALTER USER pa_user WITH PASSWORD 'newpass';"
            )
        elif "database does not exist" in error_msg.lower():
            console.print("[yellow]Fix:[/yellow] Run in psql: CREATE DATABASE pa_assistant;")
        elif "connection refused" in error_msg.lower():
            console.print(
                "[yellow]Fix:[/yellow] PostgreSQL is not running. Start it first."
            )
        else:
            console.print(f"[yellow]Raw Error:[/yellow] {error_msg}")

    except Exception as e:
        console.print(f"[red]Unexpected Error:[/red] {e}")


if __name__ == "__main__":
    test_connection()
