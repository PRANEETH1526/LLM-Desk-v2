"""Application settings, loaded from environment / .env.

Every externally-tunable value lives here so there is a single source of truth
and a single place documented in ``.env.example``. Secrets (the Fernet key, the
JWT signing key) are required in production; sensible dev defaults keep the test
suite and local harness runnable without a full secrets manager.
"""

from __future__ import annotations

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

# Known-insecure development defaults. Using either of these in production is a
# hard error (see validate_production_security).
INSECURE_JWT_DEFAULT = "dev-insecure-jwt-secret-change-me"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # --- General ---
    app_name: str = "mobile-coding-agent"
    environment: str = Field(default="development")  # development | test | production
    log_level: str = Field(default="INFO")
    log_json: bool = Field(default=True)

    # --- Database ---
    # async SQLAlchemy URL. Postgres in prod (postgresql+asyncpg://...),
    # SQLite in dev/test (sqlite+aiosqlite:///./dev.db).
    database_url: str = Field(default="sqlite+aiosqlite:///./dev.db")

    # --- Security ---
    # Fernet key for encrypting credentials at rest (urlsafe base64, 32 bytes).
    # A dev-only default is generated if unset; production MUST set this.
    secret_encryption_key: str | None = Field(default=None)
    # JWT signing key + params.
    jwt_secret_key: str = Field(default=INSECURE_JWT_DEFAULT)
    jwt_algorithm: str = Field(default="HS256")
    access_token_expire_minutes: int = Field(default=60 * 24)  # 24h
    # Comma-separated allowed origins for CORS in non-dev environments. Dev/test
    # allow all origins; production must list explicit origins here (empty =
    # browsers blocked, native clients unaffected).
    cors_allow_origins: str = Field(default="")

    # --- Model router (LiteLLM) ---
    # "litellm" for real BYOK model calls, "mock" for a deterministic offline
    # agent used by the demo harness (no provider key or network needed).
    model_router: str = Field(default="litellm")
    llm_request_timeout_seconds: float = Field(default=120.0)
    llm_max_retries: int = Field(default=2)
    agent_max_iterations: int = Field(default=25)

    # --- Demo/offline ---
    # When set, git clone/push target this URL (a local bare repo) instead of
    # GitHub, so the whole flow runs offline. Never set in production.
    demo_repo_url: str | None = Field(default=None)

    # --- Sandbox ---
    # "e2b" for E2B micro-VMs, "docker" for one container per session (the
    # self-hosted production provider, e.g. Oracle Cloud), or "local" for an
    # in-process sandbox used by tests and offline dev.
    sandbox_provider: str = Field(default="local")
    e2b_api_key: str | None = Field(default=None)
    e2b_template: str | None = Field(default=None)
    sandbox_idle_timeout_seconds: int = Field(default=600)  # 10 min
    sandbox_op_timeout_seconds: float = Field(default=120.0)
    sandbox_workdir: str = Field(default="/home/user/repo")

    # --- Sandbox (Docker provider) ---
    # Image each session's container is created from. Debian/Ubuntu-based images
    # are assumed (coreutils `timeout`, apt for the one-time git install). Point
    # this at a prebaked image with git + your repos' runtimes to skip the
    # install-on-create step. Resource caps apply per container (defense in depth,
    # since containers share the host kernel — unlike E2B micro-VMs).
    sandbox_docker_image: str = Field(default="python:3.12-slim")
    sandbox_docker_network: str = Field(default="bridge")  # needs egress for git
    sandbox_docker_mem_limit: str = Field(default="1g")
    sandbox_docker_pids_limit: int = Field(default=512)
    sandbox_docker_cpus: float = Field(default=1.0)

    # --- GitHub ---
    github_api_base: str = Field(default="https://api.github.com")
    github_request_timeout_seconds: float = Field(default=30.0)

    # --- Object storage (S3-compatible) ---
    storage_provider: str = Field(default="s3")  # "s3" or "local"
    s3_endpoint_url: str | None = Field(default=None)  # e.g. http://localhost:9000 for minio
    s3_region: str = Field(default="us-east-1")
    s3_bucket: str = Field(default="attachments")
    s3_access_key_id: str | None = Field(default=None)
    s3_secret_access_key: str | None = Field(default=None)
    s3_presign_expiry_seconds: int = Field(default=900)
    storage_local_dir: str = Field(default="./_local_storage")

    # --- Rate limiting (per user) ---
    rate_limit_sessions_per_hour: int = Field(default=30)
    rate_limit_sandboxes_per_hour: int = Field(default=60)
    rate_limit_messages_per_hour: int = Field(default=120)

    @property
    def is_production(self) -> bool:
        return self.environment.lower() == "production"


def validate_production_security(settings: "Settings") -> None:
    """Fail fast on insecure production configuration.

    Enforces at startup what individual call sites also guard: no default JWT
    secret and no unsandboxed (local) provider in production.
    """
    if not settings.is_production:
        return
    problems: list[str] = []
    if not settings.jwt_secret_key or settings.jwt_secret_key == INSECURE_JWT_DEFAULT:
        problems.append("JWT_SECRET_KEY must be set to a non-default value")
    if settings.sandbox_provider.lower() == "local":
        problems.append(
            "SANDBOX_PROVIDER=local is not allowed in production (no isolation)"
        )
    if problems:
        raise RuntimeError(
            "Insecure production configuration: " + "; ".join(problems)
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()
