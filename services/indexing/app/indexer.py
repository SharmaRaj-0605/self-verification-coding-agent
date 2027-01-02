import ast, hashlib, json, re, subprocess
from collections import Counter
from pathlib import Path
from veriforge_shared.config import settings
from veriforge_shared.security import redact, safe_join

IGNORE = {".git", "__pycache__", "node_modules", ".venv", "dist", "build"}
TEXT_SUFFIXES = {".py", ".js", ".ts", ".tsx", ".md", ".txt", ".json", ".toml", ".yaml", ".yml", ".html", ".css"}
STOP = {"the", "and", "for", "with", "this", "that", "from", "into", "when", "what", "please", "fix", "make", "add", "use", "using", "should", "would", "there", "their", "then", "than", "have", "will"}
EMBED_MODEL = "minishlab/potion-base-8M"
EMBED_DIMS = 256
_model = None


def iter_files(root: Path):
    for path in root.rglob("*"):
        if path.is_file() and not IGNORE.intersection(path.parts) and path.suffix in TEXT_SUFFIXES:
            yield path


def _ts_symbols(text: str) -> list[dict]:
    from tree_sitter import Language, Parser
    import tree_sitter_python
    tree = Parser(Language(tree_sitter_python.language())).parse(text.encode())
    out = []
    stack = [tree.root_node]
    while stack:
        node = stack.pop()
        if node.type in {"function_definition", "class_definition"}:
            name = node.child_by_field_name("name")
            if name: out.append({"name": name.text.decode(), "kind": node.type, "line": node.start_point[0] + 1})
        stack.extend(node.children)
    return sorted(out, key=lambda s: s["line"])


def symbols(path: Path, text: str) -> list[dict]:
    if path.suffix != ".py": return []
    try: return _ts_symbols(text)
    except Exception:
        try: tree = ast.parse(text)
        except SyntaxError: return []
        return [{"name": n.name, "kind": type(n).__name__, "line": n.lineno}
                for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))]


def _embedder():
    global _model
    if _model is None:
        from model2vec import StaticModel
        _model = StaticModel.from_pretrained(EMBED_MODEL)
    return _model


def embeddings(texts: list[str]) -> list[list[float]]:
    import numpy as np
    vectors = np.asarray(_embedder().encode(texts), dtype=float)
    norms = np.linalg.norm(vectors, axis=1, keepdims=True)
    return (vectors / np.where(norms == 0, 1, norms)).tolist()


def embedding(text: str) -> list[float]:
    return embeddings([text])[0]


def index_project(root: Path) -> dict:
    chunks = []
    for path in iter_files(root):
        raw = path.read_text(errors="ignore")[:200_000]
        clean, redactions = redact(raw)
        chunks.append({"path": str(path.relative_to(root)), "symbols": symbols(path, clean),
                       "redactions": redactions, "sha256": hashlib.sha256(clean.encode()).hexdigest(),
                       "text": clean[:20_000], "preview": clean[:2_000]})
    if chunks:
        for chunk, vector in zip(chunks, embeddings([c["text"] for c in chunks])):
            chunk["embedding"] = vector
    return {"files": len(chunks), "chunks": chunks}


def keywords(query: str) -> list[str]:
    words = re.findall(r"[A-Za-z_][A-Za-z0-9_]*", query)
    picked = [w for w in words if "_" in w or (len(w) >= 4 and w.lower() not in STOP)]
    return list(dict.fromkeys(picked))[:12]


def exact_search(root: Path, query: str) -> list[dict]:
    terms = keywords(query) or [query]
    try:
        args = ["rg", "--line-number", "--max-count", "20", "-F"]
        for term in terms: args += ["-e", term]
        out = subprocess.run([*args, str(root)], capture_output=True, text=True, timeout=10, check=False)
        return [{"match": line} for line in out.stdout.splitlines()[:50]]
    except (FileNotFoundError, subprocess.TimeoutExpired):
        hits = []
        for path in iter_files(root):
            for number, line in enumerate(path.read_text(errors="ignore").splitlines(), 1):
                if any(term.lower() in line.lower() for term in terms):
                    hits.append({"match": f"{path.relative_to(root)}:{number}:{line.strip()}"})
        return hits[:50]


def _vector_literal(vector: list[float]) -> str:
    return "[" + ",".join(f"{x:.6f}" for x in vector) + "]"


def persist_chunks(project_id: str, chunks: list[dict]) -> None:
    from veriforge_shared.store import SCHEMA, connect
    with connect() as conn:
        conn.execute(SCHEMA)
        conn.execute("DELETE FROM indexing.chunks WHERE project_id=%s", (project_id,))
        for c in chunks:
            conn.execute("INSERT INTO indexing.chunks (project_id,path,symbols,preview,embedding,sha256) "
                         "VALUES (%s,%s,%s,%s,%s::vector,%s)",
                         (project_id, c["path"], json.dumps(c["symbols"]), c["preview"],
                          _vector_literal(c["embedding"]), c["sha256"]))


def pg_semantic_scores(project_id: str, query_vector: list[float]) -> dict[str, float]:
    from veriforge_shared.store import connect
    with connect() as conn:
        rows = conn.execute("SELECT path, 1 - (embedding <=> %s::vector) FROM indexing.chunks WHERE project_id=%s",
                            (_vector_literal(query_vector), project_id))
        return {path: float(score) for path, score in rows}


def hybrid_search(root: Path, query: str, limit: int = 8, project_id: str | None = None) -> list[dict]:
    index = index_project(root); query_vector = embedding(query)
    terms = Counter(w.lower() for w in keywords(query))
    exact = [hit["match"] for hit in exact_search(root, query)]
    semantic_scores = None
    if project_id and settings.database_url:
        persist_chunks(project_id, index["chunks"])
        semantic_scores = pg_semantic_scores(project_id, query_vector)
    scored = []
    for chunk in index["chunks"]:
        semantic = semantic_scores[chunk["path"]] if semantic_scores is not None else \
            sum(a * b for a, b in zip(query_vector, chunk["embedding"]))
        lexical = min(sum(chunk["text"].lower().count(term) for term in terms) / 10, 1.0)
        symbol_bonus = 0.5 if any(s["name"].lower() in query.lower() for s in chunk["symbols"]) else 0
        exact_bonus = 1.0 if any(chunk["path"] in match for match in exact) else 0
        scored.append({**chunk, "score": round(semantic + lexical + symbol_bonus + exact_bonus, 4)})
    return sorted(scored, key=lambda x: x["score"], reverse=True)[:limit]


def read_file(root: Path, relative: str) -> str:
    return redact(safe_join(root, relative).read_text(errors="ignore"))[0]
