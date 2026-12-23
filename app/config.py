"""Settings read from environment variables. Defaults are safe for local runs and tests."""
import os
from dataclasses import dataclass, field
from pathlib import Path


DEFAULT_JWT_SECRET = "dev-only-secret-change-me-before-deploying"


@dataclass(frozen=True)
class Settings:
    app_env: str = field(default_factory=lambda: os.getenv("APP_ENV", "development").lower())
    database_url: str = field(default_factory=lambda: os.getenv("DATABASE_URL", "sqlite:///./claimlens.db"))
    files_dir: str = field(default_factory=lambda: os.getenv("FILES_DIR", "./data/files"))
    # Shared documents with their chunks and vectors, kept in the repository (see app/knowledge.py).
    knowledge_dir: str = field(default_factory=lambda: os.getenv("KNOWLEDGE_DIR", str(Path(__file__).resolve().parents[1] / "knowledge")))
    jwt_secret: str = field(default_factory=lambda: os.getenv("JWT_SECRET", DEFAULT_JWT_SECRET))
    demo_auth: str = field(default_factory=lambda: os.getenv("ALLOW_DEMO_AUTH", "auto"))
    # "mock" makes no model calls (free, deterministic). "claude" calls the Claude API, "openai" calls OpenAI
    # (or any OpenAI-compatible gateway named by OPENAI_BASE_URL).
    ai_mode: str = field(default_factory=lambda: os.getenv("AI_MODE", "mock"))
    ai_timeout_s: float = field(default_factory=lambda: float(os.getenv("AI_TIMEOUT_S", "60")))
    # "local" = built-in hashing embeddings (no key, no download). "openai" = a hosted embedding model.
    embeddings: str = field(default_factory=lambda: os.getenv("EMBEDDINGS", "local"))
    # Optional folder that keeps model results (extracted facts, vectors) when the database is replaced.
    ai_cache_dir: str = field(default_factory=lambda: os.getenv("AI_CACHE_DIR", ""))
    openai_embed_model: str = field(default_factory=lambda: os.getenv("OPENAI_EMBED_MODEL", "text-embedding-3-small"))
    openai_model: str = field(default_factory=lambda: os.getenv("OPENAI_MODEL", "gpt-4.1-mini"))
    # Model for photo analysis and the investigator. Empty = the same as OPENAI_MODEL.
    agent_model: str = field(default_factory=lambda: os.getenv("AGENT_MODEL", ""))
    openai_base_url: str = field(default_factory=lambda: os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1"))
    extract_model: str = field(default_factory=lambda: os.getenv("EXTRACT_MODEL", "claude-haiku-5-5"))
    reasoning_model: str = field(default_factory=lambda: os.getenv("REASONING_MODEL", "claude-opus-5-5"))
    prompt_version: str = "extract-v2"
    retry_backoff_s: float = field(default_factory=lambda: float(os.getenv("RETRY_BACKOFF_S", "2")))
    # How long a worker may hold a job before it is taken to have crashed. Longer than the slowest job (AI retries).
    job_lease_s: float = field(default_factory=lambda: float(os.getenv("JOB_LEASE_S", "900")))
    max_action_attempts: int = field(default_factory=lambda: int(os.getenv("MAX_ACTION_ATTEMPTS", "3")))
    # Run background jobs inside the API process. "auto" = on for SQLite (single-process runs), off otherwise
    # (docker compose runs a separate worker container against PostgreSQL).
    inline_worker: str = field(default_factory=lambda: os.getenv("INLINE_WORKER", "auto"))

    @property
    def is_production(self) -> bool:
        return self.app_env in ("prod", "production")

    @property
    def allow_demo_auth(self) -> bool:
        if self.demo_auth == "auto":
            return not self.is_production
        return self.demo_auth.lower() in ("1", "true", "yes", "on")

    def validate_security(self) -> None:
        if self.is_production and self.jwt_secret == DEFAULT_JWT_SECRET:
            raise RuntimeError("JWT_SECRET must be set to a strong secret when APP_ENV=production")

    @property
    def run_inline_worker(self) -> bool:
        if self.inline_worker == "auto":
            return self.database_url.startswith("sqlite")
        return self.inline_worker.lower() in ("1", "true", "yes", "on")


settings = Settings()
