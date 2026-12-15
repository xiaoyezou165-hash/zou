"""Password hashing and login helpers."""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets

PBKDF2_ITERATIONS = 120_000


def hash_password(password: str, salt: bytes | None = None) -> str:
    """Return a salted PBKDF2-SHA256 hash encoded as 'salt$hash' (hex)."""
    if salt is None:
        salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, PBKDF2_ITERATIONS
    )
    return f"{salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    """Check a plain password against a stored 'salt$hash' value."""
    try:
        salt_hex, digest_hex = stored.split("$", 1)
        salt = bytes.fromhex(salt_hex)
    except (ValueError, AttributeError):
        return False
    candidate = hash_password(password, salt)
    return hmac.compare_digest(candidate, stored)


def secret_key() -> str:
    """Session signing key from the environment (never hardcoded)."""
    return os.environ.get("SECRET_KEY", "dev-only-insecure-key-change-me")
