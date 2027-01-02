import hashlib, shutil, subprocess, time, uuid
from pathlib import Path
from veriforge_shared.config import settings
from veriforge_shared.security import command_allowed, has_secret, redact

CHECKS = {
    "pytest": ["python", "-m", "pytest", "-q"],
    "ruff": ["ruff", "check", "."],
    "mypy": ["mypy", "."],
    "bandit": ["bandit", "-q", "-r", "."],
    "semgrep": ["semgrep", "--config", str(Path(__file__).parents[1] / "semgrep.yml"), "--quiet", "."],
    "coverage": ["python", "-m", "pytest", "--cov=.", "-q"],
}


def test_hashes(root: Path) -> dict[str, str]:
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in root.rglob("test_*.py") if ".git" not in p.parts}


def classify(output: str) -> str:
    text = output.lower()
    for label, words in {"syntax": ["syntaxerror"], "timeout": ["timeout"], "security": ["bandit", "semgrep", "secret"],
                         "regression": ["failed", "assertionerror"], "edge_case": ["indexerror", "keyerror"]}.items():
        if any(word in text for word in words): return label
    return "logic"


def sandbox_command(root: Path, argv: list[str]) -> tuple[str, list[str]]:
    name = f"veriforge-sandbox-{uuid.uuid4().hex[:12]}"
    try:
        relative = root.resolve().relative_to(settings.workspace.resolve())
        mount = f"type=volume,source={settings.workspace_volume},target=/workspace,volume-subpath={relative}"
    except ValueError:
        mount = f"type=bind,source={root.resolve()},target=/workspace"
    return name, ["docker", "run", "--rm", "--pull=never", "--name", name, "--network", "none",
                  "--cpus", "1", "--memory", "512m", "--pids-limit", "128", "--read-only",
                  "--cap-drop", "ALL", "--security-opt", "no-new-privileges", "--tmpfs", "/tmp:rw,noexec,nosuid,size=128m",
                  "-e", "HOME=/tmp", "-e", "PYTHONDONTWRITEBYTECODE=1", "--mount", mount,
                  "-w", "/workspace", settings.sandbox_image, *argv]


def run_command(root: Path, argv: list[str], timeout: int = 120, docker: bool = False) -> dict:
    if not command_allowed(argv): return {"command": argv, "status": "blocked", "output": "Command not allowlisted"}
    if docker and not shutil.which("docker"):
        return {"command": argv, "status": "failed", "sandbox": True, "output": "Docker CLI is not available; sandbox check was not run"}
    name, command = sandbox_command(root, argv) if docker else (None, argv)
    started = time.time()
    try:
        result = subprocess.run(command, cwd=root, capture_output=True, text=True, timeout=timeout, check=False)
        output, _ = redact(result.stdout + result.stderr)
        return {"command": argv, "status": "passed" if result.returncode == 0 else "failed", "sandbox": docker,
                "returncode": result.returncode, "seconds": round(time.time() - started, 2), "output": output[-8000:]}
    except FileNotFoundError:
        return {"command": argv, "status": "skipped", "sandbox": docker, "output": f"{argv[0]} is not installed"}
    except subprocess.TimeoutExpired:
        if name: subprocess.run(["docker", "rm", "-f", name], capture_output=True, check=False)
        return {"command": argv, "status": "failed", "sandbox": docker, "output": "timeout"}


def verify(root: Path, full: bool = False, docker: bool = False, before_hashes: dict | None = None) -> dict:
    names = list(CHECKS) if full else ["pytest", "ruff"]
    results = [run_command(root, CHECKS[name], docker=docker) for name in names]
    changed_tests = []
    if before_hashes is not None:
        after = test_hashes(root)
        changed_tests = [path for path, digest in before_hashes.items() if after.get(path) != digest]
    suffixes = {".py", ".js", ".ts", ".tsx", ".md", ".txt", ".json", ".toml", ".yaml", ".yml", ".html", ".css", ".sh", ".cfg", ".ini"}
    secret_found = any(has_secret(p.read_text(errors="ignore")) for p in root.rglob("*")
                       if p.is_file() and ".git" not in p.parts and (p.suffix in suffixes or p.name == ".env")
                       and p.stat().st_size < 1_000_000)
    failed = [r for r in results if r["status"] in {"failed", "blocked"} or (full and r["status"] == "skipped")]
    passed = not failed and not changed_tests and not secret_found
    return {"passed": passed, "checks": results, "changed_tests": changed_tests,
            "secret_found": secret_found, "failure_class": classify("\n".join(r["output"] for r in failed)) if failed else None}
