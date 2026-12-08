import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from jhp_testkit.identity import (
    ANONYMOUS_ID_RE,
    SALT_RE,
    Identity,
    IdentityError,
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
    assert identity_path() == tmp_path / "home" / "identity.json"
    assert identity_path(tmp_path / "custom.json") == tmp_path / "custom.json"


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
