import pytest

from app.config import get_settings


@pytest.mark.parametrize(
    ("database_url", "secret", "origins", "message"),
    [
        (
            "sqlite:///./datastraw.db",
            "s" * 48,
            "https://roster.example.com",
            "requires a PostgreSQL DATABASE_URL",
        ),
        (
            "postgresql://user:pass@localhost/db",
            "short",
            "https://roster.example.com",
            "JWT_SECRET_KEY",
        ),
        (
            "postgresql://user:pass@localhost/db",
            "s" * 48,
            "http://roster.example.com",
            "HTTPS CORS_ORIGINS",
        ),
        (
            "postgresql://user:pass@localhost/db",
            "s" * 48,
            "",
            "HTTPS CORS_ORIGINS",
        ),
    ],
)
def test_production_configuration_rejects_unsafe_settings(
    monkeypatch, database_url: str, secret: str, origins: str, message: str
) -> None:
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("DATABASE_URL", database_url)
    monkeypatch.setenv("JWT_SECRET_KEY", secret)
    monkeypatch.setenv("CORS_ORIGINS", origins)

    with pytest.raises(ValueError, match=message):
        get_settings()


def test_production_configuration_accepts_postgresql_and_https_origins(
    monkeypatch,
) -> None:
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:pass@localhost/db")
    monkeypatch.setenv("JWT_SECRET_KEY", "s" * 48)
    monkeypatch.setenv(
        "CORS_ORIGINS", "https://roster.example.com, https://admin.example.com"
    )

    settings = get_settings()

    assert settings.database_url == "postgresql://user:pass@localhost/db"
    assert settings.cors_origins == (
        "https://roster.example.com",
        "https://admin.example.com",
    )
