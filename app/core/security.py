"""The application secret, encryption of stored keys and password hashing."""

import base64
import hashlib
import hmac
import os
import secrets

from cryptography.fernet import Fernet, InvalidToken

from app.core.config import Config

SCRYPT_N, SCRYPT_R, SCRYPT_P = 2**15, 8, 3


def load_secret(config: Config) -> bytes:
    """Return the configured secret, or the generated one from the data directory."""
    if config.secret_key:
        return config.secret_key.encode()
    path = config.secret_file
    if path.exists() and (saved := path.read_bytes().strip()):
        return saved
    path.parent.mkdir(parents=True, exist_ok=True)
    secret = secrets.token_urlsafe(32).encode()
    # Written aside and renamed, so a crash cannot leave half a key.
    draft = path.with_suffix(".tmp")
    draft.unlink(missing_ok=True)
    with os.fdopen(os.open(draft, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as file:
        file.write(secret)
    draft.replace(path)
    return secret


def derive_key(secret: bytes, purpose: str) -> bytes:
    """Derive an independent 32-byte key for one purpose."""
    return hmac.digest(secret, purpose.encode(), "sha256")


def _fernet(secret: bytes) -> Fernet:
    return Fernet(base64.urlsafe_b64encode(derive_key(secret, "encryption")))


def encrypt(secret: bytes, text: str) -> str:
    """Encrypt text for storage."""
    return _fernet(secret).encrypt(text.encode()).decode()


def decrypt(secret: bytes, token: str) -> str | None:
    """Decrypt stored text; None when it was written with another secret or is damaged."""
    try:
        return _fernet(secret).decrypt(token).decode()
    except InvalidToken:
        return None


def hash_password(password: str) -> str:
    """Hash a password with a random salt; the parameters are kept in the result."""
    salt = secrets.token_bytes(16)
    digest = _scrypt(password, salt, SCRYPT_N, SCRYPT_R, SCRYPT_P)
    return f"{SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    """Check a password against a stored hash."""
    n, r, p, salt, digest = stored.split("$")
    actual = _scrypt(password, bytes.fromhex(salt), int(n), int(r), int(p))
    return hmac.compare_digest(actual, bytes.fromhex(digest))


def _scrypt(password: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    # OpenSSL refuses to use more than 32 MB unless told otherwise.
    return hashlib.scrypt(password.encode(), salt=salt, n=n, r=r, p=p, maxmem=256 * n * r)
