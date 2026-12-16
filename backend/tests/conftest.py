import os
import secrets
from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

os.environ["JWT_SECRET_KEY"] = secrets.token_urlsafe(48)

from app.database import create_database_engine, get_db
from app.main import app
from app.models import Base
from app.services.seed import seed_data


@pytest.fixture(autouse=True)
def clear_gemini_api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)


@pytest.fixture(scope="session")
def test_engine():
    engine = create_database_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    yield engine
    engine.dispose()


@pytest.fixture(scope="session")
def session_factory(test_engine):
    return sessionmaker(bind=test_engine, autoflush=False, expire_on_commit=False)


@pytest.fixture(scope="session")
def seeded_database(session_factory):
    with session_factory.begin() as db:
        seed_data(db)
    return session_factory


@pytest.fixture
def db_session(seeded_database) -> Generator[Session, None, None]:
    with seeded_database() as db:
        yield db


@pytest.fixture
def client(seeded_database):
    def override_get_db() -> Generator[Session, None, None]:
        with seeded_database() as db:
            yield db

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()
