import json

import pytest

from jhp_testkit.redact import PiiError
from jhp_testkit.report import (
    ReportError,
    validate_against_schema,
    validate_report,
    write_report,
)


def valid_report():
    return {
        "schema": "jhp.testkit.report/1",
        "experiment_id": "exp-selruntime",
        "variant_id": "exp-selruntime.test",
        "assignment": "test",
        "tester": {
            "anonymous_id": "sha256:0123456789abcdef",
            "platform": "android",
            "school_tier": "A",
        },
        "control": {"outcome": "error", "error_code": 24, "http_status": 200},
        "test": {"outcome": "success", "error_code": 0, "http_status": 200},
        "consent": {
            "own_account": True,
            "no_pii": True,
            "share_aggregate": True,
        },
        "created_at": "2026-12-07T00:00:00Z",
    }


def test_valid_report_has_no_errors():
    assert validate_report(valid_report()) == []
    assert validate_against_schema(valid_report()) == []


def test_raw_anonymous_id_is_rejected():
    report = valid_report()
    report["tester"]["anonymous_id"] = "alice-the-student"
    errors = validate_report(report)
    assert any("anonymous_id" in error for error in errors)


def test_unhashable_assignment_does_not_crash():
    report = valid_report()
    report["assignment"] = ["control"]
    errors = validate_report(report)
    assert any("assignment" in error for error in errors)


@pytest.mark.parametrize("field", ["platform", "school_tier"])
def test_unhashable_tester_enum_does_not_crash(field):
    report = valid_report()
    report["tester"][field] = ["android"]
    errors = validate_report(report)
    assert any(field in error for error in errors)


def test_phone_like_error_code_is_rejected():
    report = valid_report()
    report["control"]["error_code"] = 13800138000
    errors = validate_report(report)
    assert any("error_code" in error for error in errors)



def test_schema_rejects_extra_top_level_field():
    report = valid_report()
    report["extra"] = "x"
    assert validate_report(report) == []
    assert validate_against_schema(report) != []




def test_missing_consent_is_rejected():
    report = valid_report()
    report["consent"]["no_pii"] = False
    errors = validate_report(report)
    assert any("consent.no_pii" in error for error in errors)


def test_write_report_drops_unknown_fields(tmp_path):
    report = valid_report()
    report["token"] = "secret"
    path = tmp_path / "report.json"
    safe = write_report(path, report)
    assert "token" not in safe
    assert "token" not in json.loads(path.read_text(encoding="utf-8"))


def test_write_report_rejects_pii(tmp_path):
    report = valid_report()
    report["tester"]["anonymous_id"] = "13800138000"
    with pytest.raises(PiiError):
        write_report(tmp_path / "report.json", report)


def test_write_report_rejects_bad_schema(tmp_path):
    report = valid_report()
    report["assignment"] = "both"
    with pytest.raises(ReportError):
        write_report(tmp_path / "report.json", report)
