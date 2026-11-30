"""Content storage for file versions. Keys are opaque, server-generated identifiers."""

import re
import uuid
from typing import Protocol

from sqlalchemy import Engine, delete, insert, select

from doc_agent.errors import NotFoundError
from doc_agent.storage.models import file_blobs

_KEY_PATTERN = re.compile(r"^[0-9a-f]{32}$")
_BLOB = file_blobs.c


class BlobStore(Protocol):
    """Stores immutable byte blobs."""

    def put(self, data: bytes) -> str:
        """Store ``data`` and return its new key."""
        ...

    def get(self, key: str) -> bytes:
        """Return the bytes for ``key``. Raises :class:`NotFoundError` if absent."""
        ...

    def delete(self, key: str) -> None:
        """Remove ``key``. Missing keys are ignored."""
        ...


class SqlBlobStore:
    """Blob store in the agent's database (``file_blobs``), so a pod keeps nothing on disk."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def put(self, data: bytes) -> str:
        key = uuid.uuid4().hex
        with self._engine.begin() as conn:
            conn.execute(insert(file_blobs).values(blob_key=key, data=data))
        return key

    def get(self, key: str) -> bytes:
        with self._engine.connect() as conn:
            data = conn.scalar(select(_BLOB.data).where(_BLOB.blob_key == _checked(key)))
        if data is None:
            raise NotFoundError(f"blob {key} not found")
        return bytes(data)

    def delete(self, key: str) -> None:
        with self._engine.begin() as conn:
            conn.execute(delete(file_blobs).where(_BLOB.blob_key == _checked(key)))


def _checked(key: str) -> str:
    # Keys come from put(); anything else is a programming error, not a missing blob.
    if not _KEY_PATTERN.fullmatch(key):
        raise ValueError("invalid blob key")
    return key
