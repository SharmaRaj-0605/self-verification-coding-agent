from pathlib import Path
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from veriforge_shared.store import Store
from .graph import VeriforgeAgent
from .memory import Memory

app = FastAPI(title="Veriforge Agent")
store = Store()


class MemoryRequest(BaseModel):
    project_id: str
    kind: str = "preference"
    text: str
    pinned: bool = False


@app.get("/health")
def health(): return {"status": "ok", "service": "agent"}


@app.post("/run/{task_id}")
def run(task_id: str):
    store.load()
    if task_id not in store.tasks: raise HTTPException(404, "Task not found")
    task = store.tasks[task_id]; project = store.projects[task.project_id]
    try:
        return VeriforgeAgent(store).run(task, Path(project.path)).public()
    except Exception as exc:
        task.status = "needs_attention"; task.event("agent_error", f"{type(exc).__name__}: {exc}")
        return store.update_task(task).public()


@app.post("/memory")
def add_memory(request: MemoryRequest):
    store.load(); return Memory(store).remember(request.project_id, request.kind, request.text, request.pinned)


@app.get("/memory/{project_id}")
def list_memory(project_id: str, query: str = ""):
    store.load(); return Memory(store).recall(project_id, query, limit=100)
