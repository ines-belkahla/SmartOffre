from collections.abc import Generator

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from offer_api.api.dependencies import get_current_user, require_roles
from offer_api.core.security import (
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)
from offer_api.db.models import AuditEvent, User
from offer_api.db.session import get_db_session
from offer_api.domain.enums import UserRole
from offer_api.main import app
from offer_api.scripts.seed_users import SEED_USERS


def make_user(role: UserRole = UserRole.ENGINEER) -> User:
    return User(
        id=7,
        email="user@example.com",
        full_name="Test User",
        password_hash="not-used",
        role=role,
        is_active=True,
    )


def test_password_hashing_and_access_token_round_trip() -> None:
    encoded = hash_password("StrongPassword123!")

    assert encoded != "StrongPassword123!"
    assert verify_password("StrongPassword123!", encoded)
    assert not verify_password("wrong-password", encoded)
    assert decode_access_token(create_access_token(42)) == 42
    assert decode_access_token("invalid-token") is None


def test_current_user_endpoint_uses_authenticated_user() -> None:
    app.dependency_overrides[get_current_user] = lambda: make_user()
    try:
        response = TestClient(app).get("/api/v1/auth/me")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json()["role"] == "engineer"


def test_login_rejects_unknown_credentials() -> None:
    class EmptyDatabase:
        def scalar(self, _statement: object) -> None:
            return None

    def empty_database() -> Generator[EmptyDatabase, None, None]:
        yield EmptyDatabase()

    app.dependency_overrides[get_db_session] = empty_database
    try:
        response = TestClient(app).post(
            "/api/v1/auth/login",
            json={"email": "missing@example.com", "password": "wrong"},
        )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 401
    assert response.json()["detail"] == "Incorrect email or password"


def test_signup_creates_engineer_logs_audit_event_and_returns_token() -> None:
    class SignupDatabase:
        def __init__(self) -> None:
            self.added: list[object] = []
            self.committed = False

        def scalar(self, _statement: object) -> None:
            return None

        def add(self, value: object) -> None:
            self.added.append(value)

        def flush(self) -> None:
            user = self.added[0]
            assert isinstance(user, User)
            user.id = 23

        def commit(self) -> None:
            self.committed = True

        def rollback(self) -> None:
            raise AssertionError("Successful signup must not roll back")

    database = SignupDatabase()

    def signup_database() -> Generator[SignupDatabase, None, None]:
        yield database

    app.dependency_overrides[get_db_session] = signup_database
    try:
        response = TestClient(app).post(
            "/api/v1/auth/signup",
            json={
                "email": "New.User@Example.com",
                "full_name": "  New   User  ",
                "password": "StrongPassword123!",
            },
        )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 201
    assert response.json()["user"] == {
        "id": 23,
        "email": "new.user@example.com",
        "full_name": "New User",
        "role": "engineer",
    }
    assert decode_access_token(response.json()["access_token"]) == 23
    assert database.committed
    user, audit_event = database.added
    assert isinstance(user, User)
    assert verify_password("StrongPassword123!", user.password_hash)
    assert isinstance(audit_event, AuditEvent)
    assert audit_event.actor_id == user.id
    assert audit_event.event_type == "user.registered"
    assert audit_event.details == {"role": "engineer"}


def test_signup_rejects_duplicate_email() -> None:
    class ExistingUserDatabase:
        def scalar(self, _statement: object) -> int:
            return 1

    def existing_database() -> Generator[ExistingUserDatabase, None, None]:
        yield ExistingUserDatabase()

    app.dependency_overrides[get_db_session] = existing_database
    try:
        response = TestClient(app).post(
            "/api/v1/auth/signup",
            json={
                "email": "engineer@example.com",
                "full_name": "Another Engineer",
                "password": "StrongPassword123!",
            },
        )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 409
    assert response.json()["detail"] == "An account with this email already exists"


def test_signup_validates_password_and_full_name() -> None:
    response = TestClient(app).post(
        "/api/v1/auth/signup",
        json={"email": "new@example.com", "full_name": " ", "password": "short"},
    )

    assert response.status_code == 422
    fields = {error["loc"][-1] for error in response.json()["detail"]}
    assert fields == {"full_name", "password"}


def test_default_accounts_are_preserved() -> None:
    assert SEED_USERS == (
        ("engineer@example.com", "Test Engineer", UserRole.ENGINEER),
        ("director@example.com", "Test Director", UserRole.DIRECTOR),
        ("admin@example.com", "Test Administrator", UserRole.ADMIN),
    )


def test_role_dependency_rejects_wrong_role() -> None:
    director_only = require_roles(UserRole.DIRECTOR)

    with pytest.raises(HTTPException) as error:
        director_only(make_user(UserRole.ENGINEER))

    assert error.value.status_code == 403


def test_local_frontend_origin_is_allowed() -> None:
    response = TestClient(app).options(
        "/api/v1/auth/login",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "POST",
        },
    )

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"
