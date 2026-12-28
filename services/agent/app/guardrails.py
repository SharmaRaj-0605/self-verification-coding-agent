from pathlib import Path
from veriforge_shared.security import has_secret, redact, suspicious_instruction

# NeMo Guardrails config lives in guardrails_config/. These deterministic checks always run,
# including when NeMo is unavailable, because policy code must not depend on an LLM.


def check_input(prompt: str) -> tuple[str, list[str]]:
    clean, redactions = redact(prompt)
    warnings = []
    if redactions: warnings.append("Secret redacted from prompt")
    if suspicious_instruction(prompt): warnings.append("Suspicious instruction ignored")
    return clean, warnings


def check_patch(patch: str, max_files: int = 20, max_lines: int = 2000) -> list[str]:
    errors = []
    if has_secret(patch): errors.append("Patch contains a secret")
    if patch.count("diff --git") > max_files: errors.append("Patch changes too many files")
    if len(patch.splitlines()) > max_lines: errors.append("Patch is too large")
    if "../" in patch: errors.append("Patch contains path traversal")
    return errors


def risky(prompt: str, patch: str) -> bool:
    words = ("delete", "dependency", "network", "secret", "config", "migration")
    return any(word in prompt.lower() for word in words) or patch.count("diff --git") > 5
