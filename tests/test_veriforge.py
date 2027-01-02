import importlib.util, os, sys, tempfile, unittest
from unittest.mock import Mock, patch
from pathlib import Path

ROOT = Path(__file__).parents[1]
TMP = tempfile.mkdtemp()
os.environ.setdefault("VERIFORGE_WORKSPACE", TMP)
os.environ.pop("DATABASE_URL", None)
sys.path.insert(0, str(ROOT / "shared"))
sys.path.insert(0, str(ROOT / "services/agent"))

def load(name, relative):
    spec = importlib.util.spec_from_file_location(name, ROOT / relative)
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module); return module

benchmark = load("benchmark", "services/evaluation/app/benchmark.py")
guardrails = load("guardrails", "services/agent/app/guardrails.py")
indexer = load("indexer", "services/indexing/app/indexer.py")
runner = load("runner", "services/verification/app/runner.py")
memory = load("memory", "services/agent/app/memory.py")
metrics = benchmark.metrics
check_patch = guardrails.check_patch
hybrid_search, index_project = indexer.hybrid_search, indexer.index_project
sandbox_command, verify = runner.sandbox_command, runner.verify
from veriforge_shared.config import settings
from veriforge_shared.models import Project, Task
from veriforge_shared.store import Store
from veriforge_shared.security import command_allowed, has_secret, redact, safe_join

GEMINI_KEY = "AIza" + "A" * 35


class VeriforgeTests(unittest.TestCase):
    def test_security(self):
        self.assertEqual(redact("key sk-1234567890abcdefghij")[1], 1)
        self.assertEqual(redact(f"key {GEMINI_KEY}")[1], 1)
        self.assertTrue(has_secret(GEMINI_KEY))
        self.assertTrue(command_allowed(["pytest", "-q"]))
        self.assertFalse(command_allowed(["rm", "-rf", "/"]))
        with self.assertRaises(ValueError): safe_join(Path("/tmp/project"), "../secret")

    def test_index_and_verify(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "math_tools.py").write_text("def divide(a, b):\n    return a / b\n")
            (root / "test_math_tools.py").write_text("from math_tools import divide\n\ndef test_divide(): assert divide(6, 3) == 2\n")
            self.assertEqual(index_project(root)["files"], 2)
            self.assertEqual(hybrid_search(root, "divide function")[0]["path"], "math_tools.py")
            self.assertTrue(verify(root)["passed"])

    def test_tree_sitter_symbols(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); path = root / "mod.py"
            text = "class Calc:\n    def divide(self, a, b):\n        return a / b\n\nasync def fetch():\n    pass\n"
            path.write_text(text)
            found = {(s["name"], s["kind"]) for s in indexer.symbols(path, text)}
            self.assertIn(("Calc", "class_definition"), found)
            self.assertIn(("divide", "function_definition"), found)
            self.assertIn(("fetch", "function_definition"), found)

    def test_semantic_embedding_ordering(self):
        try:
            vectors = indexer.embeddings([
                "fix the divide by zero bug in the calculator",
                "handle division when the denominator is zero",
                "bake a chocolate cake with frosting",
            ])
        except Exception as exc:
            self.skipTest(f"embedding model unavailable: {exc}")
        self.assertEqual(len(vectors[0]), indexer.EMBED_DIMS)
        dot = lambda a, b: sum(x * y for x, y in zip(a, b))
        self.assertGreater(dot(vectors[0], vectors[1]), dot(vectors[0], vectors[2]))

    def test_keywords_extraction(self):
        terms = indexer.keywords("Please fix the divide_by_zero bug in calculator.py when denominator is zero")
        self.assertIn("divide_by_zero", terms)
        self.assertNotIn("Please", terms)
        self.assertLessEqual(len(terms), 12)

    def test_memory_persists_and_pinned_first(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "state.json"
            mem = memory.Memory(Store(path))
            mem.remember("p1", "preference", "tabs rule", pinned=True)
            mem.remember("p1", "episodic", "tabs tabs tabs")
            recalled = memory.Memory(Store(path)).recall("p1", "tabs")  # fresh store = restart
            self.assertEqual(recalled[0]["text"], "tabs rule")
            self.assertEqual(len({m["id"] for m in recalled}), 2)
            with self.assertRaises(ValueError):
                mem.remember("p1", "preference", f"key {GEMINI_KEY}")

    def test_free_model_defaults(self):
        self.assertEqual(settings.strong_model, "gemini-3.8-flash")
        self.assertIn("generativelanguage.googleapis.com", settings.llm_base_url)

    def test_sandbox_command(self):
        _, command = sandbox_command(settings.workspace / "tasks/1/work", ["python", "-m", "pytest", "-q"])
        self.assertIn("--network", command); self.assertIn("none", command)
        self.assertTrue(any("volume-subpath=tasks/1/work" in part for part in command))
        self.assertNotIn("/var/run/docker.sock", " ".join(command))
        with patch.object(runner.shutil, "which", return_value="/usr/bin/docker"), \
             patch.object(runner.subprocess, "run", return_value=Mock(returncode=0, stdout="ok", stderr="")) as run:
            result = runner.run_command(settings.workspace / "tasks/1/work", ["ruff", "check", "."], docker=True)
        self.assertTrue(result["sandbox"]); self.assertEqual(run.call_args.args[0][:2], ["docker", "run"])

    def test_full_verify_skipped_tool_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "test_ok.py").write_text("def test_ok(): assert True\n")
            (root / "notes.md").write_text(f"leaked {GEMINI_KEY}\n")
            result = verify(root, full=True)
            self.assertTrue(result["secret_found"])  # secret scan covers .md, not only .py
            self.assertFalse(result["passed"])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "test_ok.py").write_text("def test_ok(): assert True\n")
            skipped = {"command": ["ruff"], "status": "skipped", "output": "ruff is not installed"}
            passed = {"command": ["pytest"], "status": "passed", "output": ""}
            with patch.object(runner, "run_command", side_effect=[passed] * 5 + [skipped]):
                self.assertFalse(verify(root, full=True)["passed"])
            with patch.object(runner, "run_command", side_effect=[passed, skipped]):
                self.assertTrue(verify(root, full=False)["passed"])  # baseline tolerates missing ruff

    def test_guardrails_and_evaluation(self):
        self.assertTrue(check_patch("diff --git a/x b/x\n+sk-1234567890abcdefghij"))
        result = metrics([{"resolved": True, "attempts": 2, "requests": 4}])
        self.assertEqual(result["resolved_rate"], 1.0)
        self.assertFalse(hasattr(benchmark, "sample"))

    def _agent(self, tmp):
        from app import graph as graph_module
        store = Store(Path(tmp) / "state.json")
        project = store.add_project(Project("demo", "local", tmp))
        agent = graph_module.VeriforgeAgent(store)
        return graph_module, store, project, agent

    def test_langgraph_mock_run_end_to_end(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "proj"; root.mkdir()
            (root / "calculator.py").write_text("def divide(a, b):\n    return a / b\n")
            graph_module, store, project, agent = self._agent(tmp)
            task = store.add_task(Task(project.id, "fix divide by zero"))
            recorded = []
            with patch.object(graph_module, "hybrid_search", return_value=[{"path": "calculator.py", "preview": "def divide", "score": 1}]), \
                 patch.object(graph_module, "verify", return_value={"passed": True, "checks": [], "changed_tests": [], "secret_found": False}), \
                 patch.object(graph_module, "record_evaluation", side_effect=lambda t, u: recorded.append(t.id)), \
                 patch.object(agent.router, "complete", return_value=""):
                result = agent.run(task, root)
            self.assertEqual(result.status, "awaiting_approval")
            self.assertEqual(result.attempts, 1)
            self.assertFalse(result.risky)
            self.assertIn("VERIFORGE_TASK.md", result.patch)  # mock-mode report patch
            self.assertEqual(recorded, [task.id])
            self.assertTrue(any(m["kind"] == "episodic" for m in Store(Path(tmp) / "state.json").memories))

    def test_langgraph_repair_loop_retries(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "proj"; root.mkdir()
            (root / "calculator.py").write_text("def divide(a, b):\n    return a / b\n")
            graph_module, store, project, agent = self._agent(tmp)
            task = store.add_task(Task(project.id, "fix divide"))
            patch_text = ("diff --git a/calculator.py b/calculator.py\n--- a/calculator.py\n+++ b/calculator.py\n"
                          "@@ -1,2 +1,3 @@\n def divide(a, b):\n+    if b == 0: raise ValueError('zero')\n     return a / b\n")
            outcomes = [{"passed": True, "checks": [], "changed_tests": [], "secret_found": False},   # baseline
                        {"passed": False, "checks": [], "changed_tests": [], "secret_found": False, "failure_class": "logic"},
                        {"passed": True, "checks": [], "changed_tests": [], "secret_found": False}]
            with patch.object(graph_module, "hybrid_search", return_value=[]), \
                 patch.object(graph_module, "verify", side_effect=outcomes), \
                 patch.object(graph_module, "record_evaluation", return_value=None), \
                 patch.object(agent.router, "complete", return_value=patch_text):
                result = agent.run(task, root)
            self.assertEqual(result.attempts, 2)
            self.assertEqual(result.status, "awaiting_approval")

    def test_smart_approval_and_memory_api(self):
        from fastapi.testclient import TestClient
        api = load("api_main", "services/api/app/main.py")
        client = TestClient(api.app)
        with tempfile.TemporaryDirectory() as tmp:
            project = api.store.add_project(Project("demo", "local", tmp))
            Path(tmp, "calculator.py").write_text("def divide(a, b):\n    return a / b\n")
            subprocess_patch = ("diff --git a/calculator.py b/calculator.py\n--- a/calculator.py\n+++ b/calculator.py\n"
                                "@@ -1,2 +1,3 @@\n def divide(a, b):\n+    if b == 0: raise ValueError('zero')\n     return a / b\n")
            unverified = api.store.add_task(Task(project.id, "fix", patch=subprocess_patch,
                                                 verification={"passed": False}))
            self.assertEqual(client.post(f"/api/tasks/{unverified.id}/approve", json={}).status_code, 409)
            risky_task = api.store.add_task(Task(project.id, "delete config", patch=subprocess_patch,
                                                 verification={"passed": True}, risky=True))
            self.assertEqual(client.post(f"/api/tasks/{risky_task.id}/approve", json={}).status_code, 409)
            ok = client.post(f"/api/tasks/{risky_task.id}/approve", json={"confirm": True})
            self.assertEqual(ok.status_code, 200)
            self.assertEqual(ok.json()["status"], "applied")
            bad = client.post("/api/memory", json={"project_id": project.id, "text": f"key {GEMINI_KEY}"})
            self.assertEqual(bad.status_code, 400)
            good = client.post("/api/memory", json={"project_id": project.id, "text": "prefer tabs"})
            self.assertEqual(good.status_code, 200)

    def test_celery_dispatch_and_fallback_event(self):
        from fastapi.testclient import TestClient
        api = load("api_main", "services/api/app/main.py")
        client = TestClient(api.app)
        project = api.store.add_project(Project("demo", "local", TMP))
        with patch.object(api, "dispatch_task", return_value=None) as dispatch:
            created = client.post("/api/tasks", json={"project_id": project.id, "prompt": "fix divide"})
            self.assertEqual(created.status_code, 200)
            dispatch.assert_called_once()
            self.assertEqual(created.json()["status"], "queued")
            self.assertIn("Celery", created.json()["events"][-1]["message"])
        with patch.object(api, "dispatch_task", side_effect=ConnectionError("no redis")), \
             patch.object(api, "service_post", side_effect=ConnectionError("no agent")):
            created = client.post("/api/tasks", json={"project_id": project.id, "prompt": "fix divide"})
            messages = " ".join(e["message"] for e in created.json()["events"])
            self.assertIn("Celery/Redis unavailable", messages)


if __name__ == "__main__":
    unittest.main()
