"""Encrypts stored Google credentials (refresh tokens and service account keys) at rest."""
import base64
import hashlib
import json

from cryptography.fernet import Fernet, InvalidToken

from .config import settings

_fernet: Fernet | None = None


def _key() -> bytes:
    if settings.secret_key:
        # Any passphrase works: it is stretched into a Fernet key.
        return base64.urlsafe_b64encode(hashlib.sha256(settings.secret_key.encode()).digest())
    path = settings.data_dir / "secret.key"
    if not path.exists():
        path.write_bytes(Fernet.generate_key())
    return path.read_bytes().strip()


def _box() -> Fernet:
    global _fernet
    if _fernet is None:
        _fernet = Fernet(_key())
    return _fernet


def encrypt(data: dict) -> str:
    return _box().encrypt(json.dumps(data).encode()).decode()


def decrypt(token: str) -> dict:
    try:
        return json.loads(_box().decrypt(token.encode()))
    except InvalidToken as exc:
        raise ValueError(
            "The saved Google credentials can't be decrypted. APP_SECRET_KEY (or data/secret.key) "
            "has changed since they were saved; reconnect the account."
        ) from exc
