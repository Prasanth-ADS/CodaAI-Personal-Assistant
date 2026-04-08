"""Plugin discovery, loading, and dispatch for assistant extensions."""

import importlib.util
from pathlib import Path

from rich.console import Console

from assistant.utils.display import get_config

console = Console()

PLUGINS_DIR = Path(__file__).resolve().parent.parent / "plugins"
LOADED_PLUGINS = {}


def discover_plugins() -> list:
    """Return plugin file paths under assistant/plugins directory."""
    if not PLUGINS_DIR.exists():
        return []

    paths = []
    for file_path in sorted(PLUGINS_DIR.glob("*.py")):
        name = file_path.name
        if name == "__init__.py" or name.startswith("_"):
            continue
        paths.append(file_path)

    return paths


def load_plugin(plugin_path):
    """Dynamically import a plugin module and run setup(config)."""
    path_obj = Path(plugin_path)

    try:
        module_name = f"assistant.plugins.{path_obj.stem}"
        spec = importlib.util.spec_from_file_location(module_name, path_obj)
        if spec is None or spec.loader is None:
            console.print(f"[bold yellow]Plugin skipped (invalid spec):[/bold yellow] {path_obj.name}")
            return None

        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)

        if not hasattr(module, "PLUGIN_NAME") or not hasattr(module, "handle_command"):
            console.print(f"[bold yellow]Plugin skipped (missing required attributes):[/bold yellow] {path_obj.name}")
            return None

        setup_fn = getattr(module, "setup", None)
        if callable(setup_fn):
            ready = setup_fn(get_config() or {})
            if ready is False:
                console.print(f"[bold yellow]Plugin setup returned False:[/bold yellow] {path_obj.name}")
                return None

        return module
    except Exception as e:
        console.print(f"[bold yellow]Plugin load failed:[/bold yellow] {path_obj.name} ({e})")
        return None


def load_all_plugins() -> dict:
    """Discover and load all plugins; store loaded modules globally."""
    global LOADED_PLUGINS

    loaded = {}
    for plugin_path in discover_plugins():
        module = load_plugin(plugin_path)
        if module is None:
            continue

        plugin_name = str(getattr(module, "PLUGIN_NAME", plugin_path.stem)).strip().lower()
        if not plugin_name:
            plugin_name = plugin_path.stem.lower()
        loaded[plugin_name] = module

    LOADED_PLUGINS = loaded
    return LOADED_PLUGINS


def get_plugin_commands() -> dict:
    """Return merged command map from loaded plugins."""
    commands = {}

    for module in LOADED_PLUGINS.values():
        plugin_cmds = getattr(module, "PLUGIN_COMMANDS", None)
        if isinstance(plugin_cmds, dict):
            commands.update(plugin_cmds)

    return commands


def dispatch_to_plugin(command: str, args: list) -> bool:
    """Dispatch command to plugin that owns it; return handled state."""
    cmd = str(command or "").strip()
    if not cmd:
        return False

    for module in LOADED_PLUGINS.values():
        plugin_cmds = getattr(module, "PLUGIN_COMMANDS", None)
        if not isinstance(plugin_cmds, dict):
            continue
        if cmd not in plugin_cmds:
            continue

        try:
            module.handle_command(cmd, args)
            return True
        except Exception as e:
            plugin_name = getattr(module, "PLUGIN_NAME", module.__name__)
            console.print(f"[bold yellow]Plugin command failed:[/bold yellow] {plugin_name} ({e})")
            return True

    return False


def broadcast_message(message: str) -> None:
    """Call on_message(message) for all loaded plugins that define it."""
    text = str(message or "")
    if not text:
        return

    for module in LOADED_PLUGINS.values():
        on_message = getattr(module, "on_message", None)
        if not callable(on_message):
            continue

        try:
            on_message(text)
        except Exception:
            # Plugin message hooks are best-effort and non-fatal.
            pass
