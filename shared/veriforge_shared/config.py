import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    workspace: Path = Path(os.getenv("VERIFORGE_WORKSPACE", "/data/veriforge"))
    database_url: str = os.getenv("DATABASE_URL", "postgresql+psycopg://veriforge:veriforge@postgres:5432/veriforge")
    redis_url: str = os.getenv("REDIS_URL", "redis://redis:6379/0")
    llm_api_key: str = "" if (os.getenv("LLM_API_KEY") or os.getenv("GEMINI_API_KEY") or os.getenv("OPENAI_API_KEY", "")) in {"replace-me", "change-me", "your_key_here"} else (os.getenv("LLM_API_KEY") or os.getenv("GEMINI_API_KEY") or os.getenv("OPENAI_API_KEY", ""))
    llm_base_url: str = os.getenv("LLM_BASE_URL", "https://generativelanguage.googleapis.com/v1beta/openai")
    cheap_model: str = os.getenv("LLM_CHEAP_MODEL", "gemini-3.5-flash-lite")
    strong_model: str = os.getenv("LLM_STRONG_MODEL", "gemini-3.8-flash")
    jwt_secret: str = os.getenv("JWT_SECRET", "change-me-in-production")
    max_attempts: int = int(os.getenv("MAX_REPAIR_ATTEMPTS", "5"))
    max_project_mb: int = int(os.getenv("MAX_PROJECT_MB", "100"))
    sandbox_image: str = os.getenv("SANDBOX_IMAGE", "veriforge-verification:latest")
    workspace_volume: str = os.getenv("WORKSPACE_VOLUME", "veriforge-workspace")
    langsmith_api_key: str = os.getenv("LANGSMITH_API_KEY", "")


settings = Settings()
