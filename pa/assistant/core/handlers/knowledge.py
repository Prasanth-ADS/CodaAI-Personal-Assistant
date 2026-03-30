"""Knowledge base and web search command handlers."""

from datetime import datetime

from rich.panel import Panel
from rich.table import Table

from assistant.features import knowledge
from assistant.integrations import search
from assistant.utils.display import console, print_error, print_info, print_success


def _format_created_at(value) -> str:
    """Format created_at values for display."""
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d %H:%M")
    if value is None:
        return "-"

    text = str(value)
    try:
        dt = datetime.fromisoformat(text)
        return dt.strftime("%Y-%m-%d %H:%M")
    except Exception:
        return text[:16]


def _extract_tags(tokens: list) -> tuple:
    """Extract #tags from token list and return (clean_text, tags)."""
    tags = []
    words = []

    for token in tokens:
        token = str(token or "").strip()
        if token.startswith("#") and len(token) > 1:
            tags.append(token[1:])
        else:
            words.append(token)

    content = " ".join([w for w in words if w]).strip()
    return content, tags


def _build_title_from_content(content: str) -> str:
    """Auto-generate a short note title from content."""
    text = str(content or "").strip()
    if not text:
        return "Untitled Note"
    return text[:50]


def _read_multiline_note() -> str:
    """Read multiline note content until two consecutive blank lines."""
    print_info("Enter your note (press Enter twice when done):")

    lines = []
    blank_streak = 0

    while True:
        line = input()
        if line.strip() == "":
            blank_streak += 1
            if blank_streak >= 2:
                break
        else:
            blank_streak = 0
        lines.append(line)

    while lines and lines[-1].strip() == "":
        lines.pop()

    return "\n".join(lines).strip()


def handle_save(args: list):
    """Handle /save command for storing notes in knowledge base."""
    if args:
        content, tags = _extract_tags(args)
        if not content:
            print_error("Nothing to save. Usage: /save <text> [#tag1 #tag2]")
            return

        title = _build_title_from_content(content)
        note = knowledge.save_note(title=title, content=content, tags=tags, source="manual")
        if note:
            print_success("Note saved to knowledge base")
        else:
            print_error("Could not save note. Knowledge base may be unavailable.")
        return

    content = _read_multiline_note()
    if not content:
        print_error("No note content entered.")
        return

    tags_input = input("Tags (space-separated, or press Enter to skip): ").strip()
    tags = [t[1:] if t.startswith("#") else t for t in tags_input.split() if t.strip()]

    title = _build_title_from_content(content)
    note = knowledge.save_note(title=title, content=content, tags=tags, source="manual")
    if note:
        print_success("Note saved to knowledge base")
    else:
        print_error("Could not save note. Knowledge base may be unavailable.")


def handle_ask(args: list):
    """Handle /ask command with KB-first answering."""
    query = " ".join(args).strip()
    if not query:
        print_error("Usage: /ask <query>")
        return

    answer = search.answer_from_kb_first(query)
    if not answer:
        print_info("No results found. Try /search for a broader search")
        return

    summary = str(answer.get("summary") or "").strip()
    if not summary:
        print_info("No results found. Try /search for a broader search")
        return

    source_type = answer.get("source")

    if source_type == "knowledge_base":
        note_id = answer.get("note_id")
        note = knowledge.get_note(note_id) if note_id else None

        similarity = None
        kb_hits = knowledge.search_knowledge(query, n_results=1)
        if kb_hits:
            similarity = kb_hits[0].get("similarity")

        note_title = (note or {}).get("title", "Unknown note")
        note_created = _format_created_at((note or {}).get("created_at"))

        body = summary
        body += f"\n\n[bold cyan]From note:[/bold cyan] {note_title}"
        body += f"\n[bold cyan]Created:[/bold cyan] {note_created}"
        if similarity is not None:
            body += f"\n[bold cyan]Similarity:[/bold cyan] {float(similarity):.2f}"

        console.print(Panel(body, title="From your notes", border_style="cyan"))
        return

    if source_type == "web_search":
        sources = answer.get("sources") or []
        domains = sorted({str(s.get("source") or "unknown") for s in sources if s})

        body = summary
        if domains:
            body += f"\n\n[bold blue]Sources:[/bold blue] {', '.join(domains)}"

        console.print(Panel(body, title="From web search", border_style="blue"))

        if answer.get("saved_to_kb"):
            print_success("Saved to knowledge base for future use")
        return

    print_info("No results found. Try /search for a broader search")


def handle_search(args: list):
    """Handle /search command for quick web result listing."""
    query = " ".join(args).strip()
    if not query:
        print_error("Usage: /search <query>")
        return

    results = search.search_web(query)
    if not results:
        print_info("No search results found.")
        return

    table = Table(title=f"Search Results: {query}", show_header=True, header_style="bold")
    table.add_column("#", style="cyan", width=4)
    table.add_column("Title", style="white")
    table.add_column("Source", style="green", width=24)
    table.add_column("Snippet", style="dim")

    for idx, result in enumerate(results, start=1):
        table.add_row(
            str(idx),
            str(result.get("title") or ""),
            str(result.get("source") or ""),
            str(result.get("snippet") or "")[:140],
        )

    console.print(table)
    print_info("Type /clip <url> to save an article")


def handle_notes(args: list):
    """Handle /notes commands for listing and filtering notes."""
    if not args:
        notes = knowledge.list_notes(collection="notes", limit=10)
        if not notes:
            print_info("No notes found.")
            return

        table = Table(title="Recent Notes", show_header=True, header_style="bold")
        table.add_column("Title", style="white")
        table.add_column("Tags", style="cyan")
        table.add_column("Source", style="green")
        table.add_column("Date", style="magenta")
        table.add_column("Words", style="yellow", justify="right")

        for note in notes:
            table.add_row(
                str(note.get("title") or "Untitled"),
                ", ".join(note.get("tags") or []),
                str(note.get("source") or "-"),
                _format_created_at(note.get("created_at")),
                str(note.get("word_count") or 0),
            )

        console.print(table)
        return

    sub = str(args[0]).lower()

    if sub == "search" and len(args) > 1:
        query = " ".join(args[1:]).strip()
        results = knowledge.search_knowledge(query, n_results=10)
        if not results:
            print_info("No matching notes found.")
            return

        table = Table(title=f"Semantic Results: {query}", show_header=True, header_style="bold")
        table.add_column("Title", style="white")
        table.add_column("Similarity", style="cyan", justify="right")
        table.add_column("Source", style="green")
        table.add_column("Date", style="magenta")

        for note in results:
            table.add_row(
                str(note.get("title") or "Untitled"),
                f"{float(note.get('similarity') or 0.0):.2f}",
                str(note.get("source") or "-"),
                _format_created_at(note.get("created_at")),
            )

        console.print(table)
        return

    if sub == "tags":
        all_notes = knowledge.list_notes(collection="notes", limit=100000)
        all_research = knowledge.list_notes(collection="research", limit=100000)

        counts = {}
        for note in all_notes + all_research:
            for tag in note.get("tags") or []:
                counts[tag] = counts.get(tag, 0) + 1

        if not counts:
            print_info("No tags found.")
            return

        table = Table(title="Tags", show_header=True, header_style="bold")
        table.add_column("Tag", style="cyan")
        table.add_column("Count", style="yellow", justify="right")

        for tag in sorted(counts.keys()):
            table.add_row(tag, str(counts[tag]))

        console.print(table)
        return

    if sub == "tag" and len(args) > 1:
        tagname = str(args[1]).lstrip("#").strip()
        if not tagname:
            print_error("Usage: /notes tag <tagname>")
            return

        notes = knowledge.list_notes(collection="notes", limit=1000, tag=tagname)
        research = knowledge.list_notes(collection="research", limit=1000, tag=tagname)
        combined = notes + research

        if not combined:
            print_info(f"No notes found with tag '{tagname}'.")
            return

        combined.sort(
            key=lambda n: _format_created_at(n.get("created_at")),
            reverse=True,
        )

        table = Table(title=f"Notes tagged: {tagname}", show_header=True, header_style="bold")
        table.add_column("Title", style="white")
        table.add_column("Collection", style="cyan")
        table.add_column("Source", style="green")
        table.add_column("Date", style="magenta")

        for note in combined[:100]:
            table.add_row(
                str(note.get("title") or "Untitled"),
                str(note.get("collection") or "notes"),
                str(note.get("source") or "-"),
                _format_created_at(note.get("created_at")),
            )

        console.print(table)
        return

    print_error("Usage: /notes | /notes search <query> | /notes tags | /notes tag <tagname>")


def handle_research(args: list):
    """Handle /research command for deep web research and KB save."""
    topic = " ".join(args).strip()
    if not topic:
        print_error("Usage: /research <topic>")
        return

    with console.status(f"[bold green]Researching {topic}...[/bold green]", spinner="dots"):
        result = search.research_topic(topic, save_to_kb=True)

    summary = str(result.get("summary") or "").strip()
    if not summary:
        print_info("No research results found.")
        return

    console.print(Panel(summary, title=f"Research: {topic}", border_style="blue"))

    sources = result.get("sources") or []
    if sources:
        table = Table(title="Sources", show_header=True, header_style="bold")
        table.add_column("Title", style="white")
        table.add_column("Source", style="cyan")
        table.add_column("URL", style="dim")

        for src in sources:
            table.add_row(
                str(src.get("title") or ""),
                str(src.get("source") or ""),
                str(src.get("url") or ""),
            )

        console.print(table)

    if result.get("saved_to_kb"):
        print_success("Saved to knowledge base")


def handle_clip(args: list):
    """Handle /clip command to save a web page to research knowledge."""
    if not args:
        print_error("Usage: /clip <url>")
        return

    url = str(args[0]).strip()
    if not url:
        print_error("Usage: /clip <url>")
        return

    with console.status("[bold green]Clipping article...[/bold green]", spinner="dots"):
        content = search.fetch_page_content(url, max_chars=5000)

    if not content:
        print_error("Could not fetch article content.")
        return

    title = url
    try:
        from urllib.parse import urlparse

        parsed = urlparse(url)
        domain = parsed.netloc.replace("www.", "") if parsed.netloc else "web"
        path = parsed.path.strip("/")
        title = f"Clip: {domain}" if not path else f"Clip: {domain}/{path[:40]}"
    except Exception:
        pass

    note = knowledge.save_research(
        title=title,
        content=content,
        url=url,
        tags=["clip", "web"],
    )

    if note:
        print_success("Article saved to knowledge base")
    else:
        print_error("Could not save article to knowledge base")


def handle_export_kb(args: list):
    """Handle /kb export and /kb stats commands."""
    if not args:
        print_error("Usage: /kb export | /kb stats")
        return

    sub = str(args[0]).lower()

    if sub == "export":
        path = knowledge.export_knowledge_base()
        if path:
            print_success(f"Knowledge base exported: {path}")
        else:
            print_error("Could not export knowledge base.")
        return

    if sub == "stats":
        stats = knowledge.get_kb_stats() or {}

        all_notes = knowledge.list_notes(collection="notes", limit=100000)
        all_research = knowledge.list_notes(collection="research", limit=100000)
        counts = {}
        for note in all_notes + all_research:
            for tag in note.get("tags") or []:
                counts[tag] = counts.get(tag, 0) + 1

        top_tags = sorted(counts.items(), key=lambda kv: kv[1], reverse=True)[:5]
        top_tags_text = ", ".join([f"{tag} ({count})" for tag, count in top_tags]) if top_tags else "None"

        body = (
            f"Notes count: {int(stats.get('notes_count') or 0)}\n"
            f"Research count: {int(stats.get('research_count') or 0)}\n"
            f"Total size: {float(stats.get('total_size_mb') or 0.0):.3f} MB\n"
            f"Top tags: {top_tags_text}"
        )
        console.print(Panel(body, title="Knowledge Base Stats", border_style="cyan"))
        return

    print_error("Usage: /kb export | /kb stats")
