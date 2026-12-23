from functools import lru_cache
from pathlib import Path
from typing import List

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR.parent / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    APP_NAME: str = "充电桩运维管理 AI Agent 平台"
    APP_ENV: str = "dev"
    APP_DEBUG: bool = True
    APP_HOST: str = "0.0.0.0"
    APP_PORT: int = 18000
    CORS_ORIGINS: List[str] = Field(
        default_factory=lambda: [
            "http://localhost:15173",
            "http://localhost:15174",
            "http://localhost:18080",
            "http://127.0.0.1:15173",
            "http://127.0.0.1:15174",
            "*",
        ]
    )

    # Database
    DATABASE_URL: str = f"sqlite+aiosqlite:///{(BASE_DIR / 'data' / 'charging_ops.db').as_posix()}"
    POSTGRES_CHECKPOINT_URI: str = ""

    # Redis & Queue
    REDIS_URL: str = ""
    RABBITMQ_URL: str = ""
    CELERY_BROKER_URL: str = ""
    CELERY_RESULT_BACKEND: str = ""

    # Storage
    STORAGE_TYPE: str = "local"
    LOCAL_STORAGE_DIR: str = str((BASE_DIR / "data" / "uploads").as_posix())
    REPORT_STORAGE_DIR: str = str((BASE_DIR / "data" / "reports").as_posix())
    MINIO_ENDPOINT: str = "localhost:9000"
    MINIO_ACCESS_KEY: str = "minioadmin"
    MINIO_SECRET_KEY: str = "minioadmin"
    MINIO_BUCKET: str = "charging-ops"
    MINIO_SECURE: bool = False

    # Vector Store & Embedding (默认 local 关键词零依赖；配 milvus + 云端 bge-m3 后自动切混合向量检索)
    VECTOR_STORE_BACKEND: str = "local"
    MILVUS_URI: str = "http://localhost:19530"
    MILVUS_TOKEN: str = ""
    MILVUS_COLLECTION: str = "charging_ops_kb"
    EMBEDDING_MODEL: str = "BAAI/bge-m3"
    EMBEDDING_PROVIDER: str = "auto"
    EMBEDDING_API_BASE: str = "https://api.siliconflow.cn/v1"
    EMBEDDING_API_KEY: str = ""
    EMBEDDING_API_MODEL: str = "BAAI/bge-m3"
    EMBEDDING_API_TIMEOUT: float = 15.0
    EMBEDDING_DIM: int = 1024
    RAG_VECTOR_WEIGHT: float = 0.72
    RAG_LEXICAL_WEIGHT: float = 0.28

    # LLM 主备双引擎配置 (主引擎: DeepSeek; 备用引擎: 智谱 GLM)
    LLM_PROVIDER: str = "deepseek"
    LLM_BASE_URL: str = "https://api.deepseek.com/v1"
    LLM_API_KEY: str = ""
    LLM_MODEL: str = "deepseek-chat"
    LLM_TEMPERATURE: float = 0.2
    LLM_TIMEOUT_SECONDS: int = 35

    ZHIPU_BASE_URL: str = "https://open.bigmodel.cn/api/paas/v4"
    ZHIPU_API_KEY: str = ""
    ZHIPU_MODEL: str = "glm-4-flash"
    ZHIPU_EMBEDDING_MODEL: str = "embedding-3"

    # Observability
    LANGCHAIN_TRACING_V2: bool = False
    LANGCHAIN_API_KEY: str = ""
    LANGCHAIN_PROJECT: str = "maintenance-agent"
    LANGFUSE_PUBLIC_KEY: str = ""
    LANGFUSE_SECRET_KEY: str = ""
    LANGFUSE_HOST: str = "https://cloud.langfuse.com"

    # Security
    JWT_SECRET_KEY: str = "charging-ops-ai-agent-super-secret-jwt-key-2026"
    JWT_ALGORITHM: str = "HS256"
    JWT_EXPIRE_MINUTES: int = 1440

    # External Integrations
    WECHAT_APP_ID: str = ""
    WECHAT_APP_SECRET: str = ""
    ENERGY_PLATFORM_API_URL: str = ""
    ENERGY_PLATFORM_API_KEY: str = ""
    PILE_PLATFORM_API_URL: str = ""
    POWER_MARKET_API_URL: str = ""
    WEATHER_API_URL: str = ""
    WEATHER_API_KEY: str = ""
    AMAP_API_KEY: str = ""

    # Notification Channels
    FEISHU_WEBHOOK_URL: str = ""
    FEISHU_WEBHOOK_SECRET: str = ""
    FEISHU_APP_ID: str = ""
    FEISHU_APP_SECRET: str = ""
    FEISHU_PERSONAL_CHAT_ID: str = ""
    SMTP_HOST: str = ""
    SMTP_PORT: int = 465
    SMTP_USER: str = ""
    SMTP_PASSWORD: str = ""
    SMTP_FROM: str = "ops@charging-ai.local"
    DINGTALK_WEBHOOK_URL: str = ""
    WECOM_WEBHOOK_URL: str = ""

    # Rate limit & Agent limits
    RATE_LIMIT_PER_MINUTE: int = 600
    MAX_REPLAN_COUNT: int = 3


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    Path(BASE_DIR / "data").mkdir(parents=True, exist_ok=True)
    Path(settings.LOCAL_STORAGE_DIR).mkdir(parents=True, exist_ok=True)
    Path(settings.REPORT_STORAGE_DIR).mkdir(parents=True, exist_ok=True)
    return settings
