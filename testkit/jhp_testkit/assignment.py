"""Deterministic, auditable assignment of a tester to control or test."""

from __future__ import annotations

import hashlib
import hmac


def _salt_key(salt: str | None) -> bytes | None:
    if salt is None:
        return None
    try:
        key = bytes.fromhex(salt)
    except ValueError as exc:
        raise ValueError("salt must be a hex string") from exc
    if not key:
        raise ValueError("salt must be non-empty")
    return key


def _digest(anonymous_id: str, experiment_id: str, salt: str | None = None) -> bytes:
    if not anonymous_id or not experiment_id:
        raise ValueError("anonymous_id and experiment_id must be non-empty")
    message = f"{anonymous_id}:{experiment_id}".encode()
    key = _salt_key(salt)
    if key is None:
        return hashlib.sha256(message).digest()
    return hmac.new(key, message, hashlib.sha256).digest()


def assignment_for(
    anonymous_id: str,
    experiment_id: str,
    *,
    salt: str | None = None,
) -> str:
    """Return ``control`` or ``test``.

    The first 8 bytes of SHA-256 (or HMAC-SHA256 when a salt is given) are
    used, so the assignment is stable across runs and platforms.  Testers
    should not choose their assignment manually; the CLI records a manual
    override separately.
    """
    value = int.from_bytes(_digest(anonymous_id, experiment_id, salt)[:8], "big")
    return "test" if value % 2 else "control"


def anonymous_hash(anonymous_id: str, *, salt: str | None = None) -> str:
    """A short, non-reversible tester id for reports.

    With a salt, this is HMAC-SHA256 keyed by the local identity salt, so the
    same tester id produces different hashes on different installs and cannot
    be matched against a precomputed table.
    """
    if not anonymous_id:
        raise ValueError("anonymous_id must be non-empty")
    key = _salt_key(salt)
    if key is None:
        digest = hashlib.sha256(anonymous_id.encode("utf-8")).hexdigest()
    else:
        digest = hmac.new(key, anonymous_id.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"sha256:{digest[:16]}"
