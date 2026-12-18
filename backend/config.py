from pathlib import Path
from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

_BACKEND_DIR = Path(__file__).resolve().parent


class Settings(BaseSettings):
    """Application settings loaded from backend/.env."""

    model_config = SettingsConfigDict(
        env_file=str(_BACKEND_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    supabase_url: str = Field(default="", validation_alias="SUPABASE_URL")
    supabase_publishable_key: str = Field(
        default="",
        validation_alias=AliasChoices("SUPABASE_PUBLISHABLE_KEY", "SUPABASE_ANON_KEY"),
    )
    supabase_secret_key: str = Field(
        default="",
        validation_alias=AliasChoices("SUPABASE_SECRET_KEY", "SUPABASE_SERVICE_ROLE_KEY"),
    )
    supabase_jwks_url: str = Field(default="", validation_alias="SUPABASE_JWKS_URL")
    supabase_jwt_secret: str = Field(default="", validation_alias="SUPABASE_JWT_SECRET")

    cors_origins: list[str] = Field(
        default=["http://localhost:5173"],
        validation_alias="CORS_ORIGINS",
    )

    azure_openai_endpoint: str = Field(default="", validation_alias="AZURE_OPENAI_ENDPOINT")
    azure_openai_api_key: str = Field(default="", validation_alias="AZURE_OPENAI_API_KEY")
    azure_openai_deployment: str = Field(
        default="gpt-4.1-mini", validation_alias="AZURE_OPENAI_DEPLOYMENT"
    )
    azure_openai_tpm: int = Field(default=200000, validation_alias="AZURE_OPENAI_TPM")
    azure_openai_rpm: int = Field(default=200, validation_alias="AZURE_OPENAI_RPM")

    gemini_api_key: str = Field(default="", validation_alias="GEMINI_API_KEY")
    openrouter_api_key: str = Field(
        default="",
        validation_alias=AliasChoices("OPENROUTER_API", "OPENROUTER_API_KEY"),
    )
    gemini_model: str = Field(default="gemini-3.5-flash-lite", validation_alias="GEMINI_MODEL")
    openrouter_model: str = Field(
        default="openrouter/free",
        validation_alias="OPENROUTER_MODEL",
    )
    llm_timeout_seconds: float = Field(default=30.0, validation_alias="LLM_TIMEOUT_SECONDS")

    # Performance & Concurrency Settings (2 vCPU / 4 GiB RAM defaults)
    embedding_batch_size: int = Field(default=32, validation_alias="EMBEDDING_BATCH_SIZE")
    db_write_batch_size: int = Field(default=150, validation_alias="DB_WRITE_BATCH_SIZE")
    vector_write_batch_size: int = Field(default=25, validation_alias="VECTOR_WRITE_BATCH_SIZE")
    fact_batch_size: int = Field(default=20, validation_alias="FACT_BATCH_SIZE")
    fact_max_batch_chars: int = Field(default=15000, validation_alias="FACT_MAX_BATCH_CHARS")
    document_concurrency: int = Field(default=2, validation_alias="DOCUMENT_CONCURRENCY")
    ocr_concurrency: int = Field(default=2, validation_alias="OCR_CONCURRENCY")
    llm_max_concurrency: int = Field(default=8, validation_alias="LLM_MAX_CONCURRENCY")
    summary_single_pass_max_chars: int = Field(
        default=240000, validation_alias="SUMMARY_SINGLE_PASS_MAX_CHARS"
    )

    @property
    def resolved_jwks_url(self) -> str:
        """Return explicit JWKS URL or derive it from SUPABASE_URL."""
        if self.supabase_jwks_url:
            return self.supabase_jwks_url
        if self.supabase_url:
            return f"{self.supabase_url.rstrip('/')}/auth/v1/.well-known/jwks.json"
        return ""


settings = Settings()

