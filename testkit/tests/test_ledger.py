import errno
import os
import subprocess
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from jhp_testkit.experiment import Experiment
from jhp_testkit.ledger import (
    Ledger,
    LedgerError,
    _handle_lock_error,
    _is_contention,
    _lock_timeout,
)

NOW = datetime(2026, 12, 7, 12, 0, tzinfo=UTC)


def experiment(**overrides):
    values = {
        "id": "exp-test",
        "title": "test",
        "status": "active",
        "risk": "low",
        "control": {},
        "test": {"body.x": 1},
        "max_submits": 2,
        "cooldown_s": 600,
        "daily_cap": 3,
    }
    values.update(overrides)
    return Experiment(**values)


def test_cooldown_and_max_submits(tmp_path):
    ledger = Ledger.load(tmp_path / "ledger.json")
    exp = experiment()
    ledger.check(exp, "sha256:tester", now=NOW)
    ledger.record(exp, "sha256:tester", "control", now=NOW)

    with pytest.raises(LedgerError, match="cooldown"):
        ledger.check(exp, "sha256:tester", now=NOW + timedelta(seconds=10))

    later = NOW + timedelta(seconds=700)
    ledger.check(exp, "sha256:tester", now=later)
    ledger.record(exp, "sha256:tester", "test", now=later)

    with pytest.raises(LedgerError, match="max_submits"):
        ledger.check(exp, "sha256:tester", now=later + timedelta(seconds=700))


def test_daily_cap_is_per_utc_day(tmp_path):
    ledger = Ledger.load(tmp_path / "ledger.json")
    exp = experiment(max_submits=10, daily_cap=1, cooldown_s=0)
    ledger.record(exp, "sha256:tester", "control", now=NOW)

    with pytest.raises(LedgerError, match="daily_cap"):
        ledger.check(exp, "sha256:tester", now=NOW + timedelta(hours=1))

    ledger.check(exp, "sha256:tester", now=NOW + timedelta(days=1))


def test_corrupt_ledger_fails_closed(tmp_path):
    path = tmp_path / "ledger.json"
    path.write_text("{", encoding="utf-8")
    with pytest.raises(LedgerError, match="cannot parse"):
        Ledger.load(path)


def test_naive_timestamp_is_rejected(tmp_path):
    path = tmp_path / "ledger.json"
    path.write_text(
        '{"schema":"jhp.testkit.ledger/1","entries":['
        '{"experiment_id":"exp-test","tester_hash":"sha256:tester",'
        '"arm":"control","at":"2026-12-07T12:00:00"}]}',
        encoding="utf-8",
    )
    with pytest.raises(LedgerError, match="timezone"):
        Ledger.load(path)


def test_outcome_is_allow_listed(tmp_path):
    ledger = Ledger.load(tmp_path / "ledger.json")
    exp = experiment(cooldown_s=0)
    ledger.record(exp, "sha256:tester", "control", outcome="token abc", now=NOW)
    assert ledger.entries[0]["outcome"] == "unknown"


def test_existing_custom_parent_is_not_chmodded(tmp_path, monkeypatch):
    parent = tmp_path / "custom"
    parent.mkdir()
    calls = []
    monkeypatch.setattr(
        "jhp_testkit.ledger.os.chmod",
        lambda path, mode: calls.append((Path(path), mode)),
    )
    ledger = Ledger.load(parent / "ledger.json")
    ledger.ensure_writable()
    assert all(path != parent for path, _mode in calls)


def test_locked_loads_and_creates_lock_file(tmp_path):
    path = tmp_path / "ledger.json"
    with Ledger.locked(path) as ledger:
        assert ledger.entries == []
    assert (tmp_path / "ledger.json.lock").exists()


def test_lock_released_after_body_exception(tmp_path):
    path = tmp_path / "ledger.json"
    with pytest.raises(RuntimeError, match="boom"):
        with Ledger.locked(path):
            raise RuntimeError("boom")
    with Ledger.locked(path):
        pass


@pytest.mark.skipif(os.name == "nt", reason="symlink creation may need privileges")
def test_symlinked_ledger_shares_lock(tmp_path):
    target = tmp_path / "real" / "ledger.json"
    target.parent.mkdir()
    target.write_text(
        '{"schema":"jhp.testkit.ledger/1","entries":[]}',
        encoding="utf-8",
    )
    link = tmp_path / "link.json"
    link.symlink_to(target)

    assert Ledger.load(link).path == target.resolve()
    with Ledger.locked(link):
        pass
    assert (target.parent / "ledger.json.lock").exists()
    assert not (tmp_path / "link.json.lock").exists()


def test_lock_timeout_parsing(monkeypatch):
    for raw, expected in [
        ("nan", 120.0),
        ("inf", 120.0),
        ("abc", 120.0),
        ("-1", 0.0),
        ("0.5", 0.5),
    ]:
        monkeypatch.setenv("JHP_LEDGER_LOCK_TIMEOUT", raw)
        assert _lock_timeout() == expected


def test_lock_error_classification():
    assert _is_contention(OSError(errno.EACCES, "denied"))
    assert _is_contention(OSError(errno.EAGAIN, "again"))
    assert not _is_contention(OSError(errno.EBADF, "bad fd"))
    with pytest.raises(LedgerError, match="cannot lock"):
        _handle_lock_error(OSError(errno.EBADF, "bad fd"), time.monotonic() + 10)


def test_lock_failure_skips_body_and_unlock(tmp_path, monkeypatch):
    unlocked = []
    body = []

    def fail_lock(_handle):
        raise LedgerError("another submit is holding the ledger lock")

    monkeypatch.setattr("jhp_testkit.ledger._lock_handle", fail_lock)
    monkeypatch.setattr(
        "jhp_testkit.ledger._unlock_handle",
        lambda handle: unlocked.append(handle),
    )
    with pytest.raises(LedgerError, match="holding the ledger lock"):
        with Ledger.locked(tmp_path / "ledger.json"):
            body.append("ran")
    assert body == []
    assert unlocked == []


def test_lock_contention_times_out(tmp_path):
    path = tmp_path / "ledger.json"
    root = Path(__file__).resolve().parents[1]
    code = (
        "import sys\n"
        "from jhp_testkit.ledger import Ledger, LedgerError\n"
        "try:\n"
        "    with Ledger.locked(sys.argv[1]):\n"
        "        pass\n"
        "except LedgerError as exc:\n"
        "    print(exc)\n"
        "    sys.exit(3)\n"
        "print('acquired')\n"
    )
    env = os.environ.copy()
    env["JHP_LEDGER_LOCK_TIMEOUT"] = "0.2"
    env["PYTHONPATH"] = str(root)
    with Ledger.locked(path):
        started = time.monotonic()
        result = subprocess.run(
            [sys.executable, "-c", code, str(path)],
            capture_output=True,
            text=True,
            timeout=30,
            env=env,
        )
        elapsed = time.monotonic() - started
    assert result.returncode == 3, result.stderr
    assert "holding the ledger lock" in result.stdout
    assert elapsed >= 0.2


def test_lock_waits_for_release(tmp_path):
    path = tmp_path / "ledger.json"
    root = Path(__file__).resolve().parents[1]
    code = (
        "import sys\n"
        "from jhp_testkit.ledger import Ledger\n"
        "with Ledger.locked(sys.argv[1]):\n"
        "    print('acquired')\n"
    )
    env = os.environ.copy()
    env["JHP_LEDGER_LOCK_TIMEOUT"] = "10"
    env["PYTHONPATH"] = str(root)
    with Ledger.locked(path):
        proc = subprocess.Popen(
            [sys.executable, "-c", code, str(path)],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=env,
        )
        time.sleep(0.4)
        assert proc.poll() is None
    try:
        out, err = proc.communicate(timeout=30)
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
    assert proc.returncode == 0, err
    assert "acquired" in out


def test_ensure_writable_tests_existing_replace(tmp_path, monkeypatch):
    path = tmp_path / "ledger.json"
    path.write_text(
        '{"schema":"jhp.testkit.ledger/1","entries":[]}',
        encoding="utf-8",
    )
    ledger = Ledger.load(path)

    def fail_replace(*_args, **_kwargs):
        raise OSError("read-only")

    monkeypatch.setattr("jhp_testkit.ledger.os.replace", fail_replace)
    with pytest.raises(LedgerError, match="not writable"):
        ledger.ensure_writable()

