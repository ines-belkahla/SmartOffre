from __future__ import annotations

from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import uuid4


class ArtifactStorage:
    def __init__(self, root: Path) -> None:
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def write(self, offer_id: int, version_number: int, filename: str, content: bytes) -> tuple[str, str, int]:
        safe_name = Path(filename).name
        relative = Path("offers") / str(offer_id) / f"v{version_number}-{uuid4().hex}" / safe_name
        destination = self._resolve(relative.as_posix())
        destination.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=destination.parent, delete=False) as temporary:
            temporary.write(content)
            temporary.flush()
            temporary_path = Path(temporary.name)
        temporary_path.replace(destination)
        return relative.as_posix(), sha256(content).hexdigest(), len(content)

    def read(self, storage_key: str) -> bytes:
        return self._resolve(storage_key).read_bytes()

    def read_verified(self, storage_key: str, expected_sha256: str) -> bytes:
        content = self.read(storage_key)
        if sha256(content).hexdigest() != expected_sha256:
            raise ValueError("Stored artifact digest does not match its database record")
        return content

    def path(self, storage_key: str) -> Path:
        path = self._resolve(storage_key)
        if not path.is_file():
            raise FileNotFoundError(storage_key)
        return path

    def delete(self, storage_key: str) -> None:
        path = self._resolve(storage_key)
        path.unlink(missing_ok=True)

    def _resolve(self, storage_key: str) -> Path:
        candidate = (self.root / storage_key).resolve()
        if candidate != self.root and self.root not in candidate.parents:
            raise ValueError("Artifact path escapes the configured storage root")
        return candidate
