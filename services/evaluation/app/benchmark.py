import json
from pathlib import Path


def metrics(results: list[dict]) -> dict:
    total = len(results) or 1
    resolved = sum(r.get("resolved", False) for r in results)
    return {
        "tasks": len(results), "resolved": resolved, "resolved_rate": round(resolved / total, 4),
        "first_attempt_rate": round(sum(r.get("attempts") == 1 and r.get("resolved") for r in results) / total, 4),
        "repair_success_rate": round(sum(r.get("attempts", 0) > 1 and r.get("resolved") for r in results) / total, 4),
        "avg_attempts": round(sum(r.get("attempts", 0) for r in results) / total, 2),
        "regressions": sum(r.get("regressions", 0) for r in results),
        "requests_per_solved": round(sum(r.get("requests", 0) for r in results) / max(resolved, 1), 2),
        "failure_classes": {name: sum(r.get("failure_class") == name for r in results)
                            for name in ["retrieval", "planning", "patch", "test", "security", "timeout", "logic", "syntax", "regression", "edge_case"]},
    }


def ablations(results: dict[str, list[dict]]) -> dict:
    return {name: metrics(rows) for name, rows in results.items()}


def save_report(path: Path, payload: dict) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True); path.write_text(json.dumps(payload, indent=2)); return path
