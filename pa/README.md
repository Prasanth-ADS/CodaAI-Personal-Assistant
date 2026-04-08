# PA — Personal Assistant

A modular, highly capable Python CLI personal productivity assistant integrated with the Groq API and PostgreSQL.

## Setup

1. Install PostgreSQL and create a database named `pa_assistant`.
2. Open your PostgreSQL terminal and run:
   ```sql
   CREATE USER pa_user WITH PASSWORD 'yourpassword';
   GRANT ALL PRIVILEGES ON DATABASE pa_assistant TO pa_user;
   ```
3. Install the required Python packages:
   ```bash
   pip install -r requirements.txt
   ```
4. Fill in `config.yaml` with your Groq API key and database credentials:
   ```yaml
   groq_api_key: "your_api_key_here"
   model: "llama3-70b-8192"
   user_name: "Your Name"
   timezone: "America/New_York"
   database:
     host: "localhost"
     port: 5432
     name: "pa_assistant"
     user: "pa_user"
     password: "yourpassword"
   ```
5. Run the assistant:
   ```bash
   python -m assistant
   ```

## Commands

Here are all 20 built-in commands available in the assistant:

- `/help` — Show available commands.
- `/clear` — Clear the terminal screen.
- `/history` — Show conversation history.
- `/memory` — Manage system memory and context.
- `/tasks` — Manage tasks and todos.
- `/calendar` — View and manage calendar events.
- `/email` — Check and send emails.
- `/remind` — Set a reminder.
- `/search` — Search the web or local files.
- `/save` — Save current context or file.
- `/ask` — Ask a specific question.
- `/habit` — Track habits.
- `/mood` — Log mood.
- `/focus` — Enter focus mode.
- `/pomodoro` — Start a pomodoro timer.
- `/weekly` — Generate a weekly report.
- `/brief` — Get a daily briefing.
- `/eod` — End of day summary.
- `/export` — Export data.
- `/macro` — Execute or manage macros.
- `/alias` — Create a command alias.

*(Note: Several features are placeholders for future phases.)*

## Adding your own commands

You can create custom commands using **aliases** and **macros**. These are saved to `commands.yaml`.

### Aliases
An alias acts as a shortcut for another command.
**Usage:**
```
/alias [custom_name] = [target_command]
```

**Example:**
If you want to create a shortcut so `/gm` triggers the daily briefing (`/brief`), you can type:
```
/alias /gm = /brief
```
Now, whenever you type `/gm`, the assistant will resolve it automatically to `/brief`.

### Macros
Macros allow you to string together multiple commands into a single shortcut.
While they can be added programmatically, here is how they look in `commands.yaml`:
```yaml
macros:
  /morning_routine:
    - /clear
    - /brief
    - /tasks
```
Typing `/macro /morning_routine` will sequentially run `/clear`, `/brief`, and `/tasks` automatically.

## Task Management (Phase 3)

No external accounts needed - all tasks stored locally.

### File locations

data/tasks/tasks.md      - all active tasks  
data/tasks/projects.md   - all projects  
data/tasks/archive.md    - completed tasks (auto-archived)  
data/meetings/           - saved meeting notes

### Task format

You can edit `data/tasks/tasks.md` directly using one task per line:

```markdown
- [ ] [id:abcd1234] Finish release notes @work #docs due(2026-03-31T09:00:00) priority(high) tracked(45) created(2026-03-30T18:10:00)
```

Format details:
- `- [ ]` or `- [x]` controls open/done state.
- `[id:...]` is the short task id.
- `@project` sets project.
- `#tag` adds tags.
- `due(...)` sets due datetime.
- `priority(high|medium|low)` sets priority.
- `tracked(...)` stores tracked minutes.
- `created(...)` stores created timestamp.

### Phase 3 Commands

- `/tasks`  
   Example: `/tasks`
- `/tasks list`  
   Example: `/tasks list`
- `/tasks today`  
   Example: `/tasks today`
- `/tasks week`  
   Example: `/tasks week`
- `/tasks project <name>`  
   Example: `/tasks project Launch`
- `/tasks search <query>`  
   Example: `/tasks search invoice`

- `/task add <title> [due:] [priority:] [project:] [#tags]`  
   Example: `/task add Draft roadmap due:tomorrow 9am priority:high project:Strategy #planning`
- `/task done <title>`  
   Example: `/task done Draft roadmap`
- `/task edit <title>`  
   Example: `/task edit Draft roadmap`
- `/task delete <title>`  
   Example: `/task delete Draft roadmap`
- `/task move <title> <status>`  
   Example: `/task move Draft roadmap in_progress`

- `/timer start <task>`  
   Example: `/timer start Draft roadmap`
- `/timer stop`  
   Example: `/timer stop`
- `/timer status`  
   Example: `/timer status`
- `/timer log`  
   Example: `/timer log`

- `/projects`  
   Example: `/projects`
- `/projects add <name>`  
   Example: `/projects add Strategy`
- `/projects <name>`  
   Example: `/projects Strategy`

- `/kanban`  
   Example: `/kanban`
- `/kanban <project>`  
   Example: `/kanban Strategy`

- `/meeting`  
   Example: `/meeting`
- `/meeting history`  
   Example: `/meeting history`

### Editing tasks directly

You can edit `data/tasks/tasks.md` in any text editor.
The assistant reads it fresh on every command - no sync needed.
