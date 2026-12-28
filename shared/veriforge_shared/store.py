"""Small JSON store for local/demo mode; PostgreSQL schemas ship in infra/postgres."""
import json, threading
from pathlib import Path
from .config import settings
from .models import Project, Task


class Store:
    def __init__(self, path: Path | None = None):
        self.path = path or settings.workspace / "state.json"
        self.lock = threading.Lock(); self.projects: dict[str, Project] = {}; self.tasks: dict[str, Task] = {}
        self.memories: list[dict] = []; self.load()

    def load(self):
        if not self.path.exists(): return
        data = json.loads(self.path.read_text())
        self.projects = {k: Project(**v) for k, v in data.get("projects", {}).items()}
        self.tasks = {k: Task(**v) for k, v in data.get("tasks", {}).items()}
        self.memories = data.get("memories", [])

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        data = {"projects": {k: vars(v) for k, v in self.projects.items()},
                "tasks": {k: v.public() for k, v in self.tasks.items()}, "memories": self.memories}
        self.path.write_text(json.dumps(data, indent=2))

    def add_project(self, project: Project) -> Project:
        with self.lock: self.projects[project.id] = project; self.save()
        return project

    def add_task(self, task: Task) -> Task:
        with self.lock: self.tasks[task.id] = task; self.save()
        return task

    def update_task(self, task: Task) -> Task:
        with self.lock: self.tasks[task.id] = task; self.save()
        return task
