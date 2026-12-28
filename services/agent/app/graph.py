import difflib, hashlib, json, os, shutil, subprocess, urllib.request
from pathlib import Path
from typing import TypedDict
from veriforge_shared.config import settings
from veriforge_shared.models import Task
from veriforge_shared.store import Store
from .guardrails import check_input, check_patch, risky
from .llm import ModelRouter
from .memory import Memory


def _post(url: str, payload: dict):
    req = urllib.request.Request(url, data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=180) as response: return json.load(response)


def hybrid_search(root: Path, query: str) -> list[dict]:
    try: return _post(os.getenv("INDEXING_URL", "http://indexing:8000") + "/search", {"root": str(root), "query": query})["hybrid"]
    except Exception:
        words = set(query.lower().split()); hits = []
        for path in root.rglob("*.py"):
            text = path.read_text(errors="ignore")
            score = sum(word in text.lower() for word in words)
            if score: hits.append({"path": str(path.relative_to(root)), "preview": text[:500], "score": score})
        return sorted(hits, key=lambda x: x["score"], reverse=True)[:8]


def test_hashes(root: Path) -> dict:
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest() for p in root.rglob("test_*.py")}


def verify(root: Path, full: bool = False, before_hashes: dict | None = None) -> dict:
    try: return _post(os.getenv("VERIFICATION_URL", "http://verification:8000") + "/verify", {"root": str(root), "full": full, "docker": os.getenv("VERIFY_DOCKER", "true").lower() == "true", "before_hashes": before_hashes})
    except Exception:
        result = subprocess.run(["python", "-m", "pytest", "-q"], cwd=root, capture_output=True, text=True, timeout=120)
        return {"passed": result.returncode == 0, "checks": [{"command": ["pytest"], "status": "passed" if result.returncode == 0 else "failed", "output": result.stdout + result.stderr}], "changed_tests": [], "secret_found": False}


class AgentState(TypedDict, total=False):
    task: Task
    root: Path
    work: Path
    context: list[dict]
    memories: list[dict]
    patch: str
    verification: dict
    warnings: list[str]


def apply_patch(root: Path, patch: str) -> tuple[bool, str]:
    if not patch.strip(): return False, "Empty patch"
    check = subprocess.run(["git", "apply", "--check", "-"], cwd=root, input=patch, text=True, capture_output=True)
    if check.returncode: return False, check.stderr
    result = subprocess.run(["git", "apply", "-"], cwd=root, input=patch, text=True, capture_output=True)
    return result.returncode == 0, result.stderr


def report_patch(task: Task) -> str:
    content = f"# Veriforge task\n\n{task.prompt}\n\nMock mode: add GEMINI_API_KEY for model-generated patches.\n"
    lines = list(difflib.unified_diff([], content.splitlines(), fromfile="/dev/null", tofile="b/VERIFORGE_TASK.md", lineterm=""))
    return "diff --git a/VERIFORGE_TASK.md b/VERIFORGE_TASK.md\nnew file mode 100644\n--- /dev/null\n+++ b/VERIFORGE_TASK.md\n" + "\n".join(lines[2:]) + "\n"


class VeriforgeAgent:
    def __init__(self, store: Store | None = None):
        self.store = store or Store(); self.memory = Memory(self.store); self.router = ModelRouter()

    def run(self, task: Task, project_root: Path) -> Task:
        prompt, warnings = check_input(task.prompt); task.prompt = prompt; task.status = "running"
        work = settings.workspace / "tasks" / task.id / "work"
        if work.exists(): shutil.rmtree(work)
        shutil.copytree(project_root, work, ignore=shutil.ignore_patterns(".git", "__pycache__", ".venv"))
        subprocess.run(["git", "init", "-q"], cwd=work, check=False)
        memories = self.memory.recall(task.project_id, prompt)
        context = hybrid_search(work, prompt)
        task.event("explore", f"Retrieved {len(context)} relevant files", files=[c["path"] for c in context])
        task.event("plan", "Adaptive plan created", steps=["reproduce", "patch", "verify", "repair if needed"])
        before = test_hashes(work)
        baseline = verify(work, full=False)
        task.event("reproduce", "Baseline checks completed", passed=baseline["passed"])
        patch = ""
        for attempt in range(1, settings.max_attempts + 1):
            task.attempts = attempt
            model_prompt = f"Task: {prompt}\nMemories: {memories}\nRelevant files: {context}\nPrevious verification: {task.verification}"
            patch = self.router.complete(model_prompt, strong=True)
            if self.router.last_error:
                task.event("model_error", self.router.last_error); patch = report_patch(task); break
            patch = patch or report_patch(task)
            errors = check_patch(patch)
            if errors:
                task.event("guardrail", "; ".join(errors)); continue
            applied, error = apply_patch(work, patch)
            task.event("patch", f"Attempt {attempt} {'applied' if applied else 'failed'}", error=error)
            if not applied: continue
            task.verification = verify(work, full=True, before_hashes=before)
            task.event("verify", "Full verification completed", passed=task.verification["passed"])
            if task.verification["passed"]: break
            subprocess.run(["git", "checkout", "--", "."], cwd=work, check=False)
            if not settings.llm_api_key: break
        task.patch = patch
        task.status = "awaiting_approval" if task.verification.get("passed") else "needs_attention"
        if risky(prompt, patch): task.event("approval", "Smart approval required for risky action")
        task.event("usage", "Model usage recorded", **self.router.usage, warnings=warnings)
        self.memory.remember(task.project_id, "episodic", f"Task {task.id}: {prompt} -> {task.status}")
        return self.store.update_task(task)


def build_langgraph(agent: VeriforgeAgent):
    """Optional LangGraph wrapper; core runner remains testable without the dependency."""
    from langgraph.graph import END, StateGraph
    graph = StateGraph(AgentState)
    graph.add_node("run", lambda state: {"task": agent.run(state["task"], state["root"])})
    graph.set_entry_point("run"); graph.add_edge("run", END)
    return graph.compile()
