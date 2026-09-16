import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from offer_api.main import app
from offer_api.core.security import create_access_token
from offer_api.db.models import User
from offer_api.db.session import get_session_factory
from offer_api.domain.enums import UserRole


@pytest.fixture(scope="session")
def client() -> TestClient:
    with TestClient(app) as test_client:
        yield test_client


def _get_or_create_user(email: str, full_name: str, role: UserRole) -> User:
    with get_session_factory()() as db, db.begin():
        user = db.scalar(select(User).where(User.email == email))
        if user is None:
            user = User(
                email=email,
                full_name=full_name,
                role=role,
                password_hash="test-password-hash",
                is_active=True,
            )
            db.add(user)
            db.flush()
            user_id = user.id
        else:
            user_id = user.id
        return db.get(User, user_id)


@pytest.fixture(scope="session")
def engineer_user() -> User:
    return _get_or_create_user("engineer@example.com", "Test Engineer", UserRole.ENGINEER)


@pytest.fixture(scope="session")
def director_user() -> User:
    return _get_or_create_user("director@example.com", "Test Director", UserRole.DIRECTOR)


@pytest.fixture(scope="session")
def admin_user() -> User:
    return _get_or_create_user("admin@example.com", "Test Administrator", UserRole.ADMIN)


@pytest.fixture(scope="session")
def engineer_headers(engineer_user: User) -> dict[str, str]:
    token = create_access_token(engineer_user.id)
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture(scope="session")
def director_headers(director_user: User) -> dict[str, str]:
    token = create_access_token(director_user.id)
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture(scope="session")
def admin_headers(admin_user: User) -> dict[str, str]:
    token = create_access_token(admin_user.id)
    return {"Authorization": f"Bearer {token}"}
