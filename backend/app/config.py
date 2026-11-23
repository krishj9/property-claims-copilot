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

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

@lru_cache()
def get_settings() -> Settings:
    return Settings()
