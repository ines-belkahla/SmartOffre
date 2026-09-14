import json
from pathlib import Path

from ai import cli, linking
from ai.uploads import temporary_uploaded_pdf


def _configure_document_storage(monkeypatch, directory: Path) -> None:
    monkeypatch.setattr(cli, "OUTPUT_DIR", directory)
    monkeypatch.setattr(cli, "ID_ALLOCATION_LOCK", directory / ".id-allocation.lock")


def test_unsaved_demandes_do_not_share_cached_embedding(monkeypatch):
    calls = []

    def fake_embed(text):
        calls.append(text)
        return [float(len(calls))]

    linking._EMBEDDING_CACHE.clear()
    monkeypatch.setattr(linking, "embed_text", fake_embed)

    first = linking._get_embedding({"objet": "Gateway API"})
    second = linking._get_embedding({"objet": "Migration Oracle"})

    assert first == [1.0]
    assert second == [2.0]
    assert calls == ["Gateway API", "Migration Oracle"]
    assert None not in linking._EMBEDDING_CACHE


def test_persisted_document_embedding_is_cached(monkeypatch):
    calls = []

    def fake_embed(text):
        calls.append(text)
        return [1.0]

    linking._EMBEDDING_CACHE.clear()
    monkeypatch.setattr(linking, "embed_text", fake_embed)
    document = {"document_id": "10", "objet": "Gateway API"}

    assert linking._get_embedding(document) == [1.0]
    assert linking._get_embedding(document) == [1.0]
    assert calls == ["Gateway API"]


def test_id_reservations_do_not_collide(monkeypatch, tmp_path):
    _configure_document_storage(monkeypatch, tmp_path)

    with cli.reserver_ids(1) as first:
        with cli.reserver_ids(1) as second:
            assert first == ["1"]
            assert second == ["2"]

    assert not list(tmp_path.glob(".id-*.reserved"))


def test_atomic_json_write_replaces_complete_document(tmp_path):
    destination = tmp_path / "1.json"
    destination.write_text('{"old": true}', encoding="utf-8")

    cli.ecrire_json_atomique(destination, {"document_id": "1", "client": "BTS"})

    assert json.loads(destination.read_text(encoding="utf-8")) == {
        "document_id": "1",
        "client": "BTS",
    }
    assert not list(tmp_path.glob("*.tmp"))


def test_uploaded_pdf_uses_unique_sanitized_temporary_path(tmp_path):
    with temporary_uploaded_pdf(b"pdf", "../client request.pdf", tmp_path) as first:
        with temporary_uploaded_pdf(b"pdf", "../client request.pdf", tmp_path) as second:
            assert first != second
            assert first.parent == tmp_path
            assert first.name.endswith("_client_request.pdf")
            assert first.read_bytes() == b"pdf"
            assert second.exists()
        assert not second.exists()
    assert not first.exists()
