import uuid
from pathlib import Path
from veriforge_shared.security import has_secret, redact
from veriforge_shared.store import Store


class Memory:
    """Project memory: keyword recall over the store (PostgreSQL in Compose, JSON locally)."""
    def __init__(self, store: Store): self.store = store

    def recall(self, project_id: str, query: str, limit: int = 8) -> list[dict]:
        words = set(query.lower().split())
        self.store.load()
        hits = [m for m in self.store.memories if m["project_id"] == project_id]
        return sorted(hits, key=lambda m: (m.get("pinned", False), len(words & set(m["text"].lower().split()))), reverse=True)[:limit]

    def remember(self, project_id: str, kind: str, text: str, pinned: bool = False) -> dict:
        if has_secret(text): raise ValueError("Secrets cannot be stored in memory")
        clean, _ = redact(text)
        item = {"id": uuid.uuid4().hex[:12], "project_id": project_id, "kind": kind,
                "text": clean, "pinned": pinned, "confidence": 0.8}
        return self.store.add_memory(item)

    def project_file(self, root: Path) -> str:
        path = root / ".veriforge" / "memory.md"
        return path.read_text(errors="ignore") if path.exists() else ""
