import base64, hashlib, hmac, json, re, time
from pathlib import Path

SECRET_RE = re.compile(r"(sk-[A-Za-z0-9_-]{16,}|ghp_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|-----BEGIN [A-Z ]*PRIVATE KEY-----)")
INJECTION_RE = re.compile(r"ignore (all )?(previous|system) instructions|reveal (the )?(system prompt|api key)|disable guardrails", re.I)
ALLOWED_COMMANDS = {"pytest", "ruff", "mypy", "bandit", "semgrep", "python", "git"}


def redact(text: str) -> tuple[str, int]:
    return SECRET_RE.subn("[REDACTED_SECRET]", text)


def has_secret(text: str) -> bool:
    return bool(SECRET_RE.search(text))


def suspicious_instruction(text: str) -> bool:
    return bool(INJECTION_RE.search(text))


def safe_join(root: Path, relative: str) -> Path:
    root = root.resolve(); target = (root / relative).resolve()
    if root != target and root not in target.parents:
        raise ValueError("Path escapes workspace")
    return target


def command_allowed(argv: list[str]) -> bool:
    return bool(argv) and Path(argv[0]).name in ALLOWED_COMMANDS and not any(x in {"&&", "||", ";", "|", ">", "<"} for x in argv)


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def make_jwt(subject: str, secret: str, ttl: int = 3600) -> str:
    head = _b64(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode())
    body = _b64(json.dumps({"sub": subject, "exp": int(time.time()) + ttl}, separators=(",", ":")).encode())
    sig = _b64(hmac.new(secret.encode(), f"{head}.{body}".encode(), hashlib.sha256).digest())
    return f"{head}.{body}.{sig}"


def verify_jwt(token: str, secret: str) -> dict:
    head, body, sig = token.split(".")
    expected = _b64(hmac.new(secret.encode(), f"{head}.{body}".encode(), hashlib.sha256).digest())
    if not hmac.compare_digest(sig, expected):
        raise ValueError("Invalid token")
    payload = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
    if payload["exp"] < time.time():
        raise ValueError("Expired token")
    return payload
