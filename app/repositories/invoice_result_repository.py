"""Persistence for extraction results.

Phase 3 uses a JSON-file repository (no database is required yet). The
``InvoiceResultRepository`` protocol is the seam for a PostgreSQL implementation
in the production-platform phase.
"""
import os
import re
import tempfile
from pathlib import Path
from typing import Protocol

from app.schemas.invoice import InvoiceExtractionResult

DOCUMENT_ID_RE = re.compile(r"^doc_[0-9a-f]{32}$")


class InvalidDocumentId(ValueError):
    pass


def validate_document_id(document_id: str) -> str:
    if not DOCUMENT_ID_RE.fullmatch(document_id or ""):
        raise InvalidDocumentId("Invalid document id.")
    return document_id


class InvoiceResultRepository(Protocol):
    def save(self, result: InvoiceExtractionResult) -> None: ...

    def get(self, document_id: str) -> InvoiceExtractionResult | None: ...


class FileSystemInvoiceResultRepository:
    def __init__(self, directory: Path):
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)

    def _path(self, document_id: str) -> Path:
        return self.directory / f"{validate_document_id(document_id)}.json"

    def save(self, result: InvoiceExtractionResult) -> None:
        target = self._path(result.document_id)
        payload = result.model_dump_json(indent=2, exclude={"document"})
        fd, tmp = tempfile.mkstemp(dir=self.directory, prefix=".tmp_", suffix=".json")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(payload)
            os.replace(tmp, target)  # atomic on the same volume
        except Exception:
            Path(tmp).unlink(missing_ok=True)
            raise

    def get(self, document_id: str) -> InvoiceExtractionResult | None:
        path = self._path(document_id)
        if not path.is_file():
            return None
        return InvoiceExtractionResult.model_validate_json(path.read_text(encoding="utf-8"))


class InMemoryInvoiceResultRepository:
    def __init__(self):
        self._items: dict[str, InvoiceExtractionResult] = {}

    def save(self, result: InvoiceExtractionResult) -> None:
        self._items[validate_document_id(result.document_id)] = result.model_copy(
            update={"document": None})

    def get(self, document_id: str) -> InvoiceExtractionResult | None:
        return self._items.get(validate_document_id(document_id))
