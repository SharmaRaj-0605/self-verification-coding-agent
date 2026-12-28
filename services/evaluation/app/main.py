from fastapi import FastAPI
from pydantic import BaseModel
from .benchmark import ablations, metrics, sample

app = FastAPI(title="Veriforge Evaluation")


class Results(BaseModel):
    results: list[dict]


@app.get("/health")
def health(): return {"status": "ok", "service": "evaluation"}


@app.get("/sample")
def get_sample(size: int = 10): return {"benchmark": "SWE-bench Lite", "size": size, "task_ids": sample(size)}


@app.post("/metrics")
def post_metrics(payload: Results): return metrics(payload.results)


@app.post("/ablations")
def post_ablations(payload: dict[str, list[dict]]): return ablations(payload)
