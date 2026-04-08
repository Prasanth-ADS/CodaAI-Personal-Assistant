"""Display utilities for terminal output and configuration loading."""

import os
import sys
import yaml
from pathlib import Path
from dotenv import load_dotenv
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

console = Console()

_config = None

def get_config():
    """Load config.yaml from project root and validate required keys."""
    global _config
    if _config is not None:
        return _config

    config_path = Path(__file__).parent.parent.parent / 'config.yaml'
    env_path = config_path.parent.parent / '.env'
    load_dotenv(env_path)

    try:
        with open(config_path, 'r') as f:
            _config = yaml.safe_load(f) or {}
    except Exception as e:
        console.print(f"[bold red]Error loading config.yaml:[/bold red] {e}")
        sys.exit(1)

    groq_key = os.getenv("GROQ_API_KEY", "").strip()
    if groq_key:
        _config["groq_api_key"] = groq_key

    return _config

def print_user(text):
    """Print user input in a bold cyan panel with 'You' prefix."""
    console.print(Panel(f"[bold cyan]{text}[/bold cyan]", title="You", border_style="cyan"))

def print_assistant(text):
    """Print assistant output in a purple panel."""
    console.print(Panel(text, title="Assistant", border_style="purple"))

def print_error(text):
    """Print error message in red."""
    console.print(f"[bold red]Error:[/bold red] [red]{text}[/red]")

def print_success(text):
    """Print success message in green."""
    console.print(f"[bold green]✓ {text}[/bold green]")

def print_info(text):
    """Print info message in dim white."""
    if isinstance(text, str):
        console.print(f"[dim white]{text}[/dim white]")
    else:
        console.print(text)

def print_command_list(commands: dict):
    """Print command list as a rich Table."""
    table = Table(title="Available Commands")
    table.add_column("Command", style="cyan", no_wrap=True)
    table.add_column("Description", style="white")

    for cmd, desc in commands.items():
        table.add_row(cmd, desc)

    console.print(table)

def print_db_status(connected: bool):
    """Print Postgres DB connection status."""
    if connected:
        console.print("[bold green]PostgreSQL connected[/bold green]")
    else:
        console.print("[bold red]PostgreSQL disconnected[/bold red]")
