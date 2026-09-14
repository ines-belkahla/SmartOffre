from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from offer_api.api.routes.auth import _engineer_only
from offer_api.domain.enums import UserRole
from offer_api.schemas.auth import EngineerProfileUpdate


def test_engineer_profile_input_is_normalized_and_deduplicated() -> None:
    payload = EngineerProfileUpdate(
        profile_code=" dev ",
        skills=[" Python ", "python", "Oracle", ""],
    )

    assert payload.profile_code == "DEV"
    assert payload.skills == ["Python", "Oracle"]


def test_engineer_profile_rejects_oversized_skills() -> None:
    with pytest.raises(ValidationError):
        EngineerProfileUpdate(profile_code="DEV", skills=["x" * 81])


@pytest.mark.parametrize("role", [UserRole.DIRECTOR, UserRole.ADMIN])
def test_operational_profile_is_engineer_only(role: UserRole) -> None:
    with pytest.raises(HTTPException) as forbidden:
        _engineer_only(SimpleNamespace(role=role))

    assert forbidden.value.status_code == 403


def test_engineer_can_access_operational_profile() -> None:
    _engineer_only(SimpleNamespace(role=UserRole.ENGINEER))
