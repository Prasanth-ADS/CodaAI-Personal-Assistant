An intelligent CLI personal assistant with calendar integration, smart scheduling, reminders, and morning briefings built on Groq's LLM and Google Calendar API.

## Features

### Phase 1
- **Chat Interface**: Natural language conversations with context memory
- **Message History**: Persistent conversation storage in PostgreSQL
- **Preferences & Contacts**: Store user preferences and contact information
- **Command Aliases & Macros**: Create shortcuts and automation sequences
- **Session Export**: Export conversations to Markdown files

### Phase 2 (Calendar & Scheduling)
- **Google Calendar Integration**: Read/write calendar events with OAuth2 authentication
- **Smart Scheduling**: Suggest meeting times, detect conflicts, add travel buffers
- **Natural Reminders**: Set reminders in human-friendly language ("tomorrow at 3pm")
- **Morning Briefing**: Daily calendar summary with agenda and availability
- **Persistent Scheduler**: APScheduler with PostgreSQL job store for reliable reminders

### Phase 3 (Task Management)
- **Notion Integration**: Read/write tasks and projects to Notion database
- **Local Fallback**: Markdown-based task storage when Notion unavailable
- **Backend-Agnostic Router**: Seamless switching between Notion and local storage
- **Task Operations**: Create, complete, search, and organize tasks by project
- **Deadline Nudges**: Daily automatic reminders for overdue and due-today tasks
- **Meeting Processor**: Extract action items from meeting notes via Groq
- **End-of-Day Summary**: Track productivity and plan for tomorrow
- **Project Management**: View tasks grouped by project with progress tracking

### Phase 4 (Email Intelligence)
- **Gmail Integration**: Read/send Gmail with OAuth2 and separate token storage
- **Email Digest**: Prioritized unread triage with urgency scoring
- **Reply Drafts**: AI-generated formal, friendly, and brief response options
- **Follow-up Detection**: Find sent emails likely needing follow-up
- **VIP Monitoring**: Track important senders and surface alerts during working hours

## Prerequisites

- Python 3.8+
- PostgreSQL 12+
- Google Calendar API credentials (for Phase 2)

## Gmail Setup (Phase 4)

- Enable Gmail API in Google Cloud Console (same project as Calendar)
- Add Gmail scopes to OAuth2 consent screen
- First run: /email triggers browser auth
- Separate token file: data/gmail_token.json

## Installation

### 1. Clone and Setup Python Environment

```bash
cd pa
python -m venv .venv

# Windows
.venv\Scripts\activate
# macOS/Linux
source .venv/bin/activate

pip install -r requirements.txt
```

### 2. Configure PostgreSQL

```bash
# Create database and user
psql -U postgres
CREATE DATABASE pa_assistant;
CREATE USER pa_user WITH PASSWORD 'your_password';
GRANT ALL PRIVILEGES ON DATABASE pa_assistant TO pa_user;
```

### 3. Configure config.yaml

```yaml
groq_api_key: "your_groq_api_key_here"
model: "mixtral-8x7b-32768"
user_name: "Your Name"
timezone: "America/New_York"  # Use pytz timezone name

database:
  host: "localhost"
  port: 5432
  name: "pa_assistant"
  user: "pa_user"
  password: "your_password"

calendar:
  working_hours_start: "09:00"
  working_hours_end: "18:00"
  default_event_duration: 60      # minutes
  travel_buffer_minutes: 30        # auto-add buffer to suggestions
```

### 4. Set Up Google Calendar (Phase 2)

1. Go to [Google Cloud Console](https://console.cloud.google.com/)
2. Create a new project
3. Enable **Google Calendar API**
4. Create OAuth 2.0 credentials (Desktop application)
   - Download JSON credentials
   - Save to `pa/assistant/integrations/credentials.json`
5. First run of `/calendar` will trigger OAuth2 flow (opens browser for consent)
6. Tokens auto-refresh; no manual re-auth needed

## Running the Assistant

```bash
cd pa
python -m assistant
```

Or:
```bash
python pa/assistant/__main__.py
```

On startup, you'll see:
- ✅ Database connection status
- ✅ Google Calendar connection status (if configured)
- ✅ Scheduler status

## Command Reference

### Phase 1 Commands

| Command | Usage | Description |
|---------|-------|-------------|
| `/help` | `/help` | Show all available commands |
| `/history` | `/history` | Display last 20 messages |
| `/memory` | `/memory` | View stored preferences |
| `/export` | `/export` | Export session as Markdown |
| `/clear` | `/clear` | Clear conversation history |
| `/alias` | `/alias /x = /brief` | Create command shortcut |

### Phase 2 Calendar Commands

#### View Calendar

```bash
/calendar today          # Show today's events with summary
/calendar               # Get current day's events
/calendar 2024-01-15    # Events on specific date (YYYY-MM-DD)
/calendar next 7        # Events in next N days
```

**Output:**
- Event titles with times
- Free slots during working hours
- Upcoming events table
- Conflicts/overlaps detected

#### Create Event

```bash
/remind "Team Meeting" "2024-01-15 at 2pm"
/remind "Coffee break" "tomorrow at 3:30pm"
/remind "Project deadline" "next Friday"
```

Uses natural language parsing:
- "tomorrow at 3pm" → 2024-01-15 15:00
- "next Monday" → next Monday 09:00
- "in 2 hours" → now + 2 hours
- Respects timezone from config.yaml

#### Smart Scheduling

```bash
/freeslots Thursday        # Find free slots on Thursday
/freeslots next 3          # Best times in next 3 days
/conflicts 2024-01-15      # Show conflicts on date
```

**Smart Features:**
- Working hours aware (from config)
- Travel buffer auto-added (30 min default)
- Shows busiest vs. free periods
- Suggests optimal meeting time

#### Reminder Management

```bash
/reminders                 # List all active reminders
/schedule "Daily standup"  # Schedule repeating reminder (future)
```

**Reminders:**
- Persistent across app restarts (Postgres + APScheduler)
- Bell notification with message
- Auto-fire at specified time
- View all pending reminders

### Phase 2 Briefing Commands

#### Morning Briefing

```bash
/brief                     # Get morning calendar summary
```

**Displays:**
- 📅 Today's events (time, duration, location)
- ⏭️ Next 3 upcoming events
- ⚠️ Conflicts/overlaps (if any)
- 📊 Weekly overview (7-day table with busiest hours)

### Phase 3 Task Management Commands

#### Task Operations

```bash
/tasks                     # Show overdue + due today tasks
/tasks all                 # List all incomplete tasks
/tasks project Marketing   # Tasks for specific project

/task add "Review PR" due:tomorrow priority:high project:Dev
/task add "Client call" due:"2024-01-20 2pm" priority:medium
/task done "Review PR"     # Mark task as complete
/task find "database"      # Search tasks by title/notes
```

**Task Properties:**
- `due:<datetime>` – When it's due (uses natural language parser)
- `priority:<level>` – high | medium | low (default: medium)  
- `project:<name>` – Project/context grouping
- `tags:<comma,separated>` – Custom tags
- `notes:<details>` – Additional information

#### Project Management

```bash
/projects                  # Show all projects with stats
/projects Marketing        # View tasks in project
```

**Displays:**
- Project name, total tasks, completed, overdue, next due date
- Task count per project
- Due dates and status at-a-glance

#### Task Views

```bash
/overdue                   # Tasks past due (grouped by age)
/eod                       # End-of-day summary
```

**Overdue Display:**
- Red: Today overdue
- Yellow: Overdue this week
- Other: Older (grouped by days)

**EOD Summary Includes:**
- ✓ Tasks completed today
- ○ Open tasks due today still pending
- 🔝 Top 3 priority tasks for tomorrow
- 💡 Motivational message from Groq

#### Meeting Notes & Action Items

```bash
/meeting                   # Enter meeting processor
```

**Workflow:**
1. Paste meeting notes (Press Enter twice to finish)
2. Groq extracts action items to JSON
3. Auto-filters items assigned to "Me"
4. Creates tasks with due dates
5. Confirm before saving

**Extracted per item:**
- Title (clear and actionable)
- Assignee (or "Me" if unclear)
- Due date (parsed if mentioned, else null)
- Priority (high if urgent language, medium default, low if vague)
- Project/context (if identifiable)

## Phase 4 Commands

- /email
  Example: /email
- /email unread
  Example: /email unread
- /email read <id>
  Example: /email read 18c2a1f0
- /email thread <id>
  Example: /email thread 18c2a1f0
- /reply <id>
  Example: /reply 18c2a1f0
- /followups
  Example: /followups
- /unsubscribe
  Example: /unsubscribe
- /send <to> <subject>
  Example: /send jane@company.com "Status update"
- /vip
  Example: /vip
- /vip add <email> <name>
  Example: /vip add ceo@company.com "CEO"
- /vip remove <email>
  Example: /vip remove ceo@company.com

## Privacy Note

All email processing happens locally via the Gmail API.
No email content is stored permanently - only urgency scores and follow-up flags are kept in PostgreSQL.

## Knowledge Base Setup (Phase 5)

- No external accounts needed - runs fully locally
- First run downloads embedding model (~80MB, one time)
- Storage location: data/knowledge/

## Phase 5 Commands

- /save <note> [#tags]
  Example: /save "Follow up with legal on contract" #work #contract
- /ask <question>
  Example: /ask What did I decide about the Q2 launch date?
- /search <query>
  Example: /search latest SOC 2 compliance updates
- /notes
  Example: /notes
- /notes search <query>
  Example: /notes search launch checklist
- /notes tags
  Example: /notes tags
- /research <topic>
  Example: /research local-first vector databases for personal assistants
- /clip <url>
  Example: /clip https://example.com/article
- /kb stats
  Example: /kb stats
- /kb export
  Example: /kb export

## How /ask works

- The assistant checks the local knowledge base first using semantic search.
- If a high-similarity note is found, it answers directly from your saved knowledge.
- If local context is insufficient, it falls back to web research and summarizes results.
- Web-researched answers are saved back into the knowledge base for future reuse.
- During normal chat, relevant knowledge notes are auto-injected into the system prompt when similarity is high, making replies context-aware by default.

### Notion Setup (Phase 3)

#### Creating the Notion Integration

1. Go to [Notion Developers](https://www.notion.so/my-integrations)
2. Click "New Integration"
3. Name it "Personal Assistant"
4. Set "Associated workspace" to your workspace
5. Copy the "Internal Integration Token" → add to `config.yaml` as `notion.api_key`

#### Creating Task Database

**In Notion:**
1. Create a new database page
2. Name it "Tasks" (or any name)
3. Add these properties:
   - **Title** (text) – Task name
   - **Status** (select) – todo | in_progress | done
   - **Priority** (select) – high | medium | low
   - **Due Date** (date) – When it's due
   - **Project** (relation) → Projects database
   - **Notes** (text) – Additional context
   - **Completed At** (date) – When marked done
   - **Tags** (multi-select) – Custom labels

**Copy database ID:**
- Open database, click the three dots menu
- Copy database ID from URL (between `/` and `?`)
- Add to `config.yaml` as `notion.tasks_database_id`

#### Creating Project Database

**In Notion:**
1. Create a new database page named "Projects"
2. Add these properties:
   - **Title** (text) – Project name
   - **Status** (select) – active | on_hold | completed
   - **Due Date** (date) – Project deadline

**Copy database ID** → add to `config.yaml` as `notion.projects_database_id`

#### Sharing Databases

1. In Notion, open Tasks database
2. Click "Share" button
3. Search for your integration name ("Personal Assistant")
4. Select it and click "Invite"
5. Repeat for Projects database

#### Notion Properties Reference

| Property | Type | Values | Required |
|----------|------|--------|----------|
| Title | text | Any string | ✓ |
| Status | select | todo, in_progress, done | ✓ |
| Priority | select | high, medium, low | ✓ |
| Due Date | date | YYYY-MM-DD | ✗ |
| Project | relation | Link to Projects DB | ✗ |
| Notes | text | Any string | ✗ |
| Completed At | date | YYYY-MM-DD | ✗ (auto) |
| Tags | multi_select | Any values | ✗ |

#### Fallback & Local Storage

If Notion is unavailable, tasks automatically persist to `data/tasks.md`:
- Markdown checkbox format for offline access
- Auto-backup for redundancy
- Syncs back when Notion comes online

**config.yaml:**
```yaml
tasks:
  default_priority: "medium"
  nudge_time: "08:00"
  upcoming_warning_days: 2
  backup_to_markdown: true   # Enable auto-backup
```

#### Deadline Nudges

- **Daily at 08:00**: Automatic reminders for overdue + due-today tasks
- **Color-coded panels**: Red (overdue), Yellow (due today), Blue (upcoming)
- **Prevents duplicates**: Tracks nudge history to avoid repeat alerts on restart
- **Configurable**: Edit `nudge_time` in config.yaml

## Natural Language Examples

### Date Parsing

```
parse_datetime("tomorrow at 3pm")         → Tomorrow 15:00
parse_datetime("next Monday")              → Next Monday 09:00
parse_datetime("in 2 hours")               → Now + 2 hours
parse_datetime("2024-01-15 14:30")         → Jan 15, 2024 14:30
parse_datetime("Friday afternoon")         → Next Friday 13:00
parse_datetime("end of week")              → Friday 17:00
```

### Duration Parsing

```
parse_duration("1 hour")                   → 60 minutes
parse_duration("30 minutes")               → 30 minutes
parse_duration("2.5 hours")                → 150 minutes
parse_duration("45m")                      → 45 minutes
```

## Architecture

```
pa/
├── assistant/
│   ├── core/
│   │   ├── main.py              # Entry point, REPL, command dispatch
│   │   ├── commands.py          # Command parsing, handlers, routing
│   │   ├── orchestrator.py      # Groq LLM integration
│   │   ├── memory.py            # PostgreSQL persistence layer
│   │   └── __init__.py
│   ├── integrations/
│   │   ├── calendar.py          # Google Calendar API wrapper + smart scheduling
│   │   ├── notion.py            # Notion API integration for tasks/projects
│   │   └── __init__.py
│   ├── features/
│   │   ├── scheduler.py         # APScheduler + PostgreSQL job store + deadline nudges
│   │   ├── briefing.py          # Morning briefing + EOD summary renderables
│   │   ├── task_manager.py      # Backend-agnostic task router
│   │   ├── task_store.py        # Local markdown task persistence (fallback)
│   │   ├── meeting_notes.py     # Groq-based meeting action item extraction
│   │   └── __init__.py
│   ├── utils/
│   │   ├── display.py           # Rich formatting + config loading
│   │   ├── timeparser.py        # Natural language date/time parsing
│   │   └── __init__.py
│   ├── __main__.py              # Module entry point
│   └── __pycache__/
├── data/
│   ├── exports/                 # Session exports (.md)
│   └── tasks.md                 # Local task backup (if Notion unavailable)
├── config.yaml                  # User configuration
├── commands.yaml                # Aliases & macros (auto-generated)
├── requirements.txt             # Python dependencies
└── README.md
```

## Database Schema

### conversations
- `id` SERIAL PRIMARY KEY
- `role` VARCHAR(20) – "user" or "assistant"
- `content` TEXT – message body
- `timestamp` TIMESTAMPTZ – auto-generated

### preferences
- `key` VARCHAR(100) PRIMARY KEY
- `value` TEXT
- `updated_at` TIMESTAMPTZ

### contacts
- `id` SERIAL PRIMARY KEY
- `name` VARCHAR(200) UNIQUE
- `context` JSONB – flexible metadata
- `updated_at` TIMESTAMPTZ

### reminders
- `id` SERIAL PRIMARY KEY
- `message` TEXT NOT NULL
- `remind_at` TIMESTAMPTZ NOT NULL
- `created_at` TIMESTAMPTZ DEFAULT NOW()
- `fired` BOOLEAN DEFAULT FALSE

### nudge_log
- `id` SERIAL PRIMARY KEY
- `task_id` VARCHAR(100) – Task identifier
- `nudge_type` VARCHAR(20) – "overdue" | "due_today" | "upcoming"
- `fired_at` TIMESTAMPTZ DEFAULT NOW() – When nudge fired

## Configuration Reference

### timezone
IANA timezone identifier from pytz. Affects:
- Calendar event times
- Natural language parsing ("tomorrow" uses this timezone)
- scheduled reminder times

**Common values:**
- `America/New_York` – Eastern Time
- `America/Chicago` – Central Time
- `America/Denver` – Mountain Time
- `America/Los_Angeles` – Pacific Time
- `Europe/London` – GMT/BST
- `Asia/Tokyo` – JST
- See [pytz documentation](https://en.wikipedia.org/wiki/List_of_tz_database_time_zones)

### calendar.working_hours_start / .working_hours_end
24-hour format (HH:MM) to define working hours for `/freeslots` suggestions.

### calendar.default_event_duration
Duration in minutes for suggested meeting slots.

### calendar.travel_buffer_minutes
Auto-add buffer before/after suggested events to account for travel time.

## Troubleshooting

### "Google Calendar not connected" Warning
- First `/calendar` command triggers OAuth2 flow
- Browser window opens for consent
- Token saved to `credentials.json`
- If you changed Google account, delete `credentials.json` and re-run

### Database Connection Failed
- Ensure PostgreSQL is running: `psql -U postgres`
- Check credentials in config.yaml
- Verify database exists: `\l` in psql

### Reminders Not Firing
- APScheduler background job may have crashed
- Check PostgreSQL apscheduler_* tables
- Restart app to reload reminders

### Natural Language Parsing Issues
- Ensure config.yaml `timezone` is set (e.g., "America/New_York")
- Use explicit dates for ambiguous inputs (e.g., "2024-01-15" instead of "next month")

## Dependencies

- **groq** – LLM API for chat
- **google-api-python-client** – Google Calendar API
- **APScheduler** – Background job scheduling
- **SQLAlchemy** – ORM for APScheduler persistence
- **psycopg2-binary** – PostgreSQL adapter
- **dateparser** – Natural language date/time parsing
- **pytz** – Timezone support
- **rich** – Terminal formatting & output
- **pyyaml** – Config file parsing
- **prompt_toolkit** – Interactive CLI

## Future Phases

- **Phase 4**: Email integration (Gmail API)
- **Phase 5**: Meeting preparation (fetch agenda from calendar + web search)
- **Phase 6**: Team availability sync (cross-calendar view)

## License

MIT

## Support

For issues or feature requests, please open a GitHub issue.
