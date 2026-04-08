# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Common commands

### Setup (from repo root)
```bash
cd pa
python -m venv .venv

# Windows
.venv\Scripts\activate

# macOS/Linux
source .venv/bin/activate

pip install -r requirements.txt
```

### Run the assistant
```bash
cd pa
python -m assistant
```

### Validate PostgreSQL connectivity
```bash
cd pa
python test_db.py
```

### Build, lint, and tests
- Build: no build system is configured.
- Lint: no lint command is configured.
- Tests: no automated test suite is configured.
- Run a single test: not applicable (no test suite in this repo).

## High-level architecture

The codebase is a modular Python CLI assistant centered on one REPL loop that routes slash commands to feature handlers and routes normal messages to an LLM orchestrator.

### Runtime flow (entrypoint to execution)
1. `pa/assistant/__main__.py` starts the package and calls `assistant.core.main.main()`.
2. `pa/assistant/core/main.py` performs startup wiring (config, DB init, scheduler, integrations, plugin loading), then runs the interactive prompt loop.
3. Input is routed through `process_input()` in `core/main.py`:
   - slash commands -> command handlers
   - normal messages -> plugin broadcast + `core/orchestrator.py` chat call
4. Command parsing/alias/macro resolution is in `pa/assistant/core/commands.py`, with alias/macro state stored in `pa/commands.yaml`.

### Layering model
- `assistant/core/*`: app lifecycle, command parsing, chat orchestration, plugin loading, DB schema/bootstrap.
- `assistant/core/handlers/*`: command-facing adapters (`/tasks`, `/email`, `/workflow`, `/telegram`, etc.).
- `assistant/features/*`: domain logic (briefing, scheduler, knowledge, habits/goals/journal, workflows, task services).
- `assistant/integrations/*`: external API integrations (Google Calendar/Gmail, Slack, Telegram, web search).
- `assistant/utils/*`: shared utilities (display/config loading, time parsing, voice).

### Persistence architecture (important split)
- PostgreSQL (`assistant/core/memory.py`) stores conversation history, preferences, reminders, journal/habit/goal/workflow tables, and scheduler-related logs.
- Tasks/projects are **not** in PostgreSQL: they are local Markdown files managed by `assistant/features/task_store.py`:
  - `pa/data/tasks/tasks.md`
  - `pa/data/tasks/projects.md`
  - `pa/data/tasks/archive.md`
  - `pa/data/tasks/.timer.json`
- Knowledge base is local vector storage (`assistant/features/knowledge.py`) using ChromaDB under `pa/data/knowledge`.

### Scheduling and automation
- `assistant/features/scheduler.py` uses APScheduler with PostgreSQL job store.
- Scheduler bootstraps recurring jobs for reminders, deadline nudges, timer warnings, VIP email checks, habit reminders, daily brief/EOD, workflow checks, and weekly reporting.
- Workflow engine lives in `assistant/features/workflows.py` and executes trigger/action rules persisted in the `workflows` and `workflow_logs` tables.

### Plugin system
- `assistant/core/plugin_system.py` auto-discovers Python plugins in `pa/assistant/plugins/*.py` (excluding `__init__.py` and `_*.py`).
- Plugin commands are merged into the command list at runtime.
- Unknown slash commands are offered to plugins before falling back to a placeholder message.

## Integration and config notes

- Main runtime config is `pa/config.yaml` (loaded through `assistant.utils.display.get_config`).
- Google OAuth files are expected in `pa/data/credentials.json` and `pa/data/token.json`.
- Startup is strict for Groq key + PostgreSQL connectivity; most other integrations are non-fatal and report status at boot.
- `pa/README.md` is the most detailed feature/command reference; root `README.md` is a shorter overview.

## Instruction files check

- No `.cursor/rules/`, `.cursorrules`, or `.github/copilot-instructions.md` files were found in this repository.