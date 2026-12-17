import pytest
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, create_engine

from app.database import get_session, init_db
from app.main import app


@pytest.fixture(autouse=True)
def base_de_test():
    moteur_test = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    init_db(moteur_test)

    def get_session_test():
        with Session(moteur_test) as session:
            yield session

    app.dependency_overrides[get_session] = get_session_test
    yield
    app.dependency_overrides.clear()
    moteur_test.dispose()
