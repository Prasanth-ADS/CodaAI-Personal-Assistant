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
