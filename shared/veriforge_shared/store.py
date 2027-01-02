"""PostgreSQL store when DATABASE_URL is set (Docker Compose); JSON file otherwise."""
import json, threading
from pathlib import Path
from .config import settings
from .models import Project, Task

SCHEMA = """
CREATE EXTENSION IF NOT EXISTS vector;
CREATE SCHEMA IF NOT EXISTS api; CREATE SCHEMA IF NOT EXISTS agent;
CREATE SCHEMA IF NOT EXISTS indexing; CREATE SCHEMA IF NOT EXISTS evaluation;
CREATE TABLE IF NOT EXISTS api.projects (id TEXT PRIMARY KEY, name TEXT, source TEXT, path TEXT, created_at TIMESTAMPTZ DEFAULT now());
CREATE TABLE IF NOT EXISTS agent.tasks (id TEXT PRIMARY KEY, project_id TEXT, prompt TEXT, status TEXT, attempts INT DEFAULT 0,
  events JSONB DEFAULT '[]', patch TEXT, verification JSONB DEFAULT '{}', risky BOOLEAN DEFAULT false, created_at TIMESTAMPTZ DEFAULT now());
ALTER TABLE agent.tasks ADD COLUMN IF NOT EXISTS attempts INT DEFAULT 0;
ALTER TABLE agent.tasks ADD COLUMN IF NOT EXISTS events JSONB DEFAULT '[]';
ALTER TABLE agent.tasks ADD COLUMN IF NOT EXISTS risky BOOLEAN DEFAULT false;
CREATE TABLE IF NOT EXISTS agent.memories (id BIGSERIAL PRIMARY KEY, project_id TEXT, kind TEXT, text TEXT,
  pinned BOOLEAN DEFAULT false, confidence REAL DEFAULT 0.8, created_at TIMESTAMPTZ DEFAULT now());
ALTER TABLE agent.memories ADD COLUMN IF NOT EXISTS confidence REAL DEFAULT 0.8;
CREATE TABLE IF NOT EXISTS indexing.chunks (id BIGSERIAL PRIMARY KEY, project_id TEXT, path TEXT, symbols JSONB,
  preview TEXT, embedding vector(256), sha256 TEXT, UNIQUE (project_id, path));
CREATE INDEX IF NOT EXISTS chunks_project_idx ON indexing.chunks (project_id);
CREATE TABLE IF NOT EXISTS evaluation.runs (id BIGSERIAL PRIMARY KEY, benchmark TEXT, metrics JSONB, created_at TIMESTAMPTZ DEFAULT now());
"""


def connect():
    import psycopg
    return psycopg.connect(settings.database_url, connect_timeout=5)


class Store:
    def __init__(self, path: Path | None = None):
        self.path = path or settings.workspace / "state.json"
        self.db = bool(settings.database_url) and path is None
        self.lock = threading.Lock(); self.projects: dict[str, Project] = {}; self.tasks: dict[str, Task] = {}
        self.memories: list[dict] = []
        if self.db:
            with connect() as conn: conn.execute(SCHEMA)
        self.load()

    def load(self):
        if self.db:
            with connect() as conn:
                self.projects = {r[0]: Project(id=r[0], name=r[1], source=r[2], path=r[3], created_at=str(r[4]))
                                 for r in conn.execute("SELECT id,name,source,path,created_at FROM api.projects")}
                self.tasks = {}
                for r in conn.execute("SELECT id,project_id,prompt,status,attempts,events,patch,verification,risky,created_at FROM agent.tasks"):
                    self.tasks[r[0]] = Task(id=r[0], project_id=r[1], prompt=r[2], status=r[3], attempts=r[4] or 0,
                                            events=r[5] or [], patch=r[6] or "", verification=r[7] or {},
                                            risky=bool(r[8]), created_at=str(r[9]))
                self.memories = [{"id": str(r[0]), "project_id": r[1], "kind": r[2], "text": r[3],
                                  "pinned": r[4], "confidence": r[5]}
                                 for r in conn.execute("SELECT id,project_id,kind,text,pinned,confidence FROM agent.memories ORDER BY id")]
            return
        if not self.path.exists(): return
        data = json.loads(self.path.read_text())
        self.projects = {k: Project(**v) for k, v in data.get("projects", {}).items()}
        self.tasks = {k: Task(**v) for k, v in data.get("tasks", {}).items()}
        self.memories = data.get("memories", [])

    def save(self):
        if self.db:
            with connect() as conn:
                for p in self.projects.values():
                    conn.execute("INSERT INTO api.projects (id,name,source,path) VALUES (%s,%s,%s,%s) "
                                 "ON CONFLICT (id) DO UPDATE SET name=EXCLUDED.name,source=EXCLUDED.source,path=EXCLUDED.path",
                                 (p.id, p.name, p.source, p.path))
                for t in self.tasks.values():
                    conn.execute("INSERT INTO agent.tasks (id,project_id,prompt,status,attempts,events,patch,verification,risky) "
                                 "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (id) DO UPDATE SET status=EXCLUDED.status,"
                                 "attempts=EXCLUDED.attempts,events=EXCLUDED.events,patch=EXCLUDED.patch,"
                                 "verification=EXCLUDED.verification,risky=EXCLUDED.risky,prompt=EXCLUDED.prompt",
                                 (t.id, t.project_id, t.prompt, t.status, t.attempts, json.dumps(t.events),
                                  t.patch, json.dumps(t.verification), t.risky))
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        data = {"projects": {k: vars(v) for k, v in self.projects.items()},
                "tasks": {k: v.public() for k, v in self.tasks.items()}, "memories": self.memories}
        self.path.write_text(json.dumps(data, indent=2))

    def add_project(self, project: Project) -> Project:
        with self.lock: self.projects[project.id] = project; self.save()
        return project

    def delete_project(self, project_id: str) -> Project | None:
        with self.lock:
            project = self.projects.pop(project_id, None)
            self.memories = [m for m in self.memories if m["project_id"] != project_id]
            if self.db:
                with connect() as conn:
                    conn.execute("DELETE FROM agent.memories WHERE project_id=%s", (project_id,))
                    conn.execute("DELETE FROM indexing.chunks WHERE project_id=%s", (project_id,))
                    conn.execute("DELETE FROM api.projects WHERE id=%s", (project_id,))
            self.save()
        return project

    def add_task(self, task: Task) -> Task:
        with self.lock: self.tasks[task.id] = task; self.save()
        return task

    def update_task(self, task: Task) -> Task:
        with self.lock: self.tasks[task.id] = task; self.save()
        return task

    def add_memory(self, item: dict) -> dict:
        with self.lock:
            if self.db:
                with connect() as conn:
                    row = conn.execute("INSERT INTO agent.memories (project_id,kind,text,pinned,confidence) "
                                       "VALUES (%s,%s,%s,%s,%s) RETURNING id",
                                       (item["project_id"], item["kind"], item["text"],
                                        item.get("pinned", False), item.get("confidence", 0.8))).fetchone()
                item = {**item, "id": str(row[0])}
            self.memories.append(item)
            if not self.db: self.save()
        return item

    def delete_memory(self, memory_id: str) -> None:
        with self.lock:
            self.memories = [m for m in self.memories if str(m["id"]) != str(memory_id)]
            if self.db:
                with connect() as conn:
                    conn.execute("DELETE FROM agent.memories WHERE id::text=%s", (str(memory_id),))
            else: self.save()
