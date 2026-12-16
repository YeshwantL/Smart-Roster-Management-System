import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    database_url: str
    jwt_secret_key: str
    jwt_algorithm: str
    access_token_expire_minutes: int
    cors_origins: tuple[str, ...]
    smtp_host: str
    smtp_port: int
    smtp_username: str
    smtp_password: str
    smtp_from_email: str
    smtp_use_tls: bool
    smtp_timeout_seconds: int
    ai_api_key: str
    gemini_api_key: str
    gemini_model: str
    ai_model_provider: str
    ai_model: str
    ai_base_url: str
    ai_timeout_seconds: int


def get_settings() -> Settings:
    app_env = os.getenv("APP_ENV", "development").strip().lower()
    if app_env not in {"development", "production"}:
        raise ValueError("APP_ENV must be development or production")

    database_url = os.getenv("DATABASE_URL", "sqlite:///./datastraw.db")
    jwt_secret_key = os.getenv("JWT_SECRET_KEY", "")
    origins = os.getenv(
        "CORS_ORIGINS",
        "http://localhost:5173,http://127.0.0.1:5173",
    )
    cors_origins = tuple(
        origin.strip() for origin in origins.split(",") if origin.strip()
    )
    if app_env == "production":
        if not database_url.lower().startswith(
            ("postgres://", "postgresql://", "postgresql+psycopg://")
        ):
            raise ValueError("APP_ENV=production requires a PostgreSQL DATABASE_URL")
        if len(jwt_secret_key.encode("utf-8")) < 32:
            raise ValueError(
                "APP_ENV=production requires a JWT_SECRET_KEY of at least 32 characters"
            )
        if not cors_origins or any(
            not origin.lower().startswith("https://") for origin in cors_origins
        ):
            raise ValueError(
                "APP_ENV=production requires HTTPS CORS_ORIGINS"
            )

    access_token_expire_minutes = int(
        os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", "30")
    )
    if access_token_expire_minutes < 1:
        raise ValueError("ACCESS_TOKEN_EXPIRE_MINUTES must be positive")
    smtp_port = int(os.getenv("SMTP_PORT", "587"))
    smtp_timeout_seconds = int(os.getenv("SMTP_TIMEOUT_SECONDS", "10"))
    ai_timeout_seconds = int(os.getenv("AI_TIMEOUT_SECONDS", "12"))
    if not 1 <= smtp_port <= 65535:
        raise ValueError("SMTP_PORT must be between 1 and 65535")
    if smtp_timeout_seconds < 1:
        raise ValueError("SMTP_TIMEOUT_SECONDS must be positive")
    if ai_timeout_seconds < 1:
        raise ValueError("AI_TIMEOUT_SECONDS must be positive")

    return Settings(
        database_url=database_url,
        jwt_secret_key=jwt_secret_key,
        jwt_algorithm=os.getenv("JWT_ALGORITHM", "HS256"),
        access_token_expire_minutes=access_token_expire_minutes,
        cors_origins=cors_origins,
        smtp_host=os.getenv("SMTP_HOST", "").strip(),
        smtp_port=smtp_port,
        smtp_username=os.getenv("SMTP_USERNAME", ""),
        smtp_password=os.getenv("SMTP_PASSWORD", ""),
        smtp_from_email=os.getenv("SMTP_FROM_EMAIL", "").strip(),
        smtp_use_tls=os.getenv("SMTP_USE_TLS", "true").lower()
        in {"true", "1", "yes"},
        smtp_timeout_seconds=smtp_timeout_seconds,
        ai_api_key=os.getenv("AI_API_KEY", "").strip(),
        gemini_api_key=os.getenv("GEMINI_API_KEY", "").strip(),
        gemini_model=os.getenv("GEMINI_MODEL", "gemini-4-hydrogen").strip()
        or "gemini-4-hydrogen",
        ai_model_provider=os.getenv(
            "AI_MODEL_PROVIDER", "openai_compatible"
        ).strip().lower(),
        ai_model=os.getenv("AI_MODEL", "gpt-4o-mini").strip(),
        ai_base_url=os.getenv(
            "AI_BASE_URL", "https://api.openai.com/v1"
        ).strip().rstrip("/"),
        ai_timeout_seconds=ai_timeout_seconds,
    )
