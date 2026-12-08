"""Persistent local tester identity and salted hashing.

The identity file holds a random tester id and a per-install salt.  It is
created on first use, reused for every experiment, and never leaves the
machine.  Plans and reports only contain the salted hash.  On POSIX the file
is created with mode 0600; on Windows it inherits the user profile ACLs.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from .redact import EMAIL_RE, PHONE_RE

IDENTITY_SCHEMA = "jhp.testkit.identity/1"
ANONYMOUS_ID_RE = re.compile(r"^anon-[0-9a-f]{32}$")
SALT_RE = re.compile(r"^[0-9a-f]{64}$")


class IdentityError(RuntimeError):
    """Raised when the local identity file is missing or invalid."""


def identity_path(value: str | Path | None = None) -> Path:
    """Return the identity file path, honoring ``JHP_TESTKIT_HOME``."""
    if value is not None:
        return Path(value).expanduser()
    override = os.environ.get("JHP_TESTKIT_HOME")
    base = (
        Path(override).expanduser().resolve()
        if override
        else Path.home() / ".jhp-testkit"
    )
    return base / "identity.json"


def validate_anonymous_id(value: str) -> None:
    """Reject ids that look like phone numbers, emails, or all digits."""
    if not value or len(value) < 4:
        raise ValueError("anonymous id must be at least 4 characters")
    normalized = re.sub(r"[\s\-()+.]", "", value)
    if normalized.startswith("86") and len(normalized) == 13:
        normalized = normalized[2:]
    if (
        PHONE_RE.search(normalized)
        or normalized.isdigit()
        or EMAIL_RE.search(value)
    ):
        raise ValueError(
            "anonymous id must be a random tester id, not a phone/email/all-digit id"
        )


@dataclass(frozen=True)
class Identity:
    path: Path
    anonymous_id: str = field(repr=False)
    salt: str = field(repr=False)
    created_at: str

    @classmethod
    def load(cls, path: str | Path | None = None) -> Identity:
        identity_file = identity_path(path).resolve()
        try:
            text = identity_file.read_text(encoding="utf-8")
        except FileNotFoundError as exc:
            raise IdentityError(
                f"identity file not found: {identity_file}; run plan to create it, "
                "or pass the --anonymous-id you used"
            ) from exc
        except OSError as exc:
            raise IdentityError(f"cannot read identity {identity_file}: {exc}") from exc
        if not text.strip():
            raise IdentityError(
                f"identity file is empty: {identity_file}; delete it to regenerate"
            )
        try:
            raw = json.loads(text)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise IdentityError(
                f"cannot parse identity {identity_file}: {exc}; "
                "delete the file to regenerate"
            ) from exc
        if not isinstance(raw, dict) or raw.get("schema") != IDENTITY_SCHEMA:
            raise IdentityError(f"identity schema must be {IDENTITY_SCHEMA!r}")
        anonymous_id = raw.get("anonymous_id")
        salt = raw.get("salt")
        created_at = raw.get("created_at")
        if not isinstance(anonymous_id, str):
            raise IdentityError("identity anonymous_id must be a string")
        try:
            validate_anonymous_id(anonymous_id)
        except ValueError as exc:
            raise IdentityError(str(exc)) from exc
        if not isinstance(salt, str) or not SALT_RE.fullmatch(salt):
            raise IdentityError("identity salt must be 64 lowercase hex characters")
        if not isinstance(created_at, str) or not created_at:
            raise IdentityError("identity created_at is missing")
        try:
            parsed = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
        except ValueError as exc:
            raise IdentityError("identity created_at must be ISO-8601") from exc
        if parsed.tzinfo is None:
            raise IdentityError("identity created_at must include a timezone")
        return cls(identity_file, anonymous_id, salt, created_at)

    @classmethod
    def _check_requested_id(
        cls, identity: Identity, anonymous_id: str | None
    ) -> Identity:
        if anonymous_id is not None and identity.anonymous_id != anonymous_id:
            raise IdentityError(
                f"identity {identity.path} belongs to a different tester id; "
                "use the stored id or choose another --identity file"
            )
        return identity

    @classmethod
    def load_or_create(
        cls,
        path: str | Path | None = None,
        *,
        anonymous_id: str | None = None,
    ) -> Identity:
        identity_file = identity_path(path)
        if identity_file.exists():
            return cls._check_requested_id(cls.load(identity_file), anonymous_id)
        return cls._create(identity_file, anonymous_id=anonymous_id)

    @classmethod
    def resolve(
        cls,
        path: str | Path | None = None,
        *,
        anonymous_id: str | None = None,
        create: bool = False,
    ) -> Identity:
        """Load an identity, optionally creating it, and check the requested id."""
        if create:
            return cls.load_or_create(path, anonymous_id=anonymous_id)
        return cls._check_requested_id(cls.load(path), anonymous_id)

    @classmethod
    def _create(cls, path: Path, *, anonymous_id: str | None = None) -> Identity:
        requested_id = anonymous_id
        if anonymous_id is None:
            anonymous_id = "anon-" + secrets.token_hex(16)
        else:
            validate_anonymous_id(anonymous_id)
        parent = path.parent
        existed = parent.exists()
        try:
            parent.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise IdentityError(
                f"cannot create identity directory {parent}: {exc}"
            ) from exc
        if not existed:
            try:
                os.chmod(parent, 0o700)
            except OSError:
                pass
        identity = cls(
            path.resolve(),
            anonymous_id,
            secrets.token_hex(32),
            datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        )
        payload = json.dumps(
            {
                "schema": IDENTITY_SCHEMA,
                "anonymous_id": identity.anonymous_id,
                "salt": identity.salt,
                "created_at": identity.created_at,
            },
            ensure_ascii=False,
            indent=2,
        ) + "\n"
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            # Another process may be writing the file right now; retry briefly.
            for _ in range(20):
                try:
                    existing = cls.load(path)
                except IdentityError:
                    time.sleep(0.05)
                    continue
                return cls._check_requested_id(existing, requested_id)
            return cls._check_requested_id(cls.load(path), requested_id)
        except OSError as exc:
            raise IdentityError(f"cannot create identity {path}: {exc}") from exc
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            try:
                os.chmod(path, 0o600)
            except OSError:
                pass
        except OSError as exc:
            path.unlink(missing_ok=True)
            raise IdentityError(f"cannot write identity {path}: {exc}") from exc
        return identity
