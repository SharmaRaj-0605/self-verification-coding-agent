from pathlib import Path
from fastapi import FastAPI
from pydantic import BaseModel
from .runner import test_hashes, verify

app = FastAPI(title="Veriforge Verification")


class VerifyRequest(BaseModel):
    root: str
    full: bool = False
    docker: bool = False
    before_hashes: dict | None = None


@app.get("/health")
def health(): return {"status": "ok", "service": "verification"}


@app.post("/verify")
def run(request: VerifyRequest):
    return verify(Path(request.root), request.full, request.docker, request.before_hashes)


@app.post("/test-hashes")
def hashes(root: str): return test_hashes(Path(root))
