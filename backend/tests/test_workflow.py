import pytest

from offer_api.domain.enums import OfferStatus, UserRole
from offer_api.domain.workflow import can_transition


def test_application_roles_are_explicit() -> None:
    assert {role.value for role in UserRole} == {"engineer", "director", "admin"}


@pytest.mark.parametrize(
    ("current", "target"),
    [
        (OfferStatus.DRAFT, OfferStatus.SUBMITTED),
        (OfferStatus.SUBMITTED, OfferStatus.CHANGES_REQUESTED),
        (OfferStatus.SUBMITTED, OfferStatus.REJECTED),
        (OfferStatus.SUBMITTED, OfferStatus.APPROVED),
        (OfferStatus.CHANGES_REQUESTED, OfferStatus.SUBMITTED),
    ],
)
def test_valid_offer_transitions(current: OfferStatus, target: OfferStatus) -> None:
    assert can_transition(current, target)


@pytest.mark.parametrize("terminal", [OfferStatus.REJECTED, OfferStatus.APPROVED])
def test_terminal_offer_states_cannot_transition(terminal: OfferStatus) -> None:
    assert not can_transition(terminal, OfferStatus.DRAFT)
