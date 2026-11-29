from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field
from functools import lru_cache
from pathlib import Path
from typing import List

class Settings(BaseSettings):
    database_url: str = Field(default="sqlite+aiosqlite:///./claims_copilot.db")
    minio_endpoint: str = Field(default="http://localhost:9000")
    minio_access_key: str = Field(default="minioadmin")
    minio_secret_key: str = Field(default="minioadmin")
    minio_bucket: str = Field(default="evidence")
    mock_oidc: bool = Field(default=True)
    jwt_secret: str = Field(default="dev-secret-key-for-claims-copilot-tests-only")
    jwt_algorithm: str = Field(default="HS256")
    max_file_size_bytes: int = Field(default=10 * 1024 * 1024) # 10 MiB
    max_attachments_per_session: int = Field(default=10)
    allowed_media_types: List[str] = Field(
        default=["image/jpeg", "image/png", "application/pdf"]
    )
    evidence_storage_dir: str = Field(default="/tmp/claims_evidence")
    fixtures_dir: str = Field(
        default=str(Path(__file__).resolve().parents[2] / "fixtures" / "carriers")
    )

    # Gate 4: Pluggable LLM / Embedding Provider & Guardrails
    llm_provider: str = Field(default="mock")  # mock | ollama | litellm | gcp_vertex
    llm_base_url: str = Field(default="http://localhost:11434")
    llm_api_key: str = Field(default="")
    llm_model: str = Field(default="gemma4")
    embedding_model: str = Field(default="qllama/bge-small-en-v1.5")
    llm_timeout_seconds: float = Field(default=60.0)
    max_claim_model_cost_usd: float = Field(default=0.15)
    guardrail_mode: str = Field(default="builtin")  # builtin | llm_guard | gcp_model_armor

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

@lru_cache()
def get_settings() -> Settings:
    return Settings()
