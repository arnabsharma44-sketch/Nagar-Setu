"""Server-side authenticated encryption for camera stream credentials.

Credentials are encrypted with AES-256-GCM using a key derived via HKDF-SHA256
from ``settings.secret_key`` (never persisted in plaintext and never returned in
API responses).
"""

from __future__ import annotations

import base64
import json
import os
from typing import Any

from app.core.config import settings
from app.core.errors import ValidationError
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

_AAD = b"roadguard-camera-stream-credentials-v1"
_VERSION_PREFIX = "v1:"


def _derive_key() -> bytes:
    secret = (settings.secret_key or "roadguard-dev-ephemeral-secret").encode("utf-8")
    hkdf = HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=b"roadguard-stream-creds-salt",
        info=_AAD,
    )
    return hkdf.derive(secret)


def encrypt_stream_credentials(payload: dict[str, Any]) -> str:
    """Encrypt stream configuration dictionary into an opaque token."""
    raw = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    nonce = os.urandom(12)
    aes = AESGCM(_derive_key())
    ct = aes.encrypt(nonce, raw, _AAD)
    encoded = base64.urlsafe_b64encode(nonce + ct).decode("ascii")
    return f"{_VERSION_PREFIX}{encoded}"


def decrypt_stream_credentials(token: str) -> dict[str, Any]:
    """Decrypt stream credentials strictly inside authorized backend routines."""
    if not token or not token.startswith(_VERSION_PREFIX):
        raise ValidationError("Invalid encrypted stream configuration.", code="INVALID_SECRET_FORMAT")
    blob = base64.urlsafe_b64decode(token[len(_VERSION_PREFIX) :].encode("ascii"))
    nonce, ct = blob[:12], blob[12:]
    aes = AESGCM(_derive_key())
    raw = aes.decrypt(nonce, ct, _AAD)
    data = json.loads(raw.decode("utf-8"))
    if not isinstance(data, dict):
        raise ValidationError("Corrupt stream configuration payload.", code="INVALID_SECRET_FORMAT")
    return data


def mask_stream_hint(credentials: dict[str, Any] | None) -> str | None:
    """Return a non-secret summary hint safe for API responses (no user/pass/URL)."""
    if not credentials:
        return None
    protocol = str(credentials.get("protocol") or "rtsp").upper()
    host = str(credentials.get("host") or "")
    port = credentials.get("port") or 554
    if not host:
        return protocol
    masked_host = host if len(host) <= 6 else f"{host[:3]}***{host[-3:]}"
    return f"{protocol}://{masked_host}:{port}"
