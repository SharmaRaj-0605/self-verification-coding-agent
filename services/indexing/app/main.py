from pathlib import Path
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from .indexer import exact_search, hybrid_search, index_project, read_file

app = FastAPI(title="Veriforge Indexing")


class SearchRequest(BaseModel):
    root: str
    query: str
    limit: int = 8


@app.get("/health")
def health(): return {"status": "ok", "service": "indexing"}


@app.post("/index")
def index(root: str):
    path = Path(root)
    if not path.is_dir(): raise HTTPException(404, "Project not found")
    result = index_project(path)
    return {"files": result["files"], "paths": [c["path"] for c in result["chunks"]]}


@app.post("/search")
def search(request: SearchRequest):
    root = Path(request.root)
    return {"exact": exact_search(root, request.query),
            "hybrid": [{k: v for k, v in hit.items() if k != "embedding"} for hit in hybrid_search(root, request.query, request.limit)]}


@app.get("/file")
def file(root: str, path: str):
    try: return {"path": path, "content": read_file(Path(root), path)}
    except Exception as exc: raise HTTPException(400, str(exc)) from exc
