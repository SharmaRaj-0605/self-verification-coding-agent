import importlib.util, sys, tempfile, unittest
from unittest.mock import Mock, patch
from pathlib import Path

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT / "shared"))

def load(name, relative):
    spec = importlib.util.spec_from_file_location(name, ROOT / relative)
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module); return module

benchmark = load("benchmark", "services/evaluation/app/benchmark.py")
guardrails = load("guardrails", "services/agent/app/guardrails.py")
indexer = load("indexer", "services/indexing/app/indexer.py")
runner = load("runner", "services/verification/app/runner.py")
metrics, sample = benchmark.metrics, benchmark.sample
check_patch = guardrails.check_patch
hybrid_search, index_project = indexer.hybrid_search, indexer.index_project
sandbox_command, verify = runner.sandbox_command, runner.verify
from veriforge_shared.config import settings
from veriforge_shared.security import command_allowed, make_jwt, redact, safe_join, verify_jwt


class VeriforgeTests(unittest.TestCase):
    def test_security(self):
        self.assertEqual(redact("key sk-1234567890abcdefghij")[1], 1)
        self.assertTrue(command_allowed(["pytest", "-q"]))
        self.assertFalse(command_allowed(["rm", "-rf", "/"]))
        token = make_jwt("raj", "secret")
        self.assertEqual(verify_jwt(token, "secret")["sub"], "raj")
        with self.assertRaises(ValueError): safe_join(Path("/tmp/project"), "../secret")

    def test_index_and_verify(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "math_tools.py").write_text("def divide(a, b):\n    return a / b\n")
            (root / "test_math_tools.py").write_text("from math_tools import divide\n\ndef test_divide(): assert divide(6, 3) == 2\n")
            self.assertEqual(index_project(root)["files"], 2)
            self.assertEqual(hybrid_search(root, "divide function")[0]["path"], "math_tools.py")
            self.assertTrue(verify(root)["passed"])

    def test_free_model_defaults(self):
        self.assertEqual(settings.cheap_model, "gemini-3.5-flash-lite")
        self.assertEqual(settings.strong_model, "gemini-3.8-flash")
        self.assertIn("generativelanguage.googleapis.com", settings.llm_base_url)

    def test_sandbox_command(self):
        _, command = sandbox_command(Path("/data/veriforge/tasks/1/work"), ["python", "-m", "pytest", "-q"])
        self.assertIn("--network", command); self.assertIn("none", command)
        self.assertTrue(any("volume-subpath=tasks/1/work" in part for part in command))
        self.assertNotIn("/var/run/docker.sock", " ".join(command))
        with patch.object(runner.shutil, "which", return_value="/usr/bin/docker"), \
             patch.object(runner.subprocess, "run", return_value=Mock(returncode=0, stdout="ok", stderr="")) as run:
            result = runner.run_command(Path("/data/veriforge/tasks/1/work"), ["ruff", "check", "."], docker=True)
        self.assertTrue(result["sandbox"]); self.assertEqual(run.call_args.args[0][:2], ["docker", "run"])

    def test_guardrails_and_evaluation(self):
        self.assertTrue(check_patch("diff --git a/x b/x\n+sk-1234567890abcdefghij"))
        self.assertEqual(len(sample(10)), 10)
        result = metrics([{"resolved": True, "attempts": 2, "requests": 4}])
        self.assertEqual(result["resolved_rate"], 1.0)


if __name__ == "__main__":
    unittest.main()
