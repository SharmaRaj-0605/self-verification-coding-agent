import difflib, hashlib, json, os, shutil, subprocess, urllib.request
from pathlib import Path
from typing import TypedDict
from langgraph.graph import END, StateGraph
from veriforge_shared.config import settings
from veriforge_shared.models import Task
from veriforge_shared.store import Store
from .guardrails import check_input, check_patch, risky
from .llm import ModelRouter
from .memory import Memory


def _post(url: str, payload: dict, timeout: int = 180):
    req = urllib.request.Request(url, data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as response: return json.load(response)


def hybrid_search(root: Path, query: str, project_id: str | None = None) -> list[dict]:
    try:
        return _post(os.getenv("INDEXING_URL", "http://indexing:8000") + "/search",
                     {"root": str(root), "query": query, "project_id": project_id})["hybrid"]
    except Exception:
        words = set(query.lower().split()); hits = []
        for path in root.rglob("*.py"):
            text = path.read_text(errors="ignore")
            score = sum(word in text.lower() for word in words)
            if score: hits.append({"path": str(path.relative_to(root)), "preview": text[:2000], "score": score})
        return sorted(hits, key=lambda x: x["score"], reverse=True)[:8]


def test_hashes(root: Path) -> dict:
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest() for p in root.rglob("test_*.py")}


def verify(root: Path, full: bool = False, before_hashes: dict | None = None) -> dict:
    try:
        return _post(os.getenv("VERIFICATION_URL", "http://verification:8000") + "/verify",
                     {"root": str(root), "full": full,
                      "docker": os.getenv("VERIFY_DOCKER", "true").lower() == "true",
                      "before_hashes": before_hashes})
    except Exception:
        result = subprocess.run(["python", "-m", "pytest", "-q"], cwd=root, capture_output=True, text=True, timeout=120)
        return {"passed": result.returncode == 0, "fallback": "verification service unreachable; local pytest only",
                "checks": [{"command": ["pytest"], "status": "passed" if result.returncode == 0 else "failed",
                            "output": result.stdout + result.stderr}], "changed_tests": [], "secret_found": False}


def record_evaluation(task: Task, usage: dict) -> None:
    try:
        _post(os.getenv("EVALUATION_URL", "http://evaluation:8000") + "/record",
              {"task_id": task.id, "project_id": task.project_id, "status": task.status,
               "attempts": task.attempts, "resolved": bool(task.verification.get("passed")),
               "failure_class": task.verification.get("failure_class"), "requests": usage.get("requests", 0)},
              timeout=5)
    except Exception:
        pass


class AgentState(TypedDict, total=False):
    task: Task
    root: str
    work: str
    prompt: str
    warnings: list[str]
    context: list[dict]
    memories: list[dict]
    before: dict
    patch: str
    done: bool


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
        self.graph = self._build_graph()

    def _prepare(self, state: AgentState) -> AgentState:
        task = state["task"]
        prompt, warnings = check_input(task.prompt); task.prompt = prompt; task.status = "running"
        work = settings.workspace / "tasks" / task.id / "work"
        if work.exists(): shutil.rmtree(work)
        shutil.copytree(state["root"], work, ignore=shutil.ignore_patterns(".git", "__pycache__", ".venv"))
        subprocess.run(["git", "init", "-q"], cwd=work, check=False)
        subprocess.run(["git", "add", "-A"], cwd=work, check=False)
        subprocess.run(["git", "-c", "user.email=veriforge@local", "-c", "user.name=Veriforge",
                        "commit", "-q", "--allow-empty", "-m", "baseline"], cwd=work, check=False)
        memories = self.memory.recall(task.project_id, prompt)
        context = hybrid_search(work, prompt, task.project_id)
        task.event("explore", f"Retrieved {len(context)} relevant files", files=[c["path"] for c in context])
        before = test_hashes(work)
        baseline = verify(work, full=False)
        task.event("reproduce", "Baseline checks completed", passed=baseline["passed"])
        self.store.update_task(task)
        return {"work": str(work), "prompt": prompt, "warnings": warnings,
                "memories": memories, "context": context, "before": before, "patch": "", "done": False}

    def _attempt(self, state: AgentState) -> AgentState:
        task, work = state["task"], Path(state["work"])
        task.attempts += 1
        model_prompt = (f"Task: {state['prompt']}\nMemories: {state['memories']}\n"
                        f"Relevant files: {state['context']}\nPrevious verification: {task.verification}")
        patch = self.router.complete(model_prompt)
        if self.router.last_error:
            task.event("model_error", self.router.last_error)
            return {"patch": report_patch(task), "done": True}
        patch = patch or report_patch(task)
        errors = check_patch(patch)
        if errors:
            task.event("guardrail", "; ".join(errors))
            return {"patch": patch, "done": task.attempts >= settings.max_attempts}
        applied, error = apply_patch(work, patch)
        task.event("patch", f"Attempt {task.attempts} {'applied' if applied else 'failed'}", error=error)
        if not applied:
            return {"patch": patch, "done": task.attempts >= settings.max_attempts}
        task.verification = verify(work, full=True, before_hashes=state["before"])
        task.event("verify", "Full verification completed", passed=task.verification["passed"])
        self.store.update_task(task)
        if task.verification["passed"] or task.attempts >= settings.max_attempts:
            return {"patch": patch, "done": True}
        subprocess.run(["git", "checkout", "--", "."], cwd=work, check=False)
        return {"patch": patch, "done": False}

    def _finish(self, state: AgentState) -> AgentState:
        task = state["task"]
        task.patch = state["patch"]
        task.risky = risky(state["prompt"], task.patch)
        task.status = "awaiting_approval" if task.verification.get("passed") else "needs_attention"
        if task.risky: task.event("approval", "Risky patch: explicit confirmation required to approve")
        task.event("usage", "Model usage recorded", **self.router.usage, warnings=state["warnings"])
        self.memory.remember(task.project_id, "episodic", f"Task {task.id}: {state['prompt']} -> {task.status}")
        self.store.update_task(task)
        record_evaluation(task, self.router.usage)
        return {}

    def _build_graph(self):
        graph = StateGraph(AgentState)
        graph.add_node("prepare", self._prepare)
        graph.add_node("attempt", self._attempt)
        graph.add_node("finish", self._finish)
        graph.set_entry_point("prepare")
        graph.add_edge("prepare", "attempt")
        graph.add_conditional_edges("attempt", lambda s: "finish" if s["done"] else "attempt",
                                    {"attempt": "attempt", "finish": "finish"})
        graph.add_edge("finish", END)
        return graph.compile()

    def run(self, task: Task, project_root: Path) -> Task:
        self.graph.invoke({"task": task, "root": str(project_root)})
        return task
