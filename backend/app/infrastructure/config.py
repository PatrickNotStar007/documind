"""Configuration loaded from environment variables.

Every limit and threshold that SPEC marks as configurable comes from the
environment, so behaviour can be tuned without code changes (SPEC section 15).
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


def _default_seed_path() -> Path:
    """Repository seed file resolved independently of the process working directory."""
    return Path(__file__).resolve().parents[2] / "seed" / "technologies.json"


class Settings(BaseSettings):
    """Runtime settings for the whole backend."""

    model_config = SettingsConfigDict(
        # First path lets `cd backend && uvicorn ...` read the repository-root .env;
        # the second covers a backend-local file. Missing files are ignored.
        env_file=("../.env", ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_version: str = "0.1.0"

    # Database. The default targets a locally published PostgreSQL; docker compose
    # overrides DATABASE_URL with the `db` service hostname.
    database_url: str = "postgresql+asyncpg://documind:documind@localhost:5432/documind"
    database_echo: bool = False
    database_pool_size: int = Field(default=5, ge=1, le=100)
    database_pool_timeout_seconds: float = Field(default=10.0, gt=0)
    database_healthcheck_timeout_seconds: float = Field(default=2.0, gt=0)

    # Providers. DeepSeek is the selected MVP LLM provider; ``fake`` stays available
    # for tests and offline development (SPEC FR-10, docs/decisions.md). The embedding
    # model is fixed in phase 4.
    llm_provider: str = "deepseek"
    llm_request_timeout_seconds: float = Field(default=60.0, gt=0)
    llm_temperature: float = Field(default=0.0, ge=0.0, le=2.0)
    llm_max_output_tokens: int = Field(default=800, ge=1)
    # SecretStr keeps the key out of accidental ``repr``/logs; the builder unwraps it
    # only when constructing the adapter.
    deepseek_api_key: SecretStr | None = None
    deepseek_base_url: str = "https://api.deepseek.com"
    deepseek_model: str = Field(default="deepseek-flash", min_length=1)
    embedding_provider: str = "sentence_transformers"
    embedding_model: str = "intfloat/multilingual-e5-small"
    embedding_dim: int = Field(default=384, ge=1, le=16000)
    embedding_batch_size: int = Field(default=32, ge=1)
    # Sentence Transformers / Hugging Face cache. Empty uses the library default;
    # docker compose points it at a named volume so weights survive restarts.
    embedding_cache_dir: Path | None = Field(default=None)

    # Ingestion. Disabling background indexing keeps sources ``pending``; tests use
    # this to isolate catalog/upload behaviour from the crawler. Default is enabled.
    indexing_enabled: bool = True

    # Web crawler limits (SPEC FR-03, NFR-04).
    crawler_max_pages: int = Field(default=100, ge=1)
    crawler_max_depth: int = Field(default=2, ge=0)
    crawler_max_page_bytes: int = Field(default=5 * 1024 * 1024, ge=1)
    crawler_request_timeout_seconds: float = Field(default=15.0, gt=0)
    crawler_request_delay_seconds: float = Field(default=1.0, ge=0)
    crawler_max_redirects: int = Field(default=5, ge=0)
    crawler_respect_robots_txt: bool = True

    # Upload limits (SPEC FR-04, NFR-04).
    upload_max_pdf_bytes: int = Field(default=20 * 1024 * 1024, ge=1)
    upload_max_pdf_pages: int = Field(default=300, ge=1)
    upload_max_markdown_bytes: int = Field(default=2 * 1024 * 1024, ge=1)
    # Uploaded files are kept on disk; retention is not defined in the MVP
    # (see docs/decisions.md). In docker compose this path is a named volume.
    upload_dir: Path = Field(default=Path("data/uploads"))

    # Catalog seed (phase 2, step 3). The list itself is recorded in docs/decisions.md.
    seed_technologies_path: Path = Field(default_factory=_default_seed_path)

    # Chunking (SPEC 7.1) and retrieval (SPEC 7.3). 400/80 leave headroom under the
    # 512-token context of multilingual-e5-small while the token estimate is
    # approximate (see docs/decisions.md). Threshold semantics depend on the chosen
    # embedding model, so only a non-negative bound is enforced here.
    chunk_size_tokens: int = Field(default=400, ge=1)
    chunk_overlap_tokens: int = Field(default=80, ge=0)
    retrieval_top_k: int = Field(default=6, ge=1)
    retrieval_min_score: float = Field(default=0.0, ge=0.0, le=1.0)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the process-wide settings instance."""
    return Settings()
