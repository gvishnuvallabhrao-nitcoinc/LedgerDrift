from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    environment: str = "development"
    cors_origins: str = "http://localhost:5173"

    database_url: str = "postgresql+psycopg://ledgerdrift:ledgerdrift@localhost:5432/ledgerdrift"
    redis_url: str = "redis://localhost:6379/0"

    jwt_secret_key: str = "change-me"
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 60

    llm_provider: str = "anthropic"
    anthropic_api_key: str = ""
    anthropic_model: str = "claude-sonnet-5"
    openai_api_key: str = ""
    openai_model: str = "gpt-4.1"
    cohere_api_key: str = ""
    cohere_model: str = "command-r7b-12-2024"

    extraction_confidence_threshold: float = 0.75

    hubspot_api_key: str = ""
    xero_access_token: str = ""
    xero_tenant_id: str = ""
    # Bootstrap seed for the auto-refresh flow (app/services/xero_auth.py).
    # These come from the one-time manual OAuth exchange (see README). On
    # first use they seed the DB-backed token store; from then on the DB row
    # is the source of truth for the rotating refresh token, and .env is only
    # a fallback for a fresh database. Client id/secret never rotate.
    xero_client_id: str = ""
    xero_client_secret: str = ""
    xero_refresh_token: str = ""

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
