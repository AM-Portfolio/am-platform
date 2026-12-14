from __future__ import annotations

import json
from typing import Any

from cryptography.fernet import Fernet


class SecretBox:
    """Encrypts what must be stored but never read from the database in clear."""

    def __init__(self, key: str) -> None:
        self._fernet = Fernet(key.encode())

    def seal(self, data: dict[str, Any]) -> str:
        return self._fernet.encrypt(json.dumps(data).encode()).decode()

    def open(self, blob: str) -> dict[str, Any]:
        return json.loads(self._fernet.decrypt(blob.encode()))
