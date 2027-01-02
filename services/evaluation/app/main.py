import json
from fastapi import FastAPI
from pydantic import BaseModel
from veriforge_shared.config import settings
from .benchmark import ablations, metrics

app = FastAPI(title="Veriforge Evaluation")


class Results(BaseModel):
    results: list[dict]


class RunRecord(BaseModel):
    task_id: str
    project_id: str = ""
    status: str = ""
    attempts: int = 0
    resolved: bool = False
    failure_class: str | None = None
    requests: int = 0


@app.get("/health")
def health(): return {"status": "ok", "service": "evaluation"}


@app.post("/record")
def record(payload: RunRecord):
    data = payload.model_dump()
    if settings.database_url:
        from veriforge_shared.store import SCHEMA, connect
        with connect() as conn:
            conn.execute(SCHEMA)
            conn.execute("INSERT INTO evaluation.runs (benchmark, metrics) VALUES (%s, %s)",
                         ("veriforge-run", json.dumps(data)))
    else:
        path = settings.workspace / "evaluation-runs.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a") as fh: fh.write(json.dumps(data) + "\n")
    return {"recorded": True, "task_id": payload.task_id}


@app.get("/runs")
def runs():
    if settings.database_url:
        from veriforge_shared.store import connect
        with connect() as conn:
            return [row[0] for row in conn.execute(
                "SELECT metrics FROM evaluation.runs WHERE benchmark='veriforge-run' ORDER BY id DESC LIMIT 100")]
    path = settings.workspace / "evaluation-runs.jsonl"
    if not path.exists(): return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()][-100:]


@app.post("/metrics")
def post_metrics(payload: Results): return metrics(payload.results)


@app.post("/ablations")
def post_ablations(payload: dict[str, list[dict]]): return ablations(payload)
