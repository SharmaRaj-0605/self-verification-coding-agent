from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from uuid import uuid4


def now() -> str:
    return datetime.now(UTC).isoformat()


@dataclass
class Project:
    name: str
    source: str
    path: str
    id: str = field(default_factory=lambda: uuid4().hex)
    created_at: str = field(default_factory=now)


@dataclass
class Task:
    project_id: str
    prompt: str
    id: str = field(default_factory=lambda: uuid4().hex)
    status: str = "queued"
    attempts: int = 0
    events: list[dict] = field(default_factory=list)
    patch: str = ""
    verification: dict = field(default_factory=dict)
    risky: bool = False
    created_at: str = field(default_factory=now)

    def event(self, kind: str, message: str, **data) -> None:
        self.events.append({"kind": kind, "message": message, "at": now(), **data})

    def public(self) -> dict:
        return asdict(self)
