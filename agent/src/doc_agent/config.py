"""Runtime configuration, loaded from environment variables (and an optional .env file)."""

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BYTES_PER_MB = 1024 * 1024
# Used when DATABASE_URL is not set: a SQLite file, for local development.
DEFAULT_DATABASE_URL = "sqlite:///./data/agent.db"


class Settings(BaseSettings):
    """All agent settings. Required values have no default and fail fast when missing."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # LLM endpoint
    llm_base_url: str
    llm_api_key: SecretStr
    llm_auth_header: str = "Authorization"
    # Prefix placed before the key. Unset: "Bearer" on Authorization, the raw key on any other
    # header (e.g. the Agent Manager LLM proxy's API-Key), so no platform has to set it to blank.
    llm_auth_scheme: str = ""
    llm_chat_model: str
    llm_image_model: str
    # Classic Azure OpenAI endpoints (https://<resource>.openai.azure.com/openai/deployments/
    # <deployment>) need this as a query parameter on every request, e.g. "2024-12-01-preview".
    # Leave blank for a plain OpenAI-compatible endpoint.
    llm_api_version: str = ""
    llm_timeout_seconds: float = Field(default=120.0, gt=0)

    # Agent behaviour
    agent_max_steps: int = Field(default=8, ge=1, le=50)
    max_upload_mb: int = Field(default=25, ge=1, le=500)
    log_level: str = "INFO"

    # Storage. A SQLAlchemy URL. SQLite (the default) creates its tables at start-up. Microsoft
    # SQL Server needs the schema from database/mssql applied first, e.g.
    # mssql+mssqlpython://user@host:1433/doc_agent?Encrypt=yes
    database_url: str = DEFAULT_DATABASE_URL
    # Replaces the URL's password when set, so the secret can be supplied on its own.
    database_password: SecretStr = SecretStr("")

    # HTTP. The server binds every interface (it runs in a container) on this port.
    server_port: int = Field(default=8080, ge=1, le=65_535)
    cors_allowed_origins: str = "http://localhost:5173"

    # Tracing has no settings here: amp-instrumentation reads AMP_OTEL_ENDPOINT, AMP_AGENT_API_KEY
    # and AMP_TRACE_CONTENT from the environment before the app starts (see telemetry.py).

    @field_validator("llm_base_url", "llm_chat_model", "llm_image_model", "llm_auth_header")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("must not be blank")
        return stripped

    @field_validator("llm_api_key")
    @classmethod
    def _key_not_blank(cls, value: SecretStr) -> SecretStr:
        if not value.get_secret_value().strip():
            raise ValueError("must not be blank")
        return value

    @field_validator("llm_api_version")
    @classmethod
    def _strip(cls, value: str) -> str:
        return value.strip()

    @field_validator("database_url")
    @classmethod
    def _database_url_or_default(cls, value: str) -> str:
        return value.strip() or DEFAULT_DATABASE_URL

    @property
    def uses_default_database(self) -> bool:
        """Whether no database is configured, so the local SQLite file is used."""
        return self.database_url == DEFAULT_DATABASE_URL

    @property
    def max_upload_bytes(self) -> int:
        """Upload size limit in bytes."""
        return self.max_upload_mb * BYTES_PER_MB

    @property
    def cors_origins(self) -> list[str]:
        """Allowed browser origins, parsed from the comma-separated setting."""
        return [o.strip() for o in self.cors_allowed_origins.split(",") if o.strip()]
