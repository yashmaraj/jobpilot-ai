"""Security utilities: PBKDF2 password hashing, RFC 7519 HS256 JWTs, and authenticated encryption."""

import base64
import hashlib
import hmac
import json
import os
from datetime import datetime, timedelta, timezone
from typing import Any

from app.core.config import get_settings

PBKDF2_ITERATIONS = 310_000


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(data: str) -> bytes:
    padding = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode((data + padding).encode("ascii"))


def hash_password(password: str) -> str:
    """Hash a password using PBKDF2-HMAC-SHA256 with a random 16-byte salt."""
    if not password or len(password) < 8:
        raise ValueError("Password must be at least 8 characters long.")
    salt = os.urandom(16)
    derived = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF2_ITERATIONS)
    return (
        f"pbkdf2_sha256${PBKDF2_ITERATIONS}$"
        f"{base64.b64encode(salt).decode('ascii')}$"
        f"{base64.b64encode(derived).decode('ascii')}"
    )


def verify_password(password: str, stored_hash: str) -> bool:
    """Verify a plaintext password against a stored PBKDF2-HMAC-SHA256 hash."""
    try:
        algorithm, iterations_str, salt_b64, hash_b64 = stored_hash.split("$", 3)
        if algorithm != "pbkdf2_sha256":
            return False
        iterations = int(iterations_str)
        salt = base64.b64decode(salt_b64.encode("ascii"))
        expected = base64.b64decode(hash_b64.encode("ascii"))
    except (ValueError, TypeError):
        return False

    candidate = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return hmac.compare_digest(candidate, expected)


def _derive_master_key_bytes() -> bytes:
    """Derive a 32-byte master encryption key from ENCRYPTION_KEY (or SECRET_KEY in dev)."""
    settings = get_settings()
    if settings.encryption_key:
        return hashlib.sha256(settings.encryption_key.encode("utf-8")).digest()
    if settings.app_env == "production":
        raise RuntimeError("ENCRYPTION_KEY must be explicitly configured in production.")
    return hashlib.sha256(settings.secret_key.encode("utf-8")).digest()


def _try_get_fernet() -> Any | None:
    """Attempt to load cryptography.fernet.Fernet; returns None if native DLLs are policy-blocked."""
    try:
        from cryptography.fernet import Fernet

        key_bytes = base64.urlsafe_b64encode(_derive_master_key_bytes())
        return Fernet(key_bytes)
    except Exception:
        return None


def _xor_keystream(enc_key: bytes, nonce: bytes, length: int) -> bytes:
    """Generate a deterministic SHA-256 counter-mode keystream for Encrypt-then-MAC."""
    blocks: list[bytes] = []
    counter = 0
    remaining = length
    while remaining > 0:
        counter_bytes = counter.to_bytes(8, "big")
        block = hashlib.sha256(enc_key + nonce + counter_bytes).digest()
        blocks.append(block[:remaining])
        remaining -= len(block)
        counter += 1
    return b"".join(blocks)


def _etm_encrypt(plaintext: str) -> str:
    """Pure-Python Encrypt-then-MAC (SHA-256 CTR + HMAC-SHA256) fallback when Fernet DLL is blocked."""
    master = _derive_master_key_bytes()
    enc_key = hashlib.sha256(b"enc:" + master).digest()
    mac_key = hashlib.sha256(b"mac:" + master).digest()
    nonce = os.urandom(16)
    raw = plaintext.encode("utf-8")
    stream = _xor_keystream(enc_key, nonce, len(raw))
    ciphertext = bytes(a ^ b for a, b in zip(raw, stream))
    tag = hmac.new(mac_key, b"etm1" + nonce + ciphertext, hashlib.sha256).digest()
    return f"etm1${_b64url_encode(nonce)}${_b64url_encode(ciphertext)}${_b64url_encode(tag)}"


def _etm_decrypt(token: str) -> str:
    """Decrypt and verify an etm1$ Encrypt-then-MAC token."""
    try:
        prefix, nonce_b64, ct_b64, tag_b64 = token.split("$", 3)
        if prefix != "etm1":
            raise ValueError("Unsupported cipher prefix.")
        nonce = _b64url_decode(nonce_b64)
        ciphertext = _b64url_decode(ct_b64)
        tag = _b64url_decode(tag_b64)
    except Exception as exc:
        raise ValueError("Malformed encrypted token.") from exc

    master = _derive_master_key_bytes()
    enc_key = hashlib.sha256(b"enc:" + master).digest()
    mac_key = hashlib.sha256(b"mac:" + master).digest()
    expected_tag = hmac.new(mac_key, b"etm1" + nonce + ciphertext, hashlib.sha256).digest()
    if not hmac.compare_digest(tag, expected_tag):
        raise ValueError("Encrypted value failed integrity verification.")
    stream = _xor_keystream(enc_key, nonce, len(ciphertext))
    plaintext = bytes(a ^ b for a, b in zip(ciphertext, stream))
    return plaintext.decode("utf-8")


def encrypt_sensitive_value(plaintext: str) -> str:
    """Encrypt sensitive candidate answers or portal tokens at rest."""
    fernet = _try_get_fernet()
    if fernet is not None:
        return "fernet1$" + fernet.encrypt(plaintext.encode("utf-8")).decode("utf-8")
    return _etm_encrypt(plaintext)


def decrypt_sensitive_value(ciphertext: str) -> str:
    """Decrypt a stored sensitive value (supports both Fernet and pure-Python EtM)."""
    if ciphertext.startswith("etm1$"):
        return _etm_decrypt(ciphertext)
    if ciphertext.startswith("fernet1$"):
        fernet = _try_get_fernet()
        if fernet is None:
            raise ValueError("Fernet backend unavailable in this environment.")
        token = ciphertext[len("fernet1$") :]
        return fernet.decrypt(token.encode("utf-8")).decode("utf-8")
    raise ValueError("Unsupported encrypted payload format.")


def create_access_token(subject: str, extra_claims: dict[str, Any] | None = None) -> str:
    """Create a signed RFC 7519 HS256 JWT for authenticated sessions."""
    settings = get_settings()
    now = datetime.now(timezone.utc)
    header = {"alg": "HS256", "typ": "JWT"}
    payload: dict[str, Any] = {
        "sub": subject,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=settings.access_token_expire_minutes)).timestamp()),
    }
    if extra_claims:
        payload.update(extra_claims)

    header_seg = _b64url_encode(json.dumps(header, separators=(",", ":")).encode("utf-8"))
    payload_seg = _b64url_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    signing_input = f"{header_seg}.{payload_seg}".encode("ascii")
    sig = hmac.new(settings.secret_key.encode("utf-8"), signing_input, hashlib.sha256).digest()
    return f"{header_seg}.{payload_seg}.{_b64url_encode(sig)}"


def decode_access_token(token: str) -> dict[str, Any]:
    """Verify signature and expiration of an HS256 JWT token and return its claims."""
    settings = get_settings()
    try:
        header_seg, payload_seg, sig_seg = token.split(".", 2)
    except ValueError as exc:
        raise ValueError("Invalid JWT structure.") from exc

    signing_input = f"{header_seg}.{payload_seg}".encode("ascii")
    expected_sig = hmac.new(
        settings.secret_key.encode("utf-8"), signing_input, hashlib.sha256
    ).digest()
    actual_sig = _b64url_decode(sig_seg)
    if not hmac.compare_digest(actual_sig, expected_sig):
        raise ValueError("Invalid JWT signature.")

    payload = json.loads(_b64url_decode(payload_seg).decode("utf-8"))
    exp = payload.get("exp")
    if not isinstance(exp, (int, float)) or datetime.now(timezone.utc).timestamp() >= exp:
        raise ValueError("JWT token has expired.")
    return payload
