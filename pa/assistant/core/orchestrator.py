"""Orchestrator module for managing assistant tasks."""

from datetime import datetime
try:
    import zoneinfo
except ImportError:
    zoneinfo = None

from groq import Groq, AuthenticationError, RateLimitError, APIConnectionError
from assistant.utils.display import get_config, console
from assistant.features import knowledge

config = get_config()
api_key = config.get("groq_api_key", "")
# Fallback logically if empty in case config validator allows it
model = config.get("model", "") or "llama3-70b-8192"
user_name = config.get("user_name", "User")
timezone_str = config.get("timezone", "UTC")

# Configuration validator ensures api_key is present, but fallback gracefully
client = Groq(api_key=api_key) if api_key else None

def get_system_prompt() -> str:
    """Generate the dynamic system prompt."""
    date_str = ""
    try:
        if zoneinfo is not None:
            tz = zoneinfo.ZoneInfo(timezone_str)
            date_str = datetime.now(tz).strftime("%Y-%m-%d %H:%M:%S %Z")
        else:
            date_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S local time")
    except Exception:
         date_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S local time")

    prompt = (
        f"You are a personal productivity assistant. Be concise, direct, and action-oriented.\n"
        f"The user's name is {user_name}.\n"
        f"The current date and time is {date_str}.\n\n"
        "You have access to various tools and integrations (calendar, email, tasks, reminders, "
        "knowledge base, habits, and journal) which will be built in future phases. "
        "Inform the user they can type /help to see all available commands."
    )
    return prompt

def chat(user_message: str, history: list) -> str:
    """
    Takes the conversation history as a list of dicts, appends the user message,
    sends it to Groq API with the system prompt, and returns the response string.
    """
    if not client:
        return "Error: Groq client not initialized. Set GROQ_API_KEY in your environment or .env file."

    system_prompt = get_system_prompt()

    # Phase 5: auto-inject relevant KB context for better grounded answers.
    try:
        kb_cfg = config.get("knowledge", {}) if isinstance(config.get("knowledge", {}), dict) else {}
        auto_inject = bool(kb_cfg.get("auto_inject_context", True))
        max_context_notes = int(kb_cfg.get("max_context_notes", 2) or 2)
        similarity_threshold = 0.70

        if auto_inject:
            kb_hits = knowledge.search_knowledge(user_message, n_results=max(1, max_context_notes))
            if kb_hits and float(kb_hits[0].get("similarity") or 0.0) > similarity_threshold:
                context_lines = []
                for hit in kb_hits[:max_context_notes]:
                    title = str(hit.get("title") or "Untitled")
                    content = str(hit.get("content") or "")[:300]
                    context_lines.append(f"- {title}: {content}")

                if context_lines:
                    context_block = (
                        "Relevant context from user's knowledge base:\n"
                        + "\n".join(context_lines)
                    )
                    system_prompt = f"{context_block}\n\n{system_prompt}"
    except Exception:
        # Context injection is best-effort and must never break chat.
        pass

    messages = [{"role": "system", "content": system_prompt}]
    
    for msg in history:
        messages.append({"role": msg.get("role", "user"), "content": msg.get("content", "")})
        
    messages.append({"role": "user", "content": user_message})

    response_text = ""
    with console.status("[bold green]Thinking...[/bold green]", spinner="dots"):
        try:
            chat_completion = client.chat.completions.create(
                messages=messages,
                model=model,
            )
            response_text = chat_completion.choices[0].message.content
        except AuthenticationError:
            response_text = "Invalid Groq API key. Check GROQ_API_KEY in your environment or .env file."
        except RateLimitError:
            response_text = "Rate limit hit. Please wait a moment."
        except APIConnectionError:
            response_text = "Cannot reach Groq API. Check your internet connection."
        except Exception as e:
            response_text = f"An unexpected error occurred with the API: {str(e)}"

    return response_text
