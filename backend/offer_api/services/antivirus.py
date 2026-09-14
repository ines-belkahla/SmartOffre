from __future__ import annotations

from pathlib import Path
import subprocess


class AntivirusUnavailableError(RuntimeError):
    pass


class InfectedDocumentError(RuntimeError):
    pass


def scan_document(
    path: Path,
    command: str,
    timeout_seconds: int,
    database_directory: Path | None = None,
) -> None:
    arguments = [command, "--no-summary"]
    if database_directory is not None:
        arguments.append(f"--database={database_directory}")
    arguments.append(str(path))
    try:
        result = subprocess.run(
            arguments,
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
            check=False,
            shell=False,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise AntivirusUnavailableError("Le service antivirus est indisponible") from error
    if result.returncode == 1:
        raise InfectedDocumentError("Le document a été rejeté par l'antivirus")
    if result.returncode != 0:
        raise AntivirusUnavailableError("L'analyse antivirus n'a pas pu être terminée")
