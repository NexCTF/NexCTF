import os
import secrets
from typing import Annotated, Any, Literal
from urllib.parse import urlsplit

from fastapi_toolsets.logger import LoggingConfig, LogLevel
from pydantic import (
    AnyUrl,
    BeforeValidator,
    PostgresDsn,
    RedisDsn,
    computed_field,
    model_validator,
)
from pydantic_core import MultiHostUrl
from pydantic_settings import BaseSettings, SettingsConfigDict


def url_origin(url: str) -> str:
    """The ``scheme://host[:port]`` origin of *url*."""
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}"


def parse_cors(v: Any) -> list[str] | str:
    if isinstance(v, str) and not v.startswith("["):
        return [i.strip() for i in v.split(",")]
    elif isinstance(v, list | str):
        return v
    raise ValueError(v)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        # Use top level .env file (one level above ./backend/)
        env_file="../.env",
        env_ignore_empty=True,
        extra="ignore",
    )
    API_V1_STR: str = "/api/v1"
    SECRET_KEY: str = secrets.token_urlsafe(32)
    DOMAIN: str | None = None
    BACKEND_HOST: str = "http://localhost:8000"
    FRONTEND_HOST: str = "http://localhost:5173"
    ENVIRONMENT: Literal["development", "staging", "production"] = "development"

    @model_validator(mode="after")
    def derive_hosts_from_domain(self) -> Settings:
        """Fill the public URLs from DOMAIN, matching the Caddyfile in start.sh."""
        if not self.DOMAIN:
            return self
        derived = {
            "BACKEND_HOST": f"https://{self.DOMAIN}",
            "FRONTEND_HOST": f"https://{self.DOMAIN}",
            "S3_PUBLIC_URL": f"https://s3.{self.DOMAIN}",
        }
        for field, value in derived.items():
            if field not in self.model_fields_set or not getattr(self, field):
                setattr(self, field, value)
        return self

    DEFAULT_ADMIN_USERNAME: str = "admin"
    DEFAULT_ADMIN_PASSWORD: str | None = None
    DEFAULT_ADMIN_TOKEN: str | None = None

    @model_validator(mode="after")
    def require_secret_key_in_production(self) -> Settings:
        if self.ENVIRONMENT != "development" and "SECRET_KEY" not in os.environ:
            raise ValueError(
                "SECRET_KEY must be explicitly set via the SECRET_KEY environment "
                "variable in non-development environments. "
                'Generate one with: python -c "import secrets; print(secrets.token_urlsafe(32))"'
            )
        return self

    TRUSTED_PROXY_COUNT: int = 0

    LOG_LEVEL: Annotated[LogLevel, BeforeValidator(str.upper)] = "INFO"
    LOG_FORMAT: Literal["console", "json"] = "console"
    LOG_FILES: bool = False
    LOG_DIR: str = "/var/log/nexctf"
    LOG_MAX_BYTES: int = LoggingConfig.file_max_bytes
    LOG_BACKUPS: int = LoggingConfig.file_backups
    LOG_SQL: bool = False

    @model_validator(mode="after")
    def derive_log_defaults(self) -> Settings:
        """Outside development, render JSON and write log files unless set."""
        if self.ENVIRONMENT == "development":
            return self
        if "LOG_FORMAT" not in self.model_fields_set:
            self.LOG_FORMAT = "json"
        if "LOG_FILES" not in self.model_fields_set:
            self.LOG_FILES = True
        return self

    BACKEND_CORS_ORIGINS: Annotated[
        list[AnyUrl] | str, BeforeValidator(parse_cors)
    ] = []

    @computed_field
    @property
    def all_cors_origins(self) -> list[str]:
        return [url_origin(str(url)) for url in self.BACKEND_CORS_ORIGINS] + [
            url_origin(self.FRONTEND_HOST)
        ]

    POSTGRES_SERVER: str
    POSTGRES_PORT: int = 5432
    POSTGRES_USER: str
    POSTGRES_PASSWORD: str = ""
    POSTGRES_DB: str = ""
    POSTGRES_TLS: bool = False
    # Per web worker. Only POOL_SIZE connections stay open while idle; the
    # overflow ones are opened for a burst and closed once returned.
    POSTGRES_POOL_SIZE: int = 5
    POSTGRES_MAX_OVERFLOW: int = 20
    POSTGRES_POOL_TIMEOUT: int = 10
    POSTGRES_AUTH_POOL_SIZE: int = 2
    POSTGRES_AUTH_MAX_OVERFLOW: int = 8
    # Seconds a pooled connection may sit unused before it is pinged on checkout.
    POSTGRES_PING_AFTER_IDLE: float = 30.0

    @computed_field
    @property
    def SQLALCHEMY_DATABASE_URI(self) -> PostgresDsn:
        return PostgresDsn(
            MultiHostUrl.build(
                scheme="postgresql+asyncpg",
                username=self.POSTGRES_USER,
                password=self.POSTGRES_PASSWORD,
                host=self.POSTGRES_SERVER,
                port=self.POSTGRES_PORT,
                path=self.POSTGRES_DB,
                query="ssl=require" if self.POSTGRES_TLS else None,
            )
        )

    METRICS_ENABLED: bool = True
    METRICS_TOKEN: str | None = None

    @property
    def secure_cookies(self) -> bool:
        """Whether cookies carry the Secure flag: everywhere but development."""
        return self.ENVIRONMENT != "development"

    @property
    def session_cookie_name(self) -> str:
        """The session cookie's name, host-locked wherever cookies are Secure."""
        return "__Host-NexCTF" if self.secure_cookies else "NexCTF"

    @property
    def metrics_served(self) -> bool:
        """Whether /metrics is mounted: enabled, and token-protected outside dev."""
        return self.METRICS_ENABLED and (
            self.ENVIRONMENT == "development" or bool(self.METRICS_TOKEN)
        )

    MAX_UPLOAD_BYTES: int = 2 * 1024**3
    MAX_BODY_BYTES: int = 1024**2

    SSE_MAX_STREAMS: int = 1000
    SSE_MAX_PUBLIC_STREAMS: int = 1000
    SSE_MAX_STREAMS_PER_USER: int = 10
    SSE_MAX_PUBLIC_STREAMS_PER_IP: int = 500

    REDIS_HOST: str
    REDIS_PORT: int = 6379
    REDIS_PASSWORD: str = ""
    REDIS_DB: int = 0
    REDIS_TLS: bool = False

    @computed_field
    @property
    def REDIS_URL(self) -> RedisDsn:
        scheme = "rediss" if self.REDIS_TLS else "redis"
        auth = f":{self.REDIS_PASSWORD}@" if self.REDIS_PASSWORD else ""
        return RedisDsn(
            f"{scheme}://{auth}{self.REDIS_HOST}:{self.REDIS_PORT}/{self.REDIS_DB}"
        )

    S3_HOST: str
    S3_PORT: int
    S3_REGION: str = "us-east-1"
    S3_BUCKET: str
    S3_ACCESS_KEY: str
    S3_SECRET_KEY: str
    S3_TLS: bool = False
    S3_PUBLIC_URL: str | None = (
        None  # public-facing URL for presigned URLs (browser-accessible)
    )

    @computed_field
    @property
    def S3_URL(self) -> str:
        scheme = "https" if self.S3_TLS else "http"
        return f"{scheme}://{self.S3_HOST}:{self.S3_PORT}"

    @computed_field
    @property
    def S3_PRESIGN_URL(self) -> str:
        """Endpoint embedded in presigned URLs — must be reachable from the browser."""
        return self.S3_PUBLIC_URL or self.S3_URL


settings = Settings()
