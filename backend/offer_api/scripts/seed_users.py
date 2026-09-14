from __future__ import annotations

import argparse

from sqlalchemy import func, select

from offer_api.core.config import get_settings
from offer_api.core.security import hash_password
from offer_api.db.models import User
from offer_api.db.session import get_session_factory
from offer_api.domain.enums import UserRole

SEED_USERS = (
    ("engineer@example.com", "Test Engineer", UserRole.ENGINEER),
    ("director@example.com", "Test Director", UserRole.DIRECTOR),
    ("admin@example.com", "Test Administrator", UserRole.ADMIN),
)


def seed_users(password: str, reset_passwords: bool = False) -> tuple[int, int]:
    created = 0
    existing = 0
    with get_session_factory()() as database, database.begin():
        for email, full_name, role in SEED_USERS:
            user = database.scalar(
                select(User).where(func.lower(User.email) == email.lower())
            )
            if user is None:
                database.add(
                    User(
                        email=email,
                        full_name=full_name,
                        role=role,
                        password_hash=hash_password(password),
                    )
                )
                created += 1
            else:
                existing += 1
                if reset_passwords:
                    user.password_hash = hash_password(password)
                    user.full_name = full_name
                    user.role = role
                    user.is_active = True
    return created, existing


def main() -> None:
    if get_settings().environment == "production":
        raise SystemExit("Refusing to seed test users in production")

    parser = argparse.ArgumentParser(description="Create local test users")
    parser.add_argument("--password", required=True, help="Shared local test password")
    parser.add_argument(
        "--reset-passwords",
        action="store_true",
        help="Reset passwords and roles when test users already exist",
    )
    args = parser.parse_args()
    if len(args.password) < 8:
        raise SystemExit("The test password must contain at least 8 characters")

    created, existing = seed_users(args.password, args.reset_passwords)
    print(f"Test users ready: {created} created, {existing} already existed.")
    for email, _, role in SEED_USERS:
        print(f"- {role.value}: {email}")


if __name__ == "__main__":
    main()
