import json
from pathlib import Path

import pytest
from docx import Document as WordDocument

from ai import cli
from ai.evidence_schemas import (
    BusinessReferenceEvidence,
    EvidenceDocument,
    RoleClassification,
    SourceBlock,
)
from ai.extract import (
    _add_deterministic_actions_and_resources,
    _normalize_effort_evidence,
    apply_evidence_feedback,
    extract_evidence_document,
)
from ai.effort_reference import load_profiles, load_resource_aliases
from ai.ingestion import extraire_blocs, extraire_texte
from ai.linking import load_confirmed_evidence_documents


def _word_file(path: Path) -> Path:
    document = WordDocument()
    document.add_paragraph("Demande d'amélioration du parcours")
    table = document.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "Ressource"
    table.cell(0, 1).text = "J/H"
    table.cell(1, 0).text = "Opération"
    table.cell(1, 1).text = "3"
    document.save(path)
    return path


def test_docx_blocks_preserve_paragraph_and_table_rows(tmp_path):
    path = _word_file(tmp_path / "source.docx")

    blocks = extraire_blocs(path)

    assert [(block.block_id, block.kind) for block in blocks[:3]] == [
        ("docx:b1", "paragraph"),
        ("docx:b2", "table_row"),
        ("docx:b3", "table_row"),
    ]
    assert blocks[1].text == "Ressource\tJ/H"
    assert "Opération\t3" in extraire_texte(path)


def test_unsupported_ingestion_type_is_rejected(tmp_path):
    path = tmp_path / "source.txt"
    path.write_text("text", encoding="utf-8")

    with pytest.raises(ValueError, match="expected PDF or DOCX"):
        extraire_blocs(path)


def test_evidence_extraction_stays_candidate_and_removes_false_refs(tmp_path):
    path = _word_file(tmp_path / "process.docx")

    def fake_model(_prompt, _system, output_type, **_options):
        if output_type is RoleClassification:
            return RoleClassification(
                role="business_process_reference",
                confidence=0.95,
                signals=["parcours", "règles"],
            )
        return output_type.model_validate({
            "payload": {
                "document_role": "business_process_reference",
                "domain": "assurance",
                "processes": [{
                    "name": "Souscription",
                    "steps": ["Paiement", "Emission contrat"],
                    "source_refs": ["docx:b1", "invented:p9"],
                }],
                "rules": [],
                "unresolved_items": [],
            },
            "extraction_issues": [],
        })

    evidence = extract_evidence_document(path, generate_model=fake_model)

    assert evidence.review_status == "candidate"
    assert evidence.effective_payload is None
    assert isinstance(evidence.payload, BusinessReferenceEvidence)
    assert evidence.payload.processes[0].source_refs == ["docx:b1"]
    assert any("invented:p9" in issue for issue in evidence.extraction_issues)


def test_feedback_preserves_machine_payload_and_exposes_confirmed_view(tmp_path):
    path = _word_file(tmp_path / "process.docx")
    source_blocks = extraire_blocs(path)
    candidate = EvidenceDocument.model_validate({
        "source": {
            "source_file_name": path.name,
            "source_path": path.as_posix(),
            "source_sha256": "a" * 64,
            "media_type": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            "blocks": [block.model_dump() for block in source_blocks],
        },
        "role_classification": {
            "role": "business_process_reference",
            "confidence": 0.8,
            "signals": [],
        },
        "payload": {
            "document_role": "business_process_reference",
            "domain": "wrong",
            "processes": [],
            "rules": [],
            "unresolved_items": [],
        },
    })
    corrected = candidate.payload.model_copy(update={"domain": "assurance"})

    confirmed = apply_evidence_feedback(candidate, "confirmed", "Reviewed", corrected)

    assert confirmed.payload.domain == "wrong"
    assert confirmed.effective_payload.domain == "assurance"
    assert confirmed.feedback_note == "Reviewed"


def test_auto_dry_run_writes_no_evidence_file(monkeypatch, tmp_path, capsys):
    source = _word_file(tmp_path / "source.docx")
    evidence_dir = tmp_path / "evidence"
    monkeypatch.setattr(cli, "EVIDENCE_DIR", evidence_dir)
    candidate = EvidenceDocument.model_validate({
        "source": {
            "source_file_name": source.name,
            "source_path": source.as_posix(),
            "source_sha256": "b" * 64,
            "media_type": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            "blocks": [{"block_id": "docx:b1", "kind": "paragraph", "text": "text"}],
        },
        "role_classification": {"role": "unknown", "confidence": 0.5, "signals": []},
        "payload": {"document_role": "unknown", "summary": "text"},
    })
    monkeypatch.setattr(cli, "extract_evidence_document", lambda _path: candidate)
    monkeypatch.setattr(
        "sys.argv",
        ["ai.cli", str(source), "--type", "auto", "--dry-run"],
    )

    cli.main()

    output = json.loads(capsys.readouterr().out)
    assert output[0]["review_status"] == "candidate"
    assert not evidence_dir.exists()


def test_only_confirmed_feedback_enters_retrieval(tmp_path):
    candidate = EvidenceDocument.model_validate({
        "source": {
            "source_file_name": "process.docx",
            "source_path": "data/raw/unknown/process.docx",
            "source_sha256": "c" * 64,
            "media_type": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            "blocks": [{"block_id": "docx:b1", "kind": "paragraph", "text": "Souscription"}],
        },
        "role_classification": {
            "role": "business_process_reference",
            "confidence": 0.9,
            "signals": ["règles de gestion"],
        },
        "payload": {
            "document_role": "business_process_reference",
            "domain": "assurance",
            "processes": [{
                "name": "Souscription",
                "steps": ["Paiement", "Emission du contrat"],
                "source_refs": ["docx:b1"],
            }],
            "rules": [],
            "unresolved_items": [],
        },
    })
    path = tmp_path / "candidate.json"
    path.write_text(candidate.model_dump_json(), encoding="utf-8")
    assert load_confirmed_evidence_documents(tmp_path) == []

    confirmed = apply_evidence_feedback(candidate, "confirmed", "Checked")
    path.write_text(confirmed.model_dump_json(), encoding="utf-8")
    documents = load_confirmed_evidence_documents(tmp_path)

    assert len(documents) == 1
    assert documents[0]["evidence_permissions"] == {
        "can_influence_scope": True,
        "can_influence_decomposition": True,
        "can_influence_effort": False,
        "can_prove_delivery": False,
    }
    assert "Souscription" in documents[0]["contenu"]


def test_profile_and_resource_alias_catalogues_are_controlled():
    profiles = load_profiles()
    aliases = load_resource_aliases()

    assert {profile.code for profile in profiles} >= {"DEV", "DBE", "QA", "ARCH"}
    assert [profile.code for profile in profiles if profile.default_for_commercial] == ["DEV"]
    assert any(alias.resource_code == "PACKAGE_DELIVERY" for alias in aliases)


def test_missing_prestation_total_is_derived_without_inventing_breakdown():
    payload = {
        "lifecycle_events": [],
        "efforts": [
            {
                "effort_type": "technical_planned",
                "jours_homme": 3,
                "source_refs": ["docx:b62"],
            },
            {
                "effort_type": "commercial_proposed",
                "jours_homme": 9,
                "source_refs": ["docx:b63"],
            },
        ],
    }

    issues = _normalize_effort_evidence(payload)

    prestation = next(
        item for item in payload["efforts"] if item["effort_type"] == "prestation"
    )
    assert prestation["jours_homme"] == 6
    assert prestation["breakdown_known"] is False
    assert any("breakdown is unknown" in issue for issue in issues)


def test_explicit_actions_and_nonzero_resource_rows_cannot_be_omitted():
    payload = {
        "document_role": "demande",
        "actions": [],
        "resources": [],
    }
    blocks = [
        SourceBlock(block_id="docx:b1", kind="paragraph", text="Création d'une opération C344"),
        SourceBlock(
            block_id="docx:b2",
            kind="table_row",
            text="Opération\t9\t1,75\t0\t1,75",
        ),
        SourceBlock(
            block_id="docx:b3",
            kind="table_row",
            text="Tables\t0\t0\t0\t0",
        ),
    ]

    _add_deterministic_actions_and_resources(payload, blocks)

    assert payload["actions"][0]["source_refs"] == ["docx:b1"]
    assert payload["resources"] == [{
        "source_refs": ["docx:b2"],
        "confidence": "high",
        "label": "Opération",
        "quantity": 9.0,
        "planned_jh": 1.75,
        "effective_jh": 0.0,
    }]
