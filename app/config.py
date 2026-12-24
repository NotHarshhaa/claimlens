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
    # "1" = safe to put on the internet as a demo: private to each visitor, made-up claims only (app/public_demo.py).
    public_demo: bool = field(default_factory=lambda: os.getenv("PUBLIC_DEMO", "0").strip().lower() in ("1", "true", "yes", "on"))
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
    # "1" = the investigator leads a team of specialists unless a run says otherwise. Off by default: when measured, one agent found
    # more with about half the calls (docs/agent-comparison.md).
    agent_team: bool = field(default_factory=lambda: os.getenv("AGENT_TEAM", "0").strip().lower() in ("1", "true", "yes", "on"))
    openai_base_url: str = field(default_factory=lambda: os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1"))
    extract_model: str = field(default_factory=lambda: os.getenv("EXTRACT_MODEL", "claude-haiku-5-5"))
    reasoning_model: str = field(default_factory=lambda: os.getenv("REASONING_MODEL", "claude-opus-5-5"))
    prompt_version: str = "extract-v2"
    # Guardrails (app/guardrails.py).
    mask_personal_data: bool = field(default_factory=lambda: os.getenv("MASK_PERSONAL_DATA", "1").strip().lower() not in ("0", "false", "no", "off"))
    rate_limit: bool = field(default_factory=lambda: os.getenv("RATE_LIMIT", "1").strip().lower() not in ("0", "false", "no", "off"))
    ai_daily_calls: int = field(default_factory=lambda: int(os.getenv("AI_DAILY_CALLS") or "1000"))  # 0 = no limit
    retry_backoff_s: float = field(default_factory=lambda: float(os.getenv("RETRY_BACKOFF_S", "2")))
    # How long a worker may hold a job before it is taken to have crashed. Longer than the slowest job (AI retries).
    job_lease_s: float = field(default_factory=lambda: float(os.getenv("JOB_LEASE_S", "900")))
    max_action_attempts: int = field(default_factory=lambda: int(os.getenv("MAX_ACTION_ATTEMPTS", "3")))
    # Run background jobs inside the API process. "auto" = on for SQLite (single-process runs), off otherwise
    # (docker compose runs a separate worker container against PostgreSQL).
    inline_worker: str = field(default_factory=lambda: os.getenv("INLINE_WORKER", "auto"))

    # "off" = requests are simulated and nothing is sent. "smtp" = they go out as real email.
    email_mode: str = field(default_factory=lambda: os.getenv("EMAIL_MODE", "off").strip().lower() or "off")
    smtp_host: str = field(default_factory=lambda: os.getenv("SMTP_HOST", ""))
    smtp_port: int = field(default_factory=lambda: int(os.getenv("SMTP_PORT") or "587"))
    smtp_security: str = field(default_factory=lambda: (os.getenv("SMTP_SECURITY") or "starttls").strip().lower())  # starttls, ssl or none
    smtp_user: str = field(default_factory=lambda: os.getenv("SMTP_USER", ""))
    smtp_password: str = field(default_factory=lambda: os.getenv("SMTP_PASSWORD", ""), repr=False)
    email_from: str = field(default_factory=lambda: os.getenv("EMAIL_FROM", ""))  # claims@example.com, or Claims team <claims@example.com>
    email_test_to: str = field(default_factory=lambda: os.getenv("EMAIL_TEST_TO", "").strip())  # every email goes here instead: for rehearsals

    @property
    def is_production(self) -> bool:
        return self.app_env in ("prod", "production")

    @property
    def allow_demo_auth(self) -> bool:
        if self.public_demo:
            return True
        if self.demo_auth == "auto":
            return not self.is_production
        return self.demo_auth.lower() in ("1", "true", "yes", "on")

    def validate_security(self) -> None:
        if self.is_production and self.jwt_secret == DEFAULT_JWT_SECRET:
            raise RuntimeError("JWT_SECRET must be set to a strong secret when APP_ENV=production")
        if self.public_demo:
            if self.jwt_secret == DEFAULT_JWT_SECRET:
                raise RuntimeError("PUBLIC_DEMO needs its own JWT_SECRET: with the default one, visitors could forge each other's sign-in")
            if self.email_mode != "off":
                raise RuntimeError("PUBLIC_DEMO cannot send real email: set EMAIL_MODE=off")
            if not self.rate_limit or not self.mask_personal_data or self.ai_daily_calls <= 0:
                raise RuntimeError("PUBLIC_DEMO needs RATE_LIMIT, MASK_PERSONAL_DATA and a daily limit in AI_DAILY_CALLS")

    def validate_email(self) -> None:
        """Stop at the start, not at the first email somebody relies on."""
        from email.utils import parseaddr

        from .mailer import is_address

        if self.email_mode not in ("off", "smtp"):
            raise RuntimeError("EMAIL_MODE must be off or smtp")
        if self.email_mode == "off":
            return
        if not self.smtp_host:
            raise RuntimeError("EMAIL_MODE=smtp needs SMTP_HOST")
        if self.smtp_security not in ("starttls", "ssl", "none"):
            raise RuntimeError("SMTP_SECURITY must be starttls, ssl or none")
        if self.smtp_security == "none" and self.smtp_host not in ("localhost", "127.0.0.1", "::1"):
            raise RuntimeError("SMTP_SECURITY=none is only allowed for a mail server on this computer")
        if not is_address(parseaddr(self.email_from)[1]):
            raise RuntimeError("EMAIL_MODE=smtp needs EMAIL_FROM, the address the emails come from")
        if self.email_test_to and not is_address(self.email_test_to):
            raise RuntimeError("EMAIL_TEST_TO is not an email address")

    @property
    def run_inline_worker(self) -> bool:
        if self.inline_worker == "auto":
            return self.database_url.startswith("sqlite")
        return self.inline_worker.lower() in ("1", "true", "yes", "on")


settings = Settings()
