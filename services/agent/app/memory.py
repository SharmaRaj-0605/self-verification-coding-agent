from pathlib import Path
from veriforge_shared.security import has_secret, redact
from veriforge_shared.store import Store


class Memory:
    """Working/session/project/codebase/episodic/preference memory facade."""
    def __init__(self, store: Store): self.store = store

    def recall(self, project_id: str, query: str, limit: int = 8) -> list[dict]:
        words = set(query.lower().split())
        hits = [m for m in self.store.memories if m["project_id"] == project_id]
        return sorted(hits, key=lambda m: len(words & set(m["text"].lower().split())), reverse=True)[:limit]

    def remember(self, project_id: str, kind: str, text: str, pinned: bool = False) -> dict:
        clean, _ = redact(text)
        if has_secret(clean): raise ValueError("Secrets cannot be stored in memory")
        item = {"id": str(len(self.store.memories) + 1), "project_id": project_id, "kind": kind,
                "text": clean, "pinned": pinned, "confidence": 0.8}
        self.store.memories.append(item); self.store.save(); return item

    def project_file(self, root: Path) -> str:
        path = root / ".veriforge" / "memory.md"
        return path.read_text(errors="ignore") if path.exists() else ""
