import asyncio, base64, io, json, os, secrets, shutil, subprocess, urllib.request, zipfile
from pathlib import Path
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from veriforge_shared.config import settings
from veriforge_shared.models import Project, Task
from veriforge_shared.security import has_secret, redact, safe_join
from veriforge_shared.store import Store

app = FastAPI(title="Veriforge API", version="1.0.0")
store = Store()


@app.middleware("http")
async def basic_auth(request, call_next):
    user, password = os.getenv("VERIFORGE_USERNAME"), os.getenv("VERIFORGE_PASSWORD")
    if user and password and request.url.path != "/api/health":
        supplied = request.headers.get("authorization", "").removeprefix("Basic ")
        try: given_user, given_password = base64.b64decode(supplied).decode().split(":", 1)
        except Exception: given_user = given_password = ""
        if not (secrets.compare_digest(given_user, user) and secrets.compare_digest(given_password, password)):
            return JSONResponse({"detail": "Login required"}, 401, {"WWW-Authenticate": 'Basic realm="Veriforge"'})
    return await call_next(request)
FRONTEND = Path(os.getenv("FRONTEND_DIR", "/app/frontend"))


class ApproveRequest(BaseModel): confirm: bool = False
class ProjectRequest(BaseModel): name: str; source: str; location: str
class TaskRequest(BaseModel): project_id: str; prompt: str
class MemoryRequest(BaseModel): project_id: str; text: str; kind: str = "preference"; pinned: bool = False


def project_dir(project_id: str) -> Path:
    path = settings.workspace / "projects" / project_id
    path.mkdir(parents=True, exist_ok=True); return path


def service_post(url: str, payload: dict | None = None):
    req = urllib.request.Request(url, data=json.dumps(payload or {}).encode(), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=300) as response: return json.load(response)


@app.get("/api/health")
def health(): return {"status": "ok", "service": "api", "mock_mode": not bool(settings.llm_api_key)}


@app.get("/api/projects")
def list_projects():
    store.load(); return [vars(p) for p in store.projects.values()]


@app.post("/api/projects")
def create_project(payload: ProjectRequest):
    project = Project(payload.name, payload.source, "")
    target = project_dir(project.id)
    try:
        if payload.source == "github":
            if not payload.location.startswith("https://github.com/"): raise ValueError("Only GitHub HTTPS URLs are allowed")
            subprocess.run(["git", "clone", "--depth", "1", payload.location, str(target)], check=True, timeout=180)
        elif payload.source == "local":
            source = Path(payload.location)
            if not source.is_dir(): raise ValueError("Local project not found")
            shutil.copytree(source, target, dirs_exist_ok=True, ignore=shutil.ignore_patterns(".git", ".venv", "node_modules"))
        else: raise ValueError("Use /api/projects/upload for ZIP projects")
    except Exception as exc: raise HTTPException(400, str(exc)) from exc
    project.path = str(target); return vars(store.add_project(project))


@app.post("/api/projects/upload")
async def upload_project(name: str = Form(...), file: UploadFile = File(...)):
    data = await file.read()
    if len(data) > settings.max_project_mb * 1024 * 1024: raise HTTPException(413, "Project too large")
    project = Project(name, "zip", ""); target = project_dir(project.id)
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            for member in archive.infolist():
                destination = safe_join(target, member.filename)
                if member.is_dir(): destination.mkdir(parents=True, exist_ok=True)
                else:
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    destination.write_bytes(archive.read(member))
    except Exception as exc: raise HTTPException(400, str(exc)) from exc
    project.path = str(target); return vars(store.add_project(project))


@app.delete("/api/projects/{project_id}")
def delete_project(project_id: str):
    store.load()
    project = store.delete_project(project_id)
    if not project: raise HTTPException(404, "Project not found")
    shutil.rmtree(project.path, ignore_errors=True)
    return {"deleted": project_id}


@app.get("/api/tasks")
def list_tasks():
    store.load(); return [t.public() for t in store.tasks.values()]


def dispatch_task(task: Task) -> None:
    from celery import Celery
    broker = Celery("veriforge-api", broker=settings.redis_url, backend=settings.redis_url)
    broker.conf.broker_connection_retry_on_startup = False
    broker.send_task("veriforge.run_task", args=[task.id], retry=False)


@app.post("/api/tasks")
def create_task(payload: TaskRequest):
    store.load()
    if payload.project_id not in store.projects: raise HTTPException(404, "Project not found")
    task = store.add_task(Task(payload.project_id, payload.prompt))
    try:
        dispatch_task(task)
        task.event("queued", "Dispatched to Celery worker via Redis"); store.update_task(task)
    except Exception as exc:
        task.event("queued", f"Celery/Redis unavailable ({type(exc).__name__}); running synchronously via agent service")
        store.update_task(task)
        try:
            result = service_post(os.getenv("AGENT_URL", "http://agent:8000") + f"/run/{task.id}")
            task = Task(**result); store.update_task(task)
        except Exception as sync_exc:
            task.status = "queued"; task.event("queued", f"Agent service unavailable; task queued ({sync_exc})"); store.update_task(task)
    return task.public()


@app.get("/api/tasks/{task_id}")
def get_task(task_id: str):
    store.load()
    if task_id not in store.tasks: raise HTTPException(404, "Task not found")
    return store.tasks[task_id].public()


@app.get("/api/tasks/{task_id}/events")
async def events(task_id: str):
    async def stream():
        sent = 0
        for _ in range(300):
            store.load()
            task = store.tasks.get(task_id)
            if not task: break
            for event in task.events[sent:]: yield f"data: {json.dumps(event)}\n\n"
            sent = len(task.events)
            if task.status not in {"queued", "running"}: break
            await asyncio.sleep(1)
    return StreamingResponse(stream(), media_type="text/event-stream")


@app.post("/api/tasks/{task_id}/approve")
def approve(task_id: str, payload: ApproveRequest | None = None):
    store.load()
    task = store.tasks.get(task_id)
    if not task: raise HTTPException(404, "Task not found")
    if not task.verification.get("passed"):
        raise HTTPException(409, "Patch has not passed verification; refusing to apply")
    if task.risky and not (payload and payload.confirm):
        raise HTTPException(409, "Risky patch: resend with confirm=true to approve")
    project = store.projects[task.project_id]
    result = subprocess.run(["git", "apply", "-"], cwd=project.path, input=task.patch, text=True, capture_output=True)
    task.status = "applied" if result.returncode == 0 else "apply_failed"
    task.event("approval", task.status, error=result.stderr); store.update_task(task)
    return task.public()


@app.get("/api/tasks/{task_id}/patch")
def download_patch(task_id: str):
    task = store.tasks[task_id]; path = settings.workspace / "tasks" / task_id / "veriforge.patch"
    path.parent.mkdir(parents=True, exist_ok=True); path.write_text(task.patch)
    return FileResponse(path, filename="veriforge.patch")


@app.get("/api/tasks/{task_id}/report")
def report(task_id: str):
    task = store.tasks[task_id]
    return {"task": task.public(), "verification": task.verification,
            "summary": f"Status {task.status}; attempts {task.attempts}; verified={task.verification.get('passed', False)}"}


@app.get("/api/projects/{project_id}/download")
def download_project(project_id: str):
    project = store.projects[project_id]
    archive = shutil.make_archive(str(settings.workspace / f"project-{project_id}"), "zip", project.path)
    return FileResponse(archive, filename=f"{project.name}.zip")


@app.post("/api/memory")
def add_memory(payload: MemoryRequest):
    if has_secret(payload.text): raise HTTPException(400, "Secrets cannot be stored in memory")
    clean, _ = redact(payload.text)
    item = {"id": "", "project_id": payload.project_id, "text": clean,
            "kind": payload.kind, "pinned": payload.pinned, "confidence": 0.8}
    return store.add_memory(item)


@app.get("/api/memory/{project_id}")
def list_memory(project_id: str):
    store.load(); return [m for m in store.memories if m["project_id"] == project_id]


@app.delete("/api/memory/{memory_id}")
def delete_memory(memory_id: str):
    store.delete_memory(memory_id); return {"deleted": memory_id}


if FRONTEND.exists():
    app.mount("/", StaticFiles(directory=FRONTEND, html=True), name="frontend")
