"""Local vector knowledge base using ChromaDB and sentence-transformers."""

from pathlib import Path
from datetime import datetime
from uuid import uuid4
from typing import Dict, List, Optional, Any
import importlib
import json

from rich.console import Console

console = Console()

# Project paths
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
KB_DIR = PROJECT_ROOT / "data" / "knowledge"

# Module-level runtime objects
KB_AVAILABLE = False
_client = None
_model = None
_notes_collection = None
_research_collection = None

# Note dict structure used across the app:
# {
#   id: str (uuid4),
#   title: str,
#   content: str,
#   source: str or None,
#   tags: list,
#   collection: str ("notes" or "research"),
#   created_at: datetime,
#   word_count: int,
# }


def _warn_kb_unavailable(reason: str) -> None:
    """Print a non-fatal warning when knowledge base is unavailable."""
    console.print(
        "[bold yellow]Knowledge base unavailable:[/bold yellow] "
        f"[dim]{reason}[/dim]"
    )


def _bootstrap() -> None:
    """Initialize Chroma persistent client, embedding model, and collections."""
    global KB_AVAILABLE, _client, _model, _notes_collection, _research_collection

    try:
        chromadb = importlib.import_module("chromadb")
        sentence_transformers = importlib.import_module("sentence_transformers")
        SentenceTransformer = sentence_transformers.SentenceTransformer

        KB_DIR.mkdir(parents=True, exist_ok=True)

        _client = chromadb.PersistentClient(path=str(KB_DIR))
        _model = SentenceTransformer("all-MiniLM-L6-v2")

        _notes_collection = _client.get_or_create_collection(name="notes")
        _research_collection = _client.get_or_create_collection(name="research")

        KB_AVAILABLE = True
    except ImportError as e:
        KB_AVAILABLE = False
        _warn_kb_unavailable(f"missing dependency: {e}")
    except Exception as e:
        KB_AVAILABLE = False
        _warn_kb_unavailable(str(e))


def _truncate_for_embedding(text: str) -> str:
    """Truncate text to approximately 512 model tokens before embedding."""
    if not text:
        return ""

    if _model is None:
        return text

    try:
        tokenizer = getattr(_model, "tokenizer", None)
        if tokenizer is None:
            # Conservative fallback if tokenizer is not exposed.
            return " ".join(str(text).split()[:512])

        encoded = tokenizer(
            str(text),
            truncation=True,
            max_length=512,
            return_tensors="pt",
        )
        input_ids = encoded.get("input_ids")
        if input_ids is None:
            return " ".join(str(text).split()[:512])

        return tokenizer.decode(input_ids[0], skip_special_tokens=True)
    except Exception:
        # Last-resort fallback keeps behavior non-fatal.
        return " ".join(str(text).split()[:512])


def embed(text: str) -> list:
    """Return embedding vector for text using local sentence-transformers model."""
    if not KB_AVAILABLE or _model is None:
        return []

    try:
        truncated = _truncate_for_embedding(text)
        vectors = _model.encode([truncated], normalize_embeddings=True)
        if hasattr(vectors, "tolist"):
            return vectors[0].tolist()
        return list(vectors[0])
    except Exception as e:
        _warn_kb_unavailable(f"embedding failed: {e}")
        return []


def init_knowledge_base() -> bool:
    """Verify collections exist and return whether the KB is available."""
    global KB_AVAILABLE, _notes_collection, _research_collection

    if not KB_AVAILABLE:
        return False

    try:
        _notes_collection = _client.get_or_create_collection(name="notes")
        _research_collection = _client.get_or_create_collection(name="research")
        return True
    except Exception as e:
        KB_AVAILABLE = False
        _warn_kb_unavailable(f"init failed: {e}")
        return False


def get_kb_stats() -> dict:
    """Return collection counts and on-disk size in MB."""
    if not KB_AVAILABLE:
        return {
            "notes_count": 0,
            "research_count": 0,
            "total_size_mb": 0.0,
        }

    try:
        notes_count = int(_notes_collection.count()) if _notes_collection else 0
        research_count = int(_research_collection.count()) if _research_collection else 0

        total_bytes = 0
        if KB_DIR.exists():
            for path in KB_DIR.rglob("*"):
                if path.is_file():
                    total_bytes += path.stat().st_size

        total_size_mb = round(total_bytes / (1024 * 1024), 3)

        return {
            "notes_count": notes_count,
            "research_count": research_count,
            "total_size_mb": total_size_mb,
        }
    except Exception:
        return {
            "notes_count": 0,
            "research_count": 0,
            "total_size_mb": 0.0,
        }


def _get_collection(name: str):
    """Return collection object by logical name."""
    if name == "research":
        return _research_collection
    return _notes_collection


def _serialize_tags(tags: Optional[list]) -> str:
    """Store tags as JSON string for Chroma metadata compatibility."""
    return json.dumps(list(tags or []), ensure_ascii=True)


def _deserialize_tags(value: Any) -> list:
    """Restore tags list from metadata representation."""
    if value is None:
        return []
    if isinstance(value, list):
        return [str(tag) for tag in value]
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
            if isinstance(parsed, list):
                return [str(tag) for tag in parsed]
        except Exception:
            # Fallback to comma split for legacy values.
            return [part.strip() for part in value.split(",") if part.strip()]
    return []


def _to_note_dict(note_id: str, document: str, metadata: dict, similarity: Optional[float] = None) -> dict:
    """Build canonical note dict from Chroma row."""
    created_raw = metadata.get("created_at")
    created_at = created_raw
    try:
        if isinstance(created_raw, str):
            created_at = datetime.fromisoformat(created_raw)
    except Exception:
        created_at = created_raw

    note = {
        "id": note_id,
        "title": str(metadata.get("title") or "Untitled"),
        "content": document or "",
        "source": metadata.get("source"),
        "tags": _deserialize_tags(metadata.get("tags")),
        "collection": str(metadata.get("collection") or "notes"),
        "created_at": created_at,
        "word_count": int(metadata.get("word_count") or len((document or "").split())),
    }
    if similarity is not None:
        note["similarity"] = similarity
    return note


def _make_similarity(distance: Any) -> float:
    """Convert Chroma distance to a bounded similarity score [0, 1]."""
    try:
        dist = float(distance)
        # Cosine distance is usually 0..2; this yields 1 for identical and 0 for far.
        score = 1.0 - (dist / 2.0)
        return round(max(0.0, min(1.0, score)), 4)
    except Exception:
        return 0.0


def save_note(title: str, content: str, tags=None, source: str = "manual") -> Optional[dict]:
    """Save a note into the notes collection with embedding and metadata."""
    if not KB_AVAILABLE:
        return None

    collection = _get_collection("notes")
    if collection is None:
        return None

    note_id = str(uuid4())
    text = str(content or "")
    note_title = str(title or "Untitled")
    now = datetime.now()
    metadata = {
        "title": note_title,
        "source": str(source) if source is not None else None,
        "tags": _serialize_tags(tags),
        "collection": "notes",
        "created_at": now.isoformat(),
        "word_count": len(text.split()),
    }

    vector = embed(f"{note_title}\n\n{text}")
    try:
        collection.add(
            ids=[note_id],
            documents=[text],
            embeddings=[vector] if vector else None,
            metadatas=[metadata],
        )
    except Exception:
        return None

    return _to_note_dict(note_id, text, metadata)


def save_research(title: str, content: str, url: Optional[str] = None, tags=None) -> Optional[dict]:
    """Save research content into the research collection with embedding and metadata."""
    if not KB_AVAILABLE:
        return None

    collection = _get_collection("research")
    if collection is None:
        return None

    note_id = str(uuid4())
    text = str(content or "")
    note_title = str(title or "Untitled")
    now = datetime.now()
    metadata = {
        "title": note_title,
        "source": str(url) if url else None,
        "tags": _serialize_tags(tags),
        "collection": "research",
        "created_at": now.isoformat(),
        "word_count": len(text.split()),
    }

    vector = embed(f"{note_title}\n\n{text}")
    try:
        collection.add(
            ids=[note_id],
            documents=[text],
            embeddings=[vector] if vector else None,
            metadatas=[metadata],
        )
    except Exception:
        return None

    return _to_note_dict(note_id, text, metadata)


def search_knowledge(query: str, n_results: int = 5, collection: Optional[str] = None) -> list:
    """Semantic search over notes/research collections ranked by similarity."""
    if not KB_AVAILABLE:
        return []

    query_vector = embed(query)
    if not query_vector:
        return []

    targets = []
    if collection in {"notes", "research"}:
        targets.append(collection)
    else:
        targets.extend(["notes", "research"])

    results = []
    per_collection = max(1, int(n_results))

    for name in targets:
        coll = _get_collection(name)
        if coll is None:
            continue
        try:
            raw = coll.query(
                query_embeddings=[query_vector],
                n_results=per_collection,
                include=["documents", "metadatas", "distances"],
            )
        except Exception:
            continue

        ids = (raw.get("ids") or [[]])[0]
        docs = (raw.get("documents") or [[]])[0]
        metas = (raw.get("metadatas") or [[]])[0]
        dists = (raw.get("distances") or [[]])[0]

        for idx, note_id in enumerate(ids):
            metadata = metas[idx] if idx < len(metas) and metas[idx] else {}
            document = docs[idx] if idx < len(docs) else ""
            similarity = _make_similarity(dists[idx] if idx < len(dists) else None)
            results.append(_to_note_dict(note_id, document, metadata, similarity=similarity))

    results.sort(key=lambda item: item.get("similarity", 0.0), reverse=True)
    return results[: max(1, int(n_results))]


def get_note(note_id: str) -> Optional[dict]:
    """Fetch one note by ID from notes/research collections."""
    if not KB_AVAILABLE:
        return None

    for name in ["notes", "research"]:
        coll = _get_collection(name)
        if coll is None:
            continue
        try:
            raw = coll.get(ids=[note_id], include=["documents", "metadatas"])
        except Exception:
            continue

        ids = raw.get("ids") or []
        if not ids:
            continue
        document = (raw.get("documents") or [""])[0]
        metadata = (raw.get("metadatas") or [{}])[0] or {}
        return _to_note_dict(ids[0], document, metadata)

    return None


def delete_note(note_id: str, collection: str = "notes") -> Optional[bool]:
    """Delete a note by ID from the specified collection."""
    if not KB_AVAILABLE:
        return None

    coll = _get_collection(collection)
    if coll is None:
        return False

    try:
        coll.delete(ids=[note_id])
        return True
    except Exception:
        return False


def list_notes(collection: str = "notes", limit: int = 20, tag: Optional[str] = None) -> list:
    """List recent notes, optionally filtered by tag, sorted by created_at desc."""
    if not KB_AVAILABLE:
        return []

    coll = _get_collection(collection)
    if coll is None:
        return []

    try:
        raw = coll.get(include=["documents", "metadatas"])
    except Exception:
        return []

    ids = raw.get("ids") or []
    docs = raw.get("documents") or []
    metas = raw.get("metadatas") or []

    items = []
    for idx, note_id in enumerate(ids):
        metadata = metas[idx] if idx < len(metas) and metas[idx] else {}
        note_tags = _deserialize_tags(metadata.get("tags"))
        if tag and tag not in note_tags:
            continue
        document = docs[idx] if idx < len(docs) else ""
        items.append(_to_note_dict(note_id, document, metadata))

    def _created_key(item: dict):
        value = item.get("created_at")
        if isinstance(value, datetime):
            return value
        try:
            return datetime.fromisoformat(str(value))
        except Exception:
            return datetime.min

    items.sort(key=_created_key, reverse=True)
    return items[: max(1, int(limit))]


def get_all_tags() -> list:
    """Return all unique tags across notes and research collections."""
    if not KB_AVAILABLE:
        return []

    tags = set()
    for name in ["notes", "research"]:
        coll = _get_collection(name)
        if coll is None:
            continue
        try:
            raw = coll.get(include=["metadatas"])
        except Exception:
            continue
        for metadata in raw.get("metadatas") or []:
            for tag in _deserialize_tags((metadata or {}).get("tags")):
                if tag:
                    tags.add(str(tag))

    return sorted(tags)


def update_note_tags(note_id: str, tags: list, collection: str = "notes") -> Optional[bool]:
    """Update tags metadata for a note in the specified collection."""
    if not KB_AVAILABLE:
        return None

    coll = _get_collection(collection)
    if coll is None:
        return False

    try:
        current = coll.get(ids=[note_id], include=["metadatas"])
        if not (current.get("ids") or []):
            return False
        metadata = (current.get("metadatas") or [{}])[0] or {}
        metadata["tags"] = _serialize_tags(tags)
        coll.update(ids=[note_id], metadatas=[metadata])
        return True
    except Exception:
        return False


def export_knowledge_base(output_path: Optional[str] = None) -> Optional[str]:
    """Export notes and research collections into a Markdown snapshot."""
    if not KB_AVAILABLE:
        return None

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    if output_path:
        export_path = Path(output_path)
    else:
        export_dir = PROJECT_ROOT / "data" / "exports"
        export_dir.mkdir(parents=True, exist_ok=True)
        export_path = export_dir / f"kb_export_{timestamp}.md"

    notes = list_notes(collection="notes", limit=100000)
    research = list_notes(collection="research", limit=100000)

    try:
        with open(export_path, "w", encoding="utf-8") as handle:
            handle.write(f"# Knowledge Base Export\n\n")
            handle.write(f"Generated: {datetime.now().isoformat()}\n\n")

            handle.write("## Notes\n\n")
            if notes:
                for item in notes:
                    created_at = item.get("created_at")
                    created_label = created_at.isoformat() if isinstance(created_at, datetime) else str(created_at)
                    handle.write(f"### {item.get('title', 'Untitled')}\n")
                    handle.write(f"- ID: {item.get('id')}\n")
                    handle.write(f"- Collection: {item.get('collection')}\n")
                    handle.write(f"- Source: {item.get('source')}\n")
                    handle.write(f"- Created: {created_label}\n")
                    handle.write(f"- Tags: {', '.join(item.get('tags', []))}\n")
                    handle.write(f"- Word Count: {item.get('word_count', 0)}\n\n")
                    handle.write(f"{item.get('content', '')}\n\n")
            else:
                handle.write("No notes found.\n\n")

            handle.write("## Research\n\n")
            if research:
                for item in research:
                    created_at = item.get("created_at")
                    created_label = created_at.isoformat() if isinstance(created_at, datetime) else str(created_at)
                    handle.write(f"### {item.get('title', 'Untitled')}\n")
                    handle.write(f"- ID: {item.get('id')}\n")
                    handle.write(f"- Collection: {item.get('collection')}\n")
                    handle.write(f"- Source: {item.get('source')}\n")
                    handle.write(f"- Created: {created_label}\n")
                    handle.write(f"- Tags: {', '.join(item.get('tags', []))}\n")
                    handle.write(f"- Word Count: {item.get('word_count', 0)}\n\n")
                    handle.write(f"{item.get('content', '')}\n\n")
            else:
                handle.write("No research entries found.\n\n")
    except Exception:
        return None

    return str(export_path)


# Bootstrap on import and keep failures non-fatal.
_bootstrap()
