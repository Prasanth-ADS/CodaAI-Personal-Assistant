"""Web search integration using DuckDuckGo with optional Brave Search upgrade."""

from html.parser import HTMLParser
from urllib.parse import urlparse
from typing import Optional
import importlib

from rich.console import Console

from assistant.utils.display import get_config
from assistant.core.orchestrator import client as groq_client, model as groq_model
from assistant.features import knowledge

console = Console()

BRAVE_SEARCH_URL = "https://api.search.brave.com/res/v1/web/search"


class _HTMLTextExtractor(HTMLParser):
    """Lightweight HTML-to-text extractor using stdlib html.parser."""

    def __init__(self):
        super().__init__()
        self._chunks = []
        self._skip_depth = 0

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style", "noscript"}:
            self._skip_depth += 1

    def handle_endtag(self, tag):
        if tag in {"script", "style", "noscript"} and self._skip_depth > 0:
            self._skip_depth -= 1

    def handle_data(self, data):
        if self._skip_depth == 0 and data and data.strip():
            self._chunks.append(data.strip())

    def get_text(self) -> str:
        return " ".join(self._chunks)


def _get_search_config() -> dict:
    """Return search config block from config.yaml."""
    cfg = get_config().get("search", {})
    return cfg if isinstance(cfg, dict) else {}


def _domain_from_url(url: str) -> str:
    """Extract domain source from URL."""
    try:
        netloc = urlparse(str(url)).netloc.lower()
        if netloc.startswith("www."):
            netloc = netloc[4:]
        return netloc or "unknown"
    except Exception:
        return "unknown"


def _normalize_result(title: str, url: str, snippet: str, published: Optional[str] = None) -> dict:
    """Map provider-specific payload to the project-standard result dict."""
    return {
        "title": str(title or "").strip(),
        "url": str(url or "").strip(),
        "snippet": str(snippet or "").strip(),
        "source": _domain_from_url(url),
        "published": str(published).strip() if published else None,
    }


def _search_duckduckgo(query: str, max_results: int = 5) -> list:
    """Search web with DuckDuckGo via duckduckgo-search library."""
    try:
        duckduckgo_search = importlib.import_module("duckduckgo_search")
        DDGS = duckduckgo_search.DDGS
    except Exception as e:
        console.print(f"[bold yellow]DuckDuckGo search unavailable:[/bold yellow] {e}")
        return []

    cfg = _get_search_config()
    safe_search = bool(cfg.get("safe_search", True))
    ddg_safe = "strict" if safe_search else "off"

    try:
        max_results = max(1, int(max_results))
        results = []
        with DDGS() as ddgs:
            for item in ddgs.text(query, max_results=max_results, safesearch=ddg_safe):
                results.append(
                    _normalize_result(
                        title=item.get("title") or item.get("heading") or "",
                        url=item.get("href") or item.get("url") or "",
                        snippet=item.get("body") or item.get("snippet") or "",
                        published=item.get("date") or item.get("published") or None,
                    )
                )
        return results
    except Exception as e:
        console.print(f"[bold yellow]DuckDuckGo search failed:[/bold yellow] {e}")
        return []


def _search_brave(query: str, max_results: int = 5) -> list:
    """Search web with Brave Search API using POST request."""
    cfg = _get_search_config()
    brave_api_key = cfg.get("brave_api_key")
    if not brave_api_key:
        return []

    try:
        import requests
    except Exception as e:
        console.print(f"[bold yellow]requests unavailable for Brave search:[/bold yellow] {e}")
        return []

    safe_search = bool(cfg.get("safe_search", True))

    headers = {
        "Accept": "application/json",
        "Content-Type": "application/json",
        "X-Subscription-Token": str(brave_api_key),
    }
    payload = {
        "query": query,
        "count": max(1, int(max_results)),
        "safesearch": "strict" if safe_search else "off",
    }

    try:
        response = requests.post(BRAVE_SEARCH_URL, headers=headers, json=payload, timeout=10)
        response.raise_for_status()
        data = response.json() or {}

        web_block = data.get("web") or {}
        raw_results = web_block.get("results") or []

        results = []
        for item in raw_results:
            results.append(
                _normalize_result(
                    title=item.get("title") or "",
                    url=item.get("url") or "",
                    snippet=item.get("description") or item.get("snippet") or "",
                    published=item.get("page_age") or item.get("published") or None,
                )
            )
        return results
    except Exception as e:
        console.print(f"[bold yellow]Brave search failed:[/bold yellow] {e}")
        return []


def search_web(query: str, max_results: int = 5) -> list:
    """Search the web using Brave when configured, otherwise DuckDuckGo."""
    if not query or not str(query).strip():
        return []

    try:
        cfg = _get_search_config()
        brave_api_key = cfg.get("brave_api_key")

        if brave_api_key:
            brave_results = _search_brave(query, max_results=max_results)
            if brave_results:
                return brave_results
            # Optional upgrade: fallback to DuckDuckGo if Brave fails/empty.
            return _search_duckduckgo(query, max_results=max_results)

        return _search_duckduckgo(query, max_results=max_results)
    except Exception as e:
        console.print(f"[bold yellow]Web search failed:[/bold yellow] {e}")
        return []


def fetch_page_content(url: str, max_chars: int = 3000) -> Optional[str]:
    """Fetch URL content and return clean text truncated to max_chars."""
    if not url:
        return None

    try:
        import requests

        response = requests.get(
            url,
            timeout=10,
            headers={
                "User-Agent": "Mozilla/5.0 (compatible; PersonalAssistant/1.0)",
            },
        )
        response.raise_for_status()

        parser = _HTMLTextExtractor()
        parser.feed(response.text)
        text = " ".join(parser.get_text().split())
        if not text:
            return None

        max_chars = max(1, int(max_chars))
        return text[:max_chars]
    except Exception:
        return None


def search_and_summarise(query: str) -> list:
    """Search and enrich top results with fetched page content summary."""
    results = search_web(query, max_results=3)
    if not results:
        return []

    enriched = []
    for result in results:
        page_text = fetch_page_content(result.get("url"), max_chars=3000)
        excerpt = (page_text or "")[:500]
        full_content = (
            f"{result.get('title', '')}\n"
            f"{result.get('snippet', '')}\n"
            f"{excerpt}"
        ).strip()

        item = dict(result)
        item["full_content"] = full_content
        enriched.append(item)

    return enriched


def summarise_search_results(query: str, results: list) -> str:
    """Summarize top search results into a direct answer using Groq."""
    if not query or not results:
        return "No search results available to summarize."

    if not groq_client:
        return "Groq client unavailable. Cannot summarize search results right now."

    try:
        context_parts = []
        for idx, result in enumerate(results[:3], start=1):
            title = str(result.get("title") or "")
            url = str(result.get("url") or "")
            snippet = str(result.get("snippet") or "")
            full_content = str(result.get("full_content") or "")[:1000]
            context_parts.append(
                f"Result {idx}:\n"
                f"Title: {title}\n"
                f"URL: {url}\n"
                f"Snippet: {snippet}\n"
                f"Content: {full_content}"
            )

        context = "\n\n".join(context_parts)
        prompt = (
            "Answer this question based on the search results provided:\n"
            f"Question: {query}\n"
            f"Search Results: {context}\n"
            "Instructions:\n"
            "- Answer directly and concisely\n"
            "- Cite which result(s) you used by mentioning the source domain\n"
            "- If results don't answer the question, say so clearly\n"
            "- Plain text only, no markdown headers"
        )

        response = groq_client.chat.completions.create(
            model=groq_model,
            messages=[{"role": "user", "content": prompt}],
        )
        summary = response.choices[0].message.content if response and response.choices else ""
        return str(summary or "").strip() or "Could not generate a summary from results."
    except Exception as e:
        console.print(f"[bold yellow]Search summarization failed:[/bold yellow] {e}")
        return "Could not summarize search results due to an error."


def research_topic(topic: str, save_to_kb: bool = True) -> dict:
    """Research a topic from web search, summarize it, and optionally store in KB."""
    results = search_and_summarise(topic)
    summary = summarise_search_results(topic, results)

    sources = [
        {
            "title": str(item.get("title") or ""),
            "url": str(item.get("url") or ""),
            "source": str(item.get("source") or _domain_from_url(item.get("url") or "")),
        }
        for item in results
    ]

    saved_to_kb = False
    note_id = None

    if save_to_kb:
        note = knowledge.save_research(
            title=topic,
            content=summary,
            url=(results[0].get("url") if results else None),
            tags=["research", "web"],
        )
        if note:
            saved_to_kb = True
            note_id = note.get("id")

    return {
        "query": str(topic or ""),
        "summary": summary,
        "sources": sources,
        "saved_to_kb": saved_to_kb,
        "note_id": note_id,
    }


def answer_from_kb_first(query: str) -> dict:
    """Answer from knowledge base when confidence is high, else research from web."""
    kb_results = knowledge.search_knowledge(query, n_results=3)
    if kb_results:
        top = kb_results[0]
        similarity = float(top.get("similarity") or 0.0)
        if similarity > 0.75:
            return {
                "query": str(query or ""),
                "summary": str(top.get("content") or ""),
                "sources": [
                    {
                        "title": str(top.get("title") or ""),
                        "url": str(top.get("source") or ""),
                        "source": str(top.get("source") or "knowledge_base"),
                    }
                ],
                "saved_to_kb": False,
                "note_id": str(top.get("id") or "") or None,
                "source": "knowledge_base",
            }

    web_result = research_topic(query, save_to_kb=True)
    web_result["source"] = "web_search"
    return web_result
