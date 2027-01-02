from pathlib import Path
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from .indexer import exact_search, hybrid_search, index_project, persist_chunks, read_file
from veriforge_shared.config import settings

app = FastAPI(title="Veriforge Indexing")


class SearchRequest(BaseModel):
    root: str
    query: str
    limit: int = 8
    project_id: str | None = None


@app.get("/health")
def health(): return {"status": "ok", "service": "indexing"}


@app.post("/index")
def index(root: str, project_id: str | None = None):
    path = Path(root)
    if not path.is_dir(): raise HTTPException(404, "Project not found")
    result = index_project(path)
    if project_id and settings.database_url: persist_chunks(project_id, result["chunks"])
    return {"files": result["files"], "paths": [c["path"] for c in result["chunks"]]}


@app.post("/search")
def search(request: SearchRequest):
    root = Path(request.root)
    hits = hybrid_search(root, request.query, request.limit, request.project_id)
    return {"exact": exact_search(root, request.query),
            "hybrid": [{k: v for k, v in hit.items() if k not in {"embedding", "text"}} for hit in hits]}


@app.get("/file")
def file(root: str, path: str):
    try: return {"path": path, "content": read_file(Path(root), path)}
    except Exception as exc: raise HTTPException(400, str(exc)) from exc
