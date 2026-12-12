from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url


class Settings(BaseSettings):
    RESEARCH_DATABASE_URL: str = ""
    POSTGRES_DB: str = "enterprise_db"

    POSTGRES_USER: str = "enterprise_user"

    POSTGRES_PASSWORD: str = ""

    AGENT_DB_PASSWORD: str = ""

    AGENT_DATABASE_URL: str = ""

    APP_NAME: str = "Agentic Enterprise Assistant"
    APP_ENV: str = "development"

    LLM_PROVIDER: str = "ollama"

    OLLAMA_MODEL: str = "qwen2.5:7b"
    OLLAMA_BASE_URL: str = "http://localhost:11434"

    AZURE_OPENAI_API_KEY: str = ""
    AZURE_OPENAI_ENDPOINT: str = ""
    AZURE_OPENAI_DEPLOYMENT: str = ""
    AZURE_OPENAI_API_VERSION: str = ""

    DATABASE_URL: str = ""

    # Phase 6: MCP integration. The graph reaches the
    # database and documents only through the local
    # MCP server when MCP_ENABLED is true.
    MCP_ENABLED: bool = True
    MCP_TRANSPORT: str = "stdio"
    MCP_SERVER_MODULE: str = "mcp_server.server"
    MCP_TOOL_TIMEOUT_SECONDS: float = 60.0
    MCP_MAX_RETRIES: int = 2
    MCP_SQL_MAX_ROWS: int = 500
    MCP_SQL_TIMEOUT_MS: int = 10000
    MCP_MAX_TOP_K: int = 10
    MCP_LOG_LEVEL: str = "INFO"

    # Phase 7: persistent memory, checkpoints, approval.
    # Separate database; memory_user cannot read business
    # data. Empty MEMORY_DATABASE_URL disables persistence.
    MEMORY_DB_NAME: str = "enterprise_memory"
    MEMORY_TEST_DB_NAME: str = "enterprise_memory_test"
    MEMORY_DB_PASSWORD: str = ""
    MEMORY_DATABASE_URL: str = ""
    MEMORY_HISTORY_LIMIT: int = 10
    MEMORY_HISTORY_CHAR_BUDGET: int = 4000
    MEMORY_TOP_K: int = 3
    MEMORY_SIMILARITY_THRESHOLD: float = 0.35
    # Comma-separated user ids allowed to approve any
    # thread's report; a thread owner may always approve
    # their own. Identities must come from trusted auth.
    APPROVER_USER_IDS: str = ""
    # Development-only CLI identity (never trust in a
    # service; Phase 9 adds real authentication).
    DEV_USER_ID: str = ""
    APPROVAL_LOCK_TIMEOUT_SECONDS: float = 30.0

    # Phase 8: churn model tracked and registered with
    # local MLflow. Empty tracking URI means the SQLite
    # store in ./mlruns (nothing leaves this machine).
    MLFLOW_TRACKING_URI: str = ""
    CHURN_MODEL_NAME: str = "churn_classifier"
    CHURN_MODEL_ALIAS: str = "champion"
    # A model is promoted only if its held-out ROC AUC
    # reaches this value and is not worse than the
    # current champion's.
    CHURN_MIN_ROC_AUC: float = 0.80
    CHURN_HIGH_RISK_THRESHOLD: float = 0.60
    CHURN_MEDIUM_RISK_THRESHOLD: float = 0.30

    # Phase 9: API authentication. Users live in
    # memory.app_users and are managed only with
    # python -m backend.users. The API refuses to start
    # without a secret of at least 32 characters.
    AUTH_JWT_SECRET: str = ""
    AUTH_TOKEN_MINUTES: int = 30
    AUTH_MAX_FAILED_LOGINS: int = 5
    AUTH_LOCKOUT_MINUTES: int = 15
    # When true, a report must be approved by an approver
    # other than the person who asked for it.
    AUTH_REQUIRE_INDEPENDENT_APPROVAL: bool = False
    API_HOST: str = "127.0.0.1"
    API_PORT: int = 8000
    API_BASE_URL: str = "http://127.0.0.1:8000"
    API_MAX_BODY_BYTES: int = 65536
    API_REQUEST_TIMEOUT_SECONDS: float = 900.0

    # Phase 10: LLM cost per 1,000 tokens (0 for the local
    # model; set the provider's prices for Azure OpenAI).
    LLM_COST_PER_1K_INPUT_TOKENS: float = 0.0
    LLM_COST_PER_1K_OUTPUT_TOKENS: float = 0.0

    # Phase 11: inside Docker the database host is the
    # compose service name, not localhost. When DB_HOST is
    # set, every database URL keeps its user, password and
    # database but points at this host.
    DB_HOST: str = ""

    model_config = SettingsConfigDict(
        env_file=".env",
        extra="ignore"
    )

    @model_validator(mode="after")
    def _apply_db_host(self):

        if not self.DB_HOST:
            return self

        for name in (
            "DATABASE_URL",
            "AGENT_DATABASE_URL",
            "RESEARCH_DATABASE_URL",
            "MEMORY_DATABASE_URL",
        ):
            value = getattr(self, name)
            if value:
                rewritten = make_url(value).set(host=self.DB_HOST)
                object.__setattr__(
                    self, name,
                    rewritten.render_as_string(hide_password=False),
                )

        return self


settings = Settings()