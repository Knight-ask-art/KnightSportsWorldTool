"""Local submission ledger for max/cooldown/daily limits.

The ledger is local-only, keyed by experiment + tester hash.  It is not a
security boundary against a determined user, but it prevents accidental repeat
submissions and makes the catalog limits real for the normal CLI path.
"""

from __future__ import annotations

import errno
import json
import math
import os
import tempfile
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .experiment import Experiment

LEDGER_SCHEMA = "jhp.testkit.ledger/1"
DEFAULT_LEDGER = (Path.home() / ".jhp-testkit" / "ledger.json").resolve()


def _lock_timeout() -> float:
    try:
        value = float(os.environ.get("JHP_LEDGER_LOCK_TIMEOUT", "120"))
    except ValueError:
        return 120.0
    if not math.isfinite(value) or value < 0:
        return 120.0
    return value


LOCK_TIMEOUT_S = _lock_timeout()


class LedgerError(RuntimeError):
    """Raised when the ledger is corrupt or a limit is exceeded."""


def _prepare_parent_path(path: Path) -> None:
    parent = path.parent
    existed = parent.exists()
    parent.mkdir(parents=True, exist_ok=True)
    if not existed or parent == DEFAULT_LEDGER.parent:
        try:
            os.chmod(parent, 0o700)
        except OSError:
            pass


def _is_contention(exc: OSError) -> bool:
    if exc.errno in {errno.EACCES, errno.EAGAIN, errno.EWOULDBLOCK, errno.EINTR}:
        return True
    return getattr(exc, "winerror", None) in {33, 36, 167}


def _handle_lock_error(exc: OSError, deadline: float) -> None:
    if not _is_contention(exc):
        raise LedgerError(f"cannot lock the ledger: {exc}") from exc
    if time.monotonic() >= deadline:
        raise LedgerError(
            f"another submit is holding the ledger lock; try again later ({exc})"
        ) from exc
    time.sleep(0.1)


def _lock_posix(handle: Any) -> None:
    import fcntl

    deadline = time.monotonic() + LOCK_TIMEOUT_S
    while True:
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            return
        except OSError as exc:
            _handle_lock_error(exc, deadline)


def _lock_windows(handle: Any) -> None:
    import msvcrt

    deadline = time.monotonic() + LOCK_TIMEOUT_S
    while True:
        try:
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            return
        except OSError as exc:
            _handle_lock_error(exc, deadline)


def _lock_handle(handle: Any) -> None:
    if os.name == "nt":
        _lock_windows(handle)
    else:
        _lock_posix(handle)


def _unlock_handle(handle: Any) -> None:
    if os.name == "nt":
        import msvcrt

        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
    else:
        import fcntl

        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def _parse_time(value: Any) -> datetime:
    if not isinstance(value, str):
        raise LedgerError("ledger entry has no timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise LedgerError(f"ledger entry has an invalid timestamp: {value!r}") from exc
    if parsed.tzinfo is None:
        raise LedgerError("ledger timestamp must include a timezone")
    return parsed.astimezone(UTC)


@dataclass
class Ledger:
    path: Path
    entries: list[dict[str, Any]]

    @classmethod
    def load(cls, path: str | Path | None = None) -> Ledger:
        ledger_path = (Path(path).expanduser() if path else DEFAULT_LEDGER).resolve()
        if not ledger_path.exists():
            return cls(ledger_path, [])
        try:
            raw = json.loads(ledger_path.read_text(encoding="utf-8"))
        except OSError as exc:
            raise LedgerError(f"cannot read ledger {ledger_path}: {exc}") from exc
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise LedgerError(f"cannot parse ledger {ledger_path}: {exc}") from exc
        if not isinstance(raw, dict) or raw.get("schema") != LEDGER_SCHEMA:
            raise LedgerError(f"ledger schema must be {LEDGER_SCHEMA!r}")
        entries = raw.get("entries")
        if not isinstance(entries, list):
            raise LedgerError("ledger entries must be a list")
        for entry in entries:
            if not isinstance(entry, dict):
                raise LedgerError("ledger entry must be an object")
            for key in ("experiment_id", "tester_hash", "arm", "at"):
                if not isinstance(entry.get(key), str) or not entry[key]:
                    raise LedgerError(f"ledger entry missing {key}")
            _parse_time(entry["at"])
        return cls(ledger_path, entries)

    @classmethod
    @contextmanager
    def locked(cls, path: str | Path | None = None) -> Iterator[Ledger]:
        # Canonicalize so symlinked spellings share one lock file.
        ledger_path = (Path(path).expanduser() if path else DEFAULT_LEDGER).resolve()
        _prepare_parent_path(ledger_path)
        lock_path = ledger_path.with_name(ledger_path.name + ".lock")
        try:
            fd = os.open(lock_path, os.O_RDWR | os.O_CREAT, 0o600)
            handle = os.fdopen(fd, "r+b")
        except OSError as exc:
            raise LedgerError(f"cannot open ledger lock {lock_path}: {exc}") from exc
        try:
            _lock_handle(handle)
        except BaseException:
            handle.close()
            raise
        try:
            yield cls.load(ledger_path)
        finally:
            try:
                _unlock_handle(handle)
            finally:
                handle.close()

    def _relevant(self, experiment: Experiment, tester_hash: str) -> list[dict[str, Any]]:
        return [
            entry
            for entry in self.entries
            if entry.get("experiment_id") == experiment.id
            and entry.get("tester_hash") == tester_hash
        ]

    def check(
        self,
        experiment: Experiment,
        tester_hash: str,
        *,
        now: datetime | None = None,
    ) -> None:
        now = now or datetime.now(UTC)
        if now.tzinfo is None:
            now = now.replace(tzinfo=UTC)
        else:
            now = now.astimezone(UTC)
        relevant = self._relevant(experiment, tester_hash)

        if len(relevant) >= experiment.max_submits:
            raise LedgerError(
                f"max_submits reached for {experiment.id} ({experiment.max_submits})"
            )

        if relevant:
            last = max(_parse_time(entry["at"]) for entry in relevant)
            elapsed = (now - last).total_seconds()
            if elapsed < experiment.cooldown_s:
                raise LedgerError(
                    f"cooldown active for {experiment.id}: "
                    f"{int(experiment.cooldown_s - elapsed)}s remaining"
                )

        today = now.date()
        day_count = sum(
            1 for entry in relevant if _parse_time(entry["at"]).date() == today
        )
        if day_count >= experiment.daily_cap:
            raise LedgerError(
                f"daily_cap reached for {experiment.id} ({experiment.daily_cap})"
            )

    def ensure_writable(self) -> None:
        _prepare_parent_path(self.path)
        try:
            if self.path.exists():
                self._save()
                return
            fd, temp_name = tempfile.mkstemp(
                dir=self.path.parent,
                prefix=self.path.name,
                suffix=".tmp",
            )
            os.close(fd)
            Path(temp_name).unlink(missing_ok=True)
        except OSError as exc:
            raise LedgerError(f"ledger is not writable: {exc}") from exc

    def record(
        self,
        experiment: Experiment,
        tester_hash: str,
        arm: str,
        *,
        outcome: str = "submitted",
        now: datetime | None = None,
    ) -> None:
        now = now or datetime.now(UTC)
        if now.tzinfo is None:
            now = now.replace(tzinfo=UTC)
        else:
            now = now.astimezone(UTC)
        allowed_outcomes = {"success", "error", "unknown", "submitted"}
        safe_outcome = str(outcome or "unknown").lower()
        if safe_outcome not in allowed_outcomes:
            safe_outcome = "unknown"
        self.entries.append({
            "experiment_id": experiment.id,
            "tester_hash": tester_hash,
            "arm": arm,
            "at": now.isoformat().replace("+00:00", "Z"),
            "outcome": safe_outcome,
        })
        self._save()

    def _save(self) -> None:
        _prepare_parent_path(self.path)
        payload = json.dumps(
            {"schema": LEDGER_SCHEMA, "entries": self.entries},
            ensure_ascii=False,
            indent=2,
        ) + "\n"
        fd, temp_name = tempfile.mkstemp(
            dir=self.path.parent,
            prefix=self.path.name,
            suffix=".tmp",
        )
        os.close(fd)
        temp_path = Path(temp_name)
        try:
            temp_path.write_text(payload, encoding="utf-8")
            try:
                os.chmod(temp_path, 0o600)
            except OSError:
                pass
            os.replace(temp_path, self.path)
        except OSError:
            temp_path.unlink(missing_ok=True)
            raise
