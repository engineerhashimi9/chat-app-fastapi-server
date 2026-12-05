from functools import lru_cache
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    secret_key: str = Field(..., min_length=16, alias="SECRET_KEY")
    database_url: str = Field(
        default="sqlite+aiosqlite:///./users.db",
        alias="DATABASE_URL",
    )
    cors_allowed_origins: str = Field(default="*", alias="CORS_ALLOWED_ORIGINS")
    jwt_algorithm: str = Field(default="HS256", alias="JWT_ALGORITHM")
    token_max_age_seconds: int = Field(
        default=86400, gt=0, alias="TOKEN_MAX_AGE_SECONDS"
    )
    auto_create_tables: bool = Field(default=True, alias="AUTO_CREATE_TABLES")
    db_ssl: bool = Field(default=False, alias="DB_SSL")
    redis_url: str | None = Field(default=None, alias="REDIS_URL")

    def resolved_database_config(self) -> tuple[str, dict[str, Any]]:
        url = self.database_url.strip()
        connect_args: dict[str, Any] = {}

        if url.startswith("sqlite:///") and not url.startswith("sqlite+aiosqlite:///"):
            url = url.replace("sqlite:///", "sqlite+aiosqlite:///", 1)
        elif url.startswith("postgres://"):
            url = url.replace("postgres://", "postgresql+asyncpg://", 1)
        elif url.startswith("postgresql://"):
            url = url.replace("postgresql://", "postgresql+asyncpg://", 1)

        if url.startswith("postgresql+asyncpg://"):
            parts = urlsplit(url)
            query_items = parse_qsl(parts.query, keep_blank_values=True)
            sslmode = next(
                (value for key, value in reversed(query_items) if key == "sslmode"),
                None,
            )
            query_items = [
                (key, value) for key, value in query_items if key != "sslmode"
            ]
            if self.db_ssl or (sslmode and sslmode.lower() != "disable"):
                connect_args["ssl"] = "require"
            url = urlunsplit(
                (
                    parts.scheme,
                    parts.netloc,
                    parts.path,
                    urlencode(query_items, doseq=True),
                    parts.fragment,
                )
            )

        return url, connect_args

    @property
    def cors_origins_list(self) -> list[str]:
        raw = self.cors_allowed_origins.strip()
        if raw == "*":
            return ["*"]
        return [origin.strip() for origin in raw.split(",") if origin.strip()]

    @property
    def socketio_cors_origins(self) -> str | list[str]:
        raw = self.cors_allowed_origins.strip()
        return "*" if raw == "*" else self.cors_origins_list


@lru_cache
def get_settings() -> Settings:
    return Settings()
