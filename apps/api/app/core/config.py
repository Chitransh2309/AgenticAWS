from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # Core
    DATABASE_URL: str = "postgresql+psycopg2://agentic:agentic@localhost:5432/agentic_aws"
    REDIS_URL: str = "redis://localhost:6379/0"
    JWT_SECRET: str = "dev-secret-change-me"
    JWT_ALGORITHM: str = "HS256"
    JWT_ACCESS_TOKEN_EXPIRE_MINUTES: int = 60
    JWT_REFRESH_TOKEN_EXPIRE_DAYS: int = 30
    # Dev-only default (valid Fernet key) so local Docker Compose works out of the box.
    # MUST be overridden with a real secret in any shared/production environment.
    # An empty value in .env (e.g. an unfilled template line) falls back to
    # this default too -- see _default_encryption_key below -- rather than
    # crashing Fernet() with an invalid empty key.
    APP_ENCRYPTION_KEY: str = "qi2J0FK_uTOE_cgAMruhU4E6Jv7bG9i5e6gsQ9XYqQ8="

    # AWS tool-execution connection (plan §3)
    BACKEND_AWS_ACCOUNT_ID: str = ""
    CFN_TEMPLATE_URL: str = ""
    DEFAULT_ASSUME_ROLE_DURATION_SECONDS: int = 3600
    APPROVAL_EXPIRY_MINUTES: int = 30

    # LLM / Bedrock Mantle (plan §4)
    LLM_MODEL_ID: str = "openai.gpt-oss-120b"
    LLM_MANTLE_BASE_URL: str = ""
    LLM_REGION: str = "ap-south-1"
    BEDROCK_API_KEY: str = ""

    # Project uploads (plan §11.4.4)
    PROJECT_UPLOADS_BUCKET: str = ""

    # Auth / credits (plan §3A, §5A)
    GOOGLE_CLIENT_ID: str = ""
    GOOGLE_CLIENT_SECRET: str = ""
    EXCHANGE_RATE_USD_INR: float = 87.00
    SIGNUP_BONUS_CREDITS: int = 500  # paise

    @model_validator(mode="after")
    def _default_mantle_base_url(self) -> "Settings":
        if not self.LLM_MANTLE_BASE_URL:
            self.LLM_MANTLE_BASE_URL = f"https://bedrock-mantle.{self.LLM_REGION}.api.aws/v1"
        return self

    @model_validator(mode="after")
    def _default_encryption_key(self) -> "Settings":
        if not self.APP_ENCRYPTION_KEY:
            self.APP_ENCRYPTION_KEY = self.model_fields["APP_ENCRYPTION_KEY"].default
        return self


settings = Settings()
