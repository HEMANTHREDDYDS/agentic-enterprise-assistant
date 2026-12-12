from pydantic_settings import BaseSettings, SettingsConfigDict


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

    model_config = SettingsConfigDict(
        env_file=".env",
        extra="ignore"
    )


settings = Settings()