import pytest

from jhp_testkit.redact import PiiError, hash_value, message_class, redact_report


def base_report():
    return {
        "schema": "jhp.testkit.report/1",
        "experiment_id": "exp-selruntime",
        "variant_id": "exp-selruntime.test",
        "experiment_hash": "sha256:0123456789abcdef",
        "assignment": "test",
        "tester": {
            "anonymous_id": "sha256:0123456789abcdef",
            "platform": "android",
            "school_tier": "A",
            "token": "secret",
        },
        "result": {
            "outcome": "success",
            "error_code": 0,
            "rrid": "1234567890",
            "lat": 22.1,
        },
        "consent": {
            "own_account": True,
            "no_pii": True,
            "share_aggregate": True,
        },
        "created_at": "2026-12-07T00:00:00Z",
        "token": "secret",
    }


def test_redact_drops_unknown_and_forbidden_fields():
    safe = redact_report(base_report())
    assert "token" not in safe
    assert "token" not in safe["tester"]
    assert "lat" not in safe["result"]
    assert "rrid" not in safe["result"]
    assert safe["result"]["rrid_hash"].startswith("sha256:")
    assert safe["result"]["outcome"] == "success"


def test_redact_rejects_phone_like_value():
    report = base_report()
    report["tester"]["anonymous_id"] = "13800138000"
    with pytest.raises(PiiError):
        redact_report(report)


def test_redact_rejects_email_like_value():
    report = base_report()
    report["tester"]["school_tier"] = "a@b.com"
    with pytest.raises(PiiError):
        redact_report(report)


def test_redact_rejects_malformed_hash():
    report = base_report()
    report["tester"]["anonymous_id"] = "sha256:not-a-hash"
    with pytest.raises(PiiError):
        redact_report(report)


def test_sha256_prefix_does_not_bypass_pii_guard():
    for value in (
        "sha256:13800138000",
        "sha256:alice@example.com",
        "sha256:" + "a" * 32,
    ):
        report = base_report()
        report["tester"]["anonymous_id"] = value
        with pytest.raises(PiiError):
            redact_report(report)


def test_phone_like_tester_hashes_are_accepted():
    for value in (
        "sha256:2637492800122235",
        "sha256:0000013800138000",
        "sha256:a13800138000abcd",
    ):
        report = base_report()
        report["tester"]["anonymous_id"] = value
        safe = redact_report(report)
        assert safe["tester"]["anonymous_id"] == value


def test_phone_like_rrid_hash_is_rejected():
    report = base_report()
    report["result"]["rrid_hash"] = "sha256:a13800138000abcd"
    with pytest.raises(PiiError, match="rrid"):
        redact_report(report)



def test_hash_value_is_stable_and_short():
    first = hash_value("1234567890")
    assert first == hash_value("1234567890")
    assert first.startswith("sha256:")
    assert len(first) == len("sha256:") + 16


def test_message_class_never_keeps_raw_text():
    assert message_class("app参数错误24") == "app_parameter_24"
    assert message_class("request timeout") == "timeout"
    assert message_class("something else") == "other"
