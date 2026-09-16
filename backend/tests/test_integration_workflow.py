from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from docx import Document
import pytest
from fastapi.testclient import TestClient

from offer_api.core.config import get_settings
from offer_api.db.models import Demand, Offer, OfferDocument, OfferRevision, User
from offer_api.db.session import get_session_factory
from offer_api.domain.enums import (
    AssignmentMode,
    ConversionStatus,
    DocumentSource,
    OfferStatus,
    RevisionOrigin,
    ScanStatus,
    TicketStatus,
)
from offer_api.services.artifact_storage import ArtifactStorage


def create_submittable_offer(engineer: User, title: str = "Integration Test Offer") -> Offer:
    settings = get_settings()
    storage = ArtifactStorage(settings.artifact_storage_root)

    # Generate a real minimal DOCX compliant with policy
    doc = Document()
    doc.add_heading(title, 0)
    doc.add_paragraph("Objet: Mise en place de service technique securise.")
    doc.add_paragraph("Prestations: Deploiement de Gateway API et integration.")
    
    # Save to bytes
    import io
    docx_stream = io.BytesIO()
    doc.save(docx_stream)
    docx_bytes = docx_stream.getvalue()

    with get_session_factory()() as db, db.begin():
        demand = Demand(
            engineer_id=engineer.id,
            source_text=f"Demande de test pour {title} avec besoins techniques detailles.",
            extracted_data={"client": "Test Client S.A.", "category": "integration"},
        )
        db.add(demand)
        db.flush()

        structure = {
            "client": "Test Client S.A.",
            "objet": title,
            "effort_rows": [
                {"nature": "Securite", "profile_code": "SEC", "jours_homme": 5, "description": "Audit de securite"},
                {"nature": "Developpement", "profile_code": "DEV", "jours_homme": 10, "description": "Implementation API"},
            ],
        }

        offer = Offer(
            demand_id=demand.id,
            engineer_id=engineer.id,
            title=title,
            offer_type="technical",
            current_content="Contenu technique detaille de l'offre.",
            current_structure=structure,
            current_quality={"compliance_rate": 1.0, "passed": True},
            confidence="haute",
            status=OfferStatus.DRAFT,
        )
        db.add(offer)
        db.flush()

        db.add(
            OfferRevision(
                offer_id=offer.id,
                revision_number=1,
                author_id=engineer.id,
                origin=RevisionOrigin.GENERATED,
                content=offer.current_content,
                structure=structure,
                quality=offer.current_quality,
                modification_percent=Decimal("0"),
            )
        )

        docx_key, docx_hash, docx_size = storage.write(offer.id, 1, "test.docx", docx_bytes)
        pdf_key, pdf_hash, pdf_size = storage.write(offer.id, 1, "preview.pdf", b"%PDF-1.4 test preview")

        db.add(
            OfferDocument(
                offer_id=offer.id,
                created_by_id=engineer.id,
                version_number=1,
                source=DocumentSource.GENERATED,
                offer_type="technical",
                original_name="test.docx",
                docx_storage_key=docx_key,
                docx_sha256=docx_hash,
                docx_size_bytes=docx_size,
                pdf_storage_key=pdf_key,
                pdf_sha256=pdf_hash,
                pdf_size_bytes=pdf_size,
                scan_status=ScanStatus.CLEAN,
                conversion_status=ConversionStatus.READY,
                extracted_text="Texte extrait du document Word pour audit et politique.",
                candidate_structure=structure,
                confirmed_structure=structure,
                confirmed_at=datetime.now(timezone.utc),
            )
        )
        db.flush()
        offer_id = offer.id

    with get_session_factory()() as db:
        return db.get(Offer, offer_id)


def test_e2e_happy_path_workflow(
    client: TestClient,
    engineer_user: User,
    engineer_headers: dict[str, str],
    director_headers: dict[str, str],
    admin_headers: dict[str, str],
) -> None:
    # 1. Create a submittable offer
    offer = create_submittable_offer(engineer_user, "Offre E2E Happy Path")
    offer_id = offer.id

    # 2. Engineer submits the offer
    submit_res = client.post(f"/api/v1/offers/{offer_id}/submit", headers=engineer_headers)
    assert submit_res.status_code == 200, submit_res.text
    assert submit_res.json()["status"] == "submitted"

    # 3. Director approves the offer
    review_res = client.post(
        f"/api/v1/offers/{offer_id}/reviews",
        json={"decision": "approve", "comment": "Offre technique validee."},
        headers=director_headers,
    )
    assert review_res.status_code == 200, review_res.text
    assert review_res.json()["status"] == "approved"

    # 4. Tickets automatically generated
    tickets_res = client.get(f"/api/v1/tickets?offer_id={offer_id}", headers=engineer_headers)
    assert tickets_res.status_code == 200
    tickets = tickets_res.json()
    assert len(tickets) >= 2, "Expected parent and at least 1 child ticket"

    parent_ticket = next((t for t in tickets if t["parent_id"] is None), None)
    assert parent_ticket is not None
    assert parent_ticket["status"] in {"ready", "assigned"}

    child_tickets = [t for t in tickets if t["parent_id"] is not None]
    assert len(child_tickets) >= 1
    target_child = child_tickets[0]

    # 5. Admin overrides ticket assignment to engineer
    assign_res = client.post(
        f"/api/v1/tickets/{target_child['id']}/assignment/override",
        json={"mode": "manual", "assignee_id": engineer_user.id, "reason": "Test assign"},
        headers=admin_headers,
    )
    assert assign_res.status_code == 200
    assert assign_res.json()["status"] == "assigned"

    # 6. Progress ticket through status state machine
    # assigned -> in_progress
    start_res = client.post(
        f"/api/v1/tickets/{target_child['id']}/status",
        json={"status": "in_progress"},
        headers=engineer_headers,
    )
    assert start_res.status_code == 200
    assert start_res.json()["status"] == "in_progress"

    # in_progress -> completed
    complete_res = client.post(
        f"/api/v1/tickets/{target_child['id']}/status",
        json={"status": "completed"},
        headers=engineer_headers,
    )
    assert complete_res.status_code == 200
    assert complete_res.json()["status"] == "completed"

    # 7. Verify parent ticket aggregated progress
    parent_res = client.get(f"/api/v1/tickets/{parent_ticket['id']}", headers=engineer_headers)
    assert parent_res.status_code == 200
    assert parent_res.json()["progress_percent"] > 0


def test_review_changes_requested_cycle(
    client: TestClient,
    engineer_user: User,
    engineer_headers: dict[str, str],
    director_headers: dict[str, str],
) -> None:
    offer = create_submittable_offer(engineer_user, "Offre Revue Rejet")
    offer_id = offer.id

    # Submit
    client.post(f"/api/v1/offers/{offer_id}/submit", headers=engineer_headers)

    # Director tries to request changes without comment -> 422
    fail_res = client.post(
        f"/api/v1/offers/{offer_id}/reviews",
        json={"decision": "request_changes", "comment": ""},
        headers=director_headers,
    )
    assert fail_res.status_code == 422

    # Director requests changes with comment -> 200
    req_res = client.post(
        f"/api/v1/offers/{offer_id}/reviews",
        json={"decision": "request_changes", "comment": "Veuillez reviser le chiffrage J/H."},
        headers=director_headers,
    )
    assert req_res.status_code == 200
    assert req_res.json()["status"] == "changes_requested"

    # Engineer resubmits
    resubmit_res = client.post(f"/api/v1/offers/{offer_id}/submit", headers=engineer_headers)
    assert resubmit_res.status_code == 200
    assert resubmit_res.json()["status"] == "submitted"

    # Director rejects offer
    reject_res = client.post(
        f"/api/v1/offers/{offer_id}/reviews",
        json={"decision": "reject", "comment": "Projet annule par le client."},
        headers=director_headers,
    )
    assert reject_res.status_code == 200
    assert reject_res.json()["status"] == "rejected"

    # Rejected offer is in terminal state; cannot be submitted again
    terminal_res = client.post(f"/api/v1/offers/{offer_id}/submit", headers=engineer_headers)
    assert terminal_res.status_code == 409


def test_role_security_and_draft_deletion(
    client: TestClient,
    engineer_user: User,
    engineer_headers: dict[str, str],
    director_headers: dict[str, str],
) -> None:
    offer = create_submittable_offer(engineer_user, "Offre Securite et Deletion")
    offer_id = offer.id

    # 1. Engineer forbidden from calling Director review endpoint
    eng_review_res = client.post(
        f"/api/v1/offers/{offer_id}/reviews",
        json={"decision": "approve", "comment": "Tentative frauduleuse"},
        headers=engineer_headers,
    )
    assert eng_review_res.status_code == 403

    # 2. Director forbidden from submitting offer
    dir_submit_res = client.post(f"/api/v1/offers/{offer_id}/submit", headers=director_headers)
    assert dir_submit_res.status_code == 403

    # 3. Engineer deletes draft offer -> 204
    del_res = client.delete(f"/api/v1/offers/{offer_id}", headers=engineer_headers)
    assert del_res.status_code == 204

    # 4. Verifying offer is deleted
    get_res = client.get(f"/api/v1/offers/{offer_id}", headers=engineer_headers)
    assert get_res.status_code == 404
