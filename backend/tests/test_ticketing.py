from decimal import Decimal

import pytest

from offer_api.db.models import Ticket, User
from offer_api.domain.enums import AssignmentMode, TicketStatus
from offer_api.domain.workflow import can_transition_ticket
from offer_api.services import ticketing
from offer_api.services.ticketing import assign_ticket, group_effort_rows
from ai.skill_reference import skill_codes_for_text


def test_each_effort_row_becomes_an_independent_prestation() -> None:
    groups = group_effort_rows({
        "effort_rows": [
            {"nature": "Integration", "profile_code": "DEV", "designation": "API", "jours_homme": 2, "task_ids": ["T1"]},
            {"nature": "integration", "profile_code": "dev", "designation": "Flux", "jours_homme": 3, "task_ids": ["T2"]},
            {"nature": "Recette", "profile_code": "QA", "designation": "Tests", "jours_homme": 1},
        ]
    })

    assert len(groups) == 3
    assert [item["estimated_person_days"] for item in groups] == [Decimal("2"), Decimal("3"), Decimal("1")]
    assert [item["designation"] for item in groups] == ["API", "Flux", "Tests"]
    assert groups[0]["task_ids"] == ["T1"]
    assert groups[2]["required_profile"] == "QA"


def test_invalid_effort_rows_cannot_create_work() -> None:
    assert group_effort_rows({"effort_rows": [{"jours_homme": 0}, {"jours_homme": "invalid"}]}) == []


def test_explicit_technologies_become_ticket_skill_requirements() -> None:
    rows = group_effort_rows({
        "effort_rows": [{
            "nature": "Integration",
            "designation": "Construire une API REST securisee avec OAuth",
            "profile_code": "INTEGRATION",
            "jours_homme": 3,
        }]
    })

    assert rows[0]["required_skills"] == ["REST_API", "OAUTH"]


def test_skill_keyword_matching_uses_word_boundaries() -> None:
    assert set(skill_codes_for_text("Service FastAPI avec une base Oracle")) == {"PYTHON", "ORACLE"}
    assert "GIT" not in skill_codes_for_text("Transformation digitale")


def test_ticket_workflow_allows_execution_and_reopening() -> None:
    assert can_transition_ticket(TicketStatus.ASSIGNED, TicketStatus.IN_PROGRESS)
    assert can_transition_ticket(TicketStatus.COMPLETED, TicketStatus.IN_PROGRESS)
    assert not can_transition_ticket(TicketStatus.READY, TicketStatus.COMPLETED)


def test_parent_ticket_cannot_be_assigned() -> None:
    ticket = Ticket(parent_id=None)
    with pytest.raises(ValueError, match="Parent tickets"):
        assign_ticket(object(), ticket, 1, AssignmentMode.MANUAL, 2)  # type: ignore[arg-type]


def test_admin_override_requires_reason_before_eligibility_is_bypassed() -> None:
    ticket = Ticket(parent_id=1, required_profile="DEV")
    with pytest.raises(ValueError, match="override reason"):
        assign_ticket(object(), ticket, 1, AssignmentMode.MANUAL, 2, override=True)  # type: ignore[arg-type]


def test_automatic_assignment_chooses_lowest_workload_after_eligibility(monkeypatch) -> None:
    lower_workload = User(id=10, full_name="Available Engineer", is_active=True)
    higher_skill = User(id=11, full_name="Senior Engineer", is_active=True)
    candidates = [
        {"user": lower_workload, "workload": Decimal("2"), "skill_score": 3},
        {"user": higher_skill, "workload": Decimal("4"), "skill_score": 5},
    ]
    monkeypatch.setattr(ticketing, "assignment_candidates", lambda *_args, **_kwargs: candidates)

    class Query:
        def filter(self, *_args):
            return self

        def update(self, *_args, **_kwargs):
            return None

    class Database:
        def query(self, *_args):
            return Query()

        def add(self, _instance):
            return None

    ticket = Ticket(
        id=20,
        offer_id=30,
        parent_id=1,
        required_profile="DEV",
        status=TicketStatus.READY,
    )

    selected = assign_ticket(
        Database(),  # type: ignore[arg-type]
        ticket,
        actor_id=1,
        mode=AssignmentMode.SKILLS_AVAILABILITY,
    )

    assert selected is lower_workload
    assert ticket.assignee_id == lower_workload.id
