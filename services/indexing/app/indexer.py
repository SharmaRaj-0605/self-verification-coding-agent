import ast, hashlib, math, re, subprocess
from collections import Counter
from pathlib import Path
from veriforge_shared.security import redact, safe_join

IGNORE = {".git", "__pycache__", "node_modules", ".venv", "dist", "build"}
TEXT_SUFFIXES = {".py", ".js", ".ts", ".tsx", ".md", ".txt", ".json", ".toml", ".yaml", ".yml", ".html", ".css"}


def iter_files(root: Path):
    for path in root.rglob("*"):
        if path.is_file() and not IGNORE.intersection(path.parts) and path.suffix in TEXT_SUFFIXES:
            yield path


def symbols(path: Path, text: str) -> list[dict]:
    if path.suffix != ".py": return []
    try: tree = ast.parse(text)
    except SyntaxError: return []
    return [{"name": n.name, "kind": type(n).__name__, "line": n.lineno}
            for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))]


def embedding(text: str, dims: int = 64) -> list[float]:
    """Deterministic local fallback; replace with OpenAI embeddings when quota is available."""
    vector = [0.0] * dims
    for token in re.findall(r"[a-zA-Z_][a-zA-Z0-9_]*", text.lower()):
        vector[int(hashlib.sha256(token.encode()).hexdigest(), 16) % dims] += 1
    norm = math.sqrt(sum(x * x for x in vector)) or 1
    return [x / norm for x in vector]


def index_project(root: Path) -> dict:
    chunks = []
    for path in iter_files(root):
        raw = path.read_text(errors="ignore")[:200_000]
        clean, redactions = redact(raw)
        chunks.append({"path": str(path.relative_to(root)), "symbols": symbols(path, clean),
                       "embedding": embedding(clean), "redactions": redactions,
                       "sha256": hashlib.sha256(clean.encode()).hexdigest(), "preview": clean[:500]})
    return {"files": len(chunks), "chunks": chunks}


def exact_search(root: Path, query: str) -> list[dict]:
    try:
        out = subprocess.run(["rg", "--line-number", "--max-count", "20", query, str(root)],
                             capture_output=True, text=True, timeout=10, check=False)
        return [{"match": line} for line in out.stdout.splitlines()[:50]]
    except (FileNotFoundError, subprocess.TimeoutExpired):
        hits = []
        for path in iter_files(root):
            for number, line in enumerate(path.read_text(errors="ignore").splitlines(), 1):
                if query.lower() in line.lower(): hits.append({"match": f"{path.relative_to(root)}:{number}:{line.strip()}"})
        return hits[:50]


def hybrid_search(root: Path, query: str, limit: int = 8) -> list[dict]:
    index = index_project(root); query_vector = embedding(query); terms = Counter(query.lower().split())
    scored = []
    for chunk in index["chunks"]:
        semantic = sum(a * b for a, b in zip(query_vector, chunk["embedding"]))
        lexical = sum(chunk["preview"].lower().count(term) for term in terms) / 10
        symbol_bonus = 0.5 if any(s["name"].lower() in query.lower() for s in chunk["symbols"]) else 0
        scored.append({**chunk, "score": round(semantic + lexical + symbol_bonus, 4)})
    return sorted(scored, key=lambda x: x["score"], reverse=True)[:limit]


def read_file(root: Path, relative: str) -> str:
    return redact(safe_join(root, relative).read_text(errors="ignore"))[0]
