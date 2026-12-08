import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from jhp_testkit.identity import (
    ANONYMOUS_ID_RE,
    SALT_RE,
    Identity,
    IdentityError,
    IdentityNotFound,
    _IdentityNotReady,
    identity_path,
    validate_anonymous_id,
)


def valid_payload(tmp_path):
    identity = Identity.load_or_create(tmp_path / "identity.json")
    return json.loads(Path(identity.path).read_text(encoding="utf-8"))


def test_load_or_create_is_stable(tmp_path):
    path = tmp_path / "identity.json"
    first = Identity.load_or_create(path)
    second = Identity.load_or_create(path)
    assert first == second
    assert ANONYMOUS_ID_RE.fullmatch(first.anonymous_id)
    assert SALT_RE.fullmatch(first.salt)
    assert first.path == path.resolve()


def test_explicit_id_is_stored(tmp_path):
    path = tmp_path / "identity.json"
    identity = Identity.load_or_create(path, anonymous_id="tester-1")
    assert identity.anonymous_id == "tester-1"
    assert Identity.load_or_create(path).anonymous_id == "tester-1"


def test_explicit_id_must_match_existing_identity(tmp_path):
    path = tmp_path / "identity.json"
    Identity.load_or_create(path, anonymous_id="tester-1")
    with pytest.raises(IdentityError, match="different tester id"):
        Identity.load_or_create(path, anonymous_id="tester-2")


def test_create_race_checks_explicit_id(tmp_path):
    path = tmp_path / "identity.json"
    winner = Identity.load_or_create(path)
    with pytest.raises(IdentityError, match="different tester id"):
        Identity._create(path, anonymous_id="tester-9")
    assert Identity.load(path) == winner


def test_empty_identity_has_remediation(tmp_path):
    path = tmp_path / "identity.json"
    path.write_text("", encoding="utf-8")
    with pytest.raises(IdentityError, match="delete it to regenerate"):
        Identity.load(path)


def test_bad_created_at_is_rejected(tmp_path):
    payload = valid_payload(tmp_path)
    payload["created_at"] = "not-a-date"
    path = tmp_path / "identity.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(IdentityError, match="ISO-8601"):
        Identity.load(path)


def test_create_permission_error_is_wrapped(tmp_path, monkeypatch):
    def fail_open(*_args, **_kwargs):
        raise PermissionError("denied")

    monkeypatch.setattr("jhp_testkit.identity.os.open", fail_open)
    with pytest.raises(IdentityError, match="cannot create identity"):
        Identity.load_or_create(tmp_path / "identity.json")


def test_concurrent_processes_share_identity(tmp_path):
    path = tmp_path / "identity.json"
    root = Path(__file__).resolve().parents[1]
    code = (
        "import sys\n"
        "from jhp_testkit.identity import Identity\n"
        "identity = Identity.load_or_create(sys.argv[1])\n"
        "print(identity.anonymous_id, identity.salt)\n"
    )
    env = os.environ.copy()
    env["PYTHONPATH"] = str(root)
    procs = [
        subprocess.Popen(
            [sys.executable, "-c", code, str(path)],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=env,
        )
        for _ in range(8)
    ]
    outputs = []
    for proc in procs:
        out, err = proc.communicate(timeout=30)
        assert proc.returncode == 0, err
        outputs.append(out.strip())
    assert all(outputs)
    assert len(set(outputs)) == 1


def test_concurrent_creation_returns_same_identity(tmp_path):
    path = tmp_path / "identity.json"
    with ThreadPoolExecutor(max_workers=8) as pool:
        identities = list(
            pool.map(lambda _index: Identity.load_or_create(path), range(8))
        )
    assert len({identity.anonymous_id for identity in identities}) == 1
    assert len({identity.salt for identity in identities}) == 1


def test_identity_with_bad_id_is_rejected(tmp_path):
    payload = valid_payload(tmp_path)
    payload["anonymous_id"] = "13800138000"
    path = tmp_path / "identity.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(IdentityError, match="random tester id"):
        Identity.load(path)


def test_identity_file_permissions(tmp_path):
    path = tmp_path / "identity.json"
    Identity.load_or_create(path)
    if os.name != "nt":
        assert path.stat().st_mode & 0o777 == 0o600
        assert path.parent.stat().st_mode & 0o777 == 0o700


def test_missing_identity_is_a_clean_error(tmp_path):
    with pytest.raises(IdentityError, match="not found"):
        Identity.load(tmp_path / "missing.json")


def test_corrupt_identity_is_rejected(tmp_path):
    path = tmp_path / "identity.json"
    path.write_text("{", encoding="utf-8")
    with pytest.raises(IdentityError, match="cannot parse"):
        Identity.load(path)


def test_non_utf8_identity_is_rejected(tmp_path):
    path = tmp_path / "identity.json"
    path.write_bytes(b'{"schema": "\xff\xfe"}')
    with pytest.raises(IdentityError, match="cannot read"):
        Identity.load(path)


def test_wrong_schema_is_rejected(tmp_path):
    path = tmp_path / "identity.json"
    path.write_text(json.dumps({"schema": "nope"}), encoding="utf-8")
    with pytest.raises(IdentityError, match="schema"):
        Identity.load(path)


@pytest.mark.parametrize("field", ["anonymous_id", "salt", "created_at"])
def test_missing_fields_are_rejected(tmp_path, field):
    payload = valid_payload(tmp_path)
    del payload[field]
    path = tmp_path / "identity.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(IdentityError):
        Identity.load(path)


def test_bad_salt_is_rejected(tmp_path):
    payload = valid_payload(tmp_path)
    payload["salt"] = "not-hex"
    path = tmp_path / "identity.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(IdentityError, match="salt"):
        Identity.load(path)


def test_identity_path_honors_testkit_home(tmp_path, monkeypatch):
    monkeypatch.setenv("JHP_TESTKIT_HOME", str(tmp_path / "home"))
    assert identity_path() == (tmp_path / "home" / "identity.json").resolve()
    assert identity_path(tmp_path / "custom.json") == tmp_path / "custom.json"


def test_relative_testkit_home_is_rejected(monkeypatch):
    monkeypatch.setenv("JHP_TESTKIT_HOME", "relative-home")
    with pytest.raises(IdentityError, match="absolute"):
        identity_path()


@pytest.mark.parametrize(
    "value",
    ["13800138000", "138-0013-8000", "+8613800138000", "a@b.com", "1234"],
)
def test_phone_email_and_all_digit_ids_are_rejected(value):
    with pytest.raises(ValueError, match="random tester id"):
        validate_anonymous_id(value)


def test_random_ids_are_accepted():
    validate_anonymous_id("anon-0123456789abcdef0123456789abcdef")
    validate_anonymous_id("tester-1")


def test_phone_like_generated_id_is_accepted(tmp_path):
    value = "anon-7df6764c0da1c16551338518b92fe749"
    validate_anonymous_id(value)
    path = tmp_path / "identity.json"
    path.write_text(
        json.dumps(
            {
                "schema": "jhp.testkit.identity/1",
                "anonymous_id": value,
                "salt": "00" * 32,
                "created_at": "2026-12-08T00:00:00Z",
            }
        ),
        encoding="utf-8",
    )
    assert Identity.load(path).anonymous_id == value


def test_missing_identity_is_not_found(tmp_path):
    with pytest.raises(IdentityNotFound):
        Identity.load(tmp_path / "missing.json")


def test_load_with_retry_handles_partial_file(tmp_path, monkeypatch):
    path = tmp_path / "identity.json"
    winner = Identity.load_or_create(path)
    calls = []

    def fake_load(_path):
        calls.append(_path)
        if len(calls) < 3:
            raise _IdentityNotReady("not ready")
        return winner

    monkeypatch.setattr("jhp_testkit.identity.Identity.load", fake_load)
    monkeypatch.setattr("jhp_testkit.identity.time.sleep", lambda _seconds: None)
    assert Identity._load_with_retry(path) == winner
    assert len(calls) == 3


def test_load_with_retry_reports_stuck_writer(tmp_path, monkeypatch):
    def fake_load(_path):
        raise _IdentityNotReady("not ready")

    monkeypatch.setattr("jhp_testkit.identity.Identity.load", fake_load)
    monkeypatch.setattr("jhp_testkit.identity.time.sleep", lambda _seconds: None)
    with pytest.raises(IdentityError, match="still being completed"):
        Identity._load_with_retry(tmp_path / "identity.json")
