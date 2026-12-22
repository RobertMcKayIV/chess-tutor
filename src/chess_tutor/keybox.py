"""Encrypts coaches' own API keys at rest."""
from __future__ import annotations

import os
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

from .config import Settings


class KeyBox:
    def __init__(self, key: bytes | str):
        self._f = Fernet(key)

    @classmethod
    def load(cls, settings: Settings) -> "KeyBox":
        """Use CHESS_TUTOR_SECRET_KEY if set, otherwise create and keep a key file in the data folder."""
        if settings.secret_key:
            return cls(settings.secret_key)
        path = Path(settings.data_dir) / "secret.key"
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "wb") as fh:
                fh.write(Fernet.generate_key())
        return cls(path.read_bytes().strip())

    def encrypt(self, plain: str) -> str:
        return self._f.encrypt(plain.encode()).decode()

    def decrypt(self, token: str) -> str | None:
        try:
            return self._f.decrypt(token.encode()).decode()
        except InvalidToken:
            return None
