import pytest
from fastapi import HTTPException

from offer_api.api.routes import offers as offers_route
from offer_api.db.models import Demand, Offer, User
from offer_api.domain.enums import OfferStatus, UserRole


class RecordingDatabase:
    def __init__(self) -> None:
        self.statement = None
        self.committed = False

    def add(self, _instance: object) -> None:
        pass

    def execute(self, statement: object) -> None:
        self.statement = statement

    def commit(self) -> None:
        self.committed = True


def test_engineer_cannot_delete_submitted_offer(monkeypatch) -> None:
    engineer = User(id=7, role=UserRole.ENGINEER)
    demand = Demand(id=11, engineer_id=engineer.id, source_text="Client demand")
    offer = Offer(
        id=13,
        demand_id=demand.id,
        engineer_id=engineer.id,
        status=OfferStatus.SUBMITTED,
        title="Submitted offer",
        current_content="Content",
        demand=demand,
    )
    database = RecordingDatabase()
    monkeypatch.setattr(offers_route, "load_offer", lambda _database, _offer_id: offer)

    with pytest.raises(HTTPException) as error:
        offers_route.delete_offer(offer.id, database, engineer)

    assert error.value.status_code == 409
    assert database.statement is None
    assert not database.committed


def test_engineer_can_delete_owned_draft_via_database_cascade(monkeypatch) -> None:
    engineer = User(id=7, role=UserRole.ENGINEER)
    demand = Demand(id=11, engineer_id=engineer.id, source_text="Client demand")
    offer = Offer(
        id=13,
        demand_id=demand.id,
        engineer_id=engineer.id,
        status=OfferStatus.DRAFT,
        title="Draft offer",
        current_content="Content",
        demand=demand,
    )
    database = RecordingDatabase()
    monkeypatch.setattr(offers_route, "load_offer", lambda _database, _offer_id: offer)

    response = offers_route.delete_offer(offer.id, database, engineer)

    assert response.status_code == 204
    assert database.statement.table.name == "demands"
    assert database.committed
