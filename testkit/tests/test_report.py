import json
from importlib.resources import files
from pathlib import Path

import pytest

from jhp_testkit.experiment import ExperimentCatalog
from jhp_testkit.redact import PiiError
from jhp_testkit.report import (
    ReportError,
    validate_against_schema,
    validate_report,
    write_report,
)

CATALOG = ExperimentCatalog.load(
    Path(str(files("jhp_testkit.data").joinpath("experiments.json")))
)
EXPERIMENT_HASH = CATALOG.get("exp-selruntime").definition_hash()


def valid_report():
    return {
        "schema": "jhp.testkit.report/1",
        "experiment_id": "exp-selruntime",
        "variant_id": "exp-selruntime.test",
        "experiment_hash": EXPERIMENT_HASH,
        "assignment": "test",
        "tester": {
            "anonymous_id": "sha256:0123456789abcdef",
            "platform": "android",
            "school_tier": "A",
        },
        "result": {"outcome": "success", "error_code": 0, "http_status": 200},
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


def test_unknown_experiment_is_rejected():
    report = valid_report()
    report["experiment_id"] = "alice-wang"
    report["variant_id"] = "alice-wang.test"
    errors = validate_report(report)
    assert any("unknown experiment" in error for error in errors)


def test_experiment_hash_must_match_catalog():
    report = valid_report()
    report["experiment_hash"] = "sha256:0000000000000000"
    errors = validate_report(report)
    assert any("experiment_hash" in error for error in errors)



def test_variant_must_match_experiment_and_assignment():
    report = valid_report()
    report["variant_id"] = "exp-selruntime.control"
    errors = validate_report(report)
    assert any("variant_id" in error for error in errors)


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
    report["result"]["error_code"] = 13800138000
    errors = validate_report(report)
    assert any("error_code" in error for error in errors)


def test_imei_like_bucket_is_rejected():
    report = valid_report()
    report["result"]["distance_bucket"] = "356938035643809"
    errors = validate_report(report)
    assert any("distance_bucket" in error for error in errors)


def test_reversed_bucket_is_rejected():
    report = valid_report()
    report["result"]["steps_bucket"] = "1000-500"
    errors = validate_report(report)
    assert any("steps_bucket" in error for error in errors)


def test_split_bucket_phone_is_rejected():
    report = valid_report()
    report["result"]["distance_bucket"] = "13800"
    report["result"]["steps_bucket"] = "138000"
    errors = validate_report(report)
    assert any("phone" in error for error in errors)


def test_invalid_timestamp_is_rejected():
    report = valid_report()
    report["created_at"] = "not-a-date"
    errors = validate_report(report)
    assert any("created_at" in error for error in errors)


def test_date_only_timestamp_is_rejected():
    report = valid_report()
    report["created_at"] = "2026-01-01"
    errors = validate_report(report)
    assert any("created_at" in error for error in errors)



def test_extra_top_level_field_is_rejected():
    report = valid_report()
    report["extra"] = "x"
    assert validate_report(report) != []
    assert validate_against_schema(report) != []


def test_shipped_example_report_is_valid():
    path = Path(__file__).resolve().parent.parent / "examples" / "report.example.json"
    report = json.loads(path.read_text(encoding="utf-8"))
    assert validate_report(report) == []
    assert validate_against_schema(report) == []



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
    report["assignment"] = "manual"
    with pytest.raises(ReportError):
        write_report(tmp_path / "report.json", report)
