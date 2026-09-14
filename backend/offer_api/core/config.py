from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "SmartOffre API"
    environment: Literal["development", "test", "production"] = "development"
    api_v1_prefix: str = "/api/v1"
    database_url: str = (
        "postgresql+psycopg://offer_app:offer_app@localhost:5433/offer_workflow"
    )
    database_name_map: Path | None = None
    require_three_character_tables: bool = False
    oracle_max_identifier_length: int = 30
    redis_url: str = "redis://localhost:6379/0"
    ollama_url: str = "http://127.0.0.1:11434"
    jwt_secret_key: str = "development-only-change-this-key"
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 480
    cors_origins: list[str] = ["http://localhost:5173", "http://127.0.0.1:5173"]
    upload_max_bytes: int = 25 * 1024 * 1024
    docx_max_uncompressed_bytes: int = 200 * 1024 * 1024
    docx_max_entries: int = 5_000
    artifact_storage_root: Path = Path("data/offer-artifacts")
    clamscan_command: str = "clamscan"
    clamav_database_directory: Path | None = None
    antivirus_timeout_seconds: int = 120
    soffice_command: str = "soffice"
    conversion_timeout_seconds: int = 120
    conversion_concurrency: int = 1
    log_level: str = "INFO"

    @model_validator(mode="after")
    def validate_production_security(self) -> "Settings":
        if self.upload_max_bytes < 1:
            raise ValueError("upload_max_bytes must be positive")
        if self.docx_max_uncompressed_bytes < self.upload_max_bytes:
            raise ValueError("docx_max_uncompressed_bytes must not be smaller than upload_max_bytes")
        if self.docx_max_entries < 1:
            raise ValueError("docx_max_entries must be positive")
        if self.antivirus_timeout_seconds < 1 or self.conversion_timeout_seconds < 1:
            raise ValueError("Document processing timeouts must be positive")
        if self.conversion_concurrency < 1:
            raise ValueError("conversion_concurrency must be positive")
        if not 1 <= self.oracle_max_identifier_length <= 128:
            raise ValueError("oracle_max_identifier_length must be between 1 and 128")
        if self.environment != "production":
            return self
        if (
            len(self.jwt_secret_key) < 32
            or self.jwt_secret_key
            in {
                "development-only-change-this-key",
                "replace-with-a-long-random-secret",
            }
        ):
            raise ValueError("Production JWT secret must be non-default and at least 32 characters")
        if any("*" in origin or not origin.startswith("https://") for origin in self.cors_origins):
            raise ValueError("Production CORS origins must be explicit HTTPS URLs")
        return self

    model_config = SettingsConfigDict(
        env_file=".env",
        env_prefix="OFFER_APP_",
        extra="ignore",
    )


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    from offer_api.db.naming import configure_name_map

    configure_name_map(settings.database_name_map, settings.require_three_character_tables)
    return settings
