"""Deterministic, auditable assignment of a tester to control or test."""

from __future__ import annotations

import hashlib


def _digest(anonymous_id: str, experiment_id: str) -> bytes:
    if not anonymous_id or not experiment_id:
        raise ValueError("anonymous_id and experiment_id must be non-empty")
    return hashlib.sha256(
        f"{anonymous_id}:{experiment_id}".encode()
    ).digest()


def assignment_for(anonymous_id: str, experiment_id: str) -> str:
    """Return ``control`` or ``test``.

    The first 8 bytes of SHA-256 are used, so the assignment is stable across
    runs and platforms.  Testers should not choose their assignment manually;
    the CLI records a manual override separately.
    """
    value = int.from_bytes(_digest(anonymous_id, experiment_id)[:8], "big")
    return "test" if value % 2 else "control"


def anonymous_hash(anonymous_id: str) -> str:
    """A short, non-reversible tester id for reports."""
    if not anonymous_id:
        raise ValueError("anonymous_id must be non-empty")
    digest = hashlib.sha256(anonymous_id.encode("utf-8")).hexdigest()
    return f"sha256:{digest[:16]}"
