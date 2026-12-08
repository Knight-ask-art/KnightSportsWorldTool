import json
from importlib.resources import files
from pathlib import Path

import pytest

from jhp_testkit.aggregate import AggregateError, aggregate_reports
from jhp_testkit.cli import main
from jhp_testkit.experiment import ExperimentCatalog

TESTER_A = "sha256:0123456789abcdef"
TESTER_B = "sha256:fedcba9876543210"
CATALOG = ExperimentCatalog.load(
    Path(str(files("jhp_testkit.data").joinpath("experiments.json")))
)


def sample_report(
    experiment="exp-selruntime",
    assignment="control",
    outcome="success",
    tester=TESTER_A,
    experiment_hash=None,
    **result,
):
    if experiment_hash is None:
        experiment_hash = CATALOG.get(experiment).definition_hash()
    return {
        "schema": "jhp.testkit.report/1",
        "experiment_id": experiment,
        "variant_id": f"{experiment}.{assignment}",
        "experiment_hash": experiment_hash,
        "assignment": assignment,
        "tester": {
            "anonymous_id": tester,
            "platform": "android",
            "school_tier": "A",
        },
        "result": {"outcome": outcome, **result},
        "consent": {"own_account": True, "no_pii": True, "share_aggregate": True},
        "created_at": "2026-12-08T00:00:00Z",
    }


def write_report(path, report):
    path.write_text(json.dumps(report), encoding="utf-8")
    return path


def test_aggregate_counts_by_experiment_and_arm(tmp_path):
    write_report(
        tmp_path / "a.json",
        sample_report("exp-selruntime", "control", "success", TESTER_A),
    )
    write_report(
        tmp_path / "b.json",
        sample_report("exp-selruntime", "test", "error", TESTER_A, error_code=24),
    )
    write_report(
        tmp_path / "c.json",
        sample_report("exp-policy", "control", "error", TESTER_B, error_code=24),
    )
    write_report(
        tmp_path / "d.json",
        sample_report("exp-policy", "test", "success", TESTER_B),
    )

    summary = aggregate_reports(tmp_path)
    assert summary["schema"] == "jhp.testkit.aggregate/1"
    assert summary["reports"] == {
        "total": 4,
        "valid": 4,
        "invalid": 0,
        "duplicates": 0,
        "withheld": 0,
    }
    assert summary["testers"] == {"unique_hashes": 2}

    sel = summary["by_experiment"]["exp-selruntime"]
    assert sel["total"] == 2
    assert sel["by_assignment"] == {"control": 1, "test": 1}
    assert sel["outcomes"] == {"error": 1, "success": 1}
    assert sel["error_codes"] == {"24": 1}

    policy = summary["by_experiment"]["exp-policy"]
    assert policy["total"] == 2
    assert policy["by_assignment"] == {"control": 1, "test": 1}


def test_aggregate_skips_invalid_and_pii(tmp_path):
    write_report(tmp_path / "valid.json", sample_report())
    (tmp_path / "broken.json").write_text("{not json", encoding="utf-8")
    (tmp_path / "array.json").write_text("[]", encoding="utf-8")
    write_report(
        tmp_path / "pii.json",
        sample_report(rrid_hash="sha256:0000013800138000"),
    )

    summary = aggregate_reports(tmp_path)
    assert summary["reports"] == {
        "total": 4,
        "valid": 1,
        "invalid": 3,
        "duplicates": 0,
        "withheld": 0,
    }
    reasons = {item["reason"] for item in summary["invalid_reports"]}
    assert reasons == {"invalid json", "not an object", "pii"}
    assert all(set(item) == {"index", "reason"} for item in summary["invalid_reports"])

    text = json.dumps(summary)
    assert TESTER_A not in text
    assert "sha256:0000013800138000" not in text
    assert "created_at" not in text
    assert str(tmp_path) not in text


def test_aggregate_deduplicates_identical_files(tmp_path):
    report = sample_report()
    write_report(tmp_path / "one.json", report)
    write_report(tmp_path / "two.json", report)

    summary = aggregate_reports(tmp_path)
    assert summary["reports"] == {
        "total": 2,
        "valid": 1,
        "invalid": 0,
        "duplicates": 1,
        "withheld": 0,
    }


def test_aggregate_respects_share_aggregate(tmp_path):
    write_report(tmp_path / "shared.json", sample_report(outcome="success"))
    withheld = sample_report(outcome="error", error_code=24)
    withheld["consent"]["share_aggregate"] = False
    write_report(tmp_path / "withheld.json", withheld)

    summary = aggregate_reports(tmp_path)
    assert summary["reports"] == {
        "total": 2,
        "valid": 1,
        "invalid": 0,
        "duplicates": 0,
        "withheld": 1,
    }
    assert summary["by_experiment"]["exp-selruntime"]["error_codes"] == {}


def test_aggregate_rejects_semantic_mismatches(tmp_path):
    write_report(
        tmp_path / "forged.json",
        sample_report(experiment_hash="sha256:0123456789abcdef"),
    )
    mismatch = sample_report()
    mismatch["variant_id"] = "exp-policy.control"
    write_report(tmp_path / "variant.json", mismatch)
    write_report(
        tmp_path / "unknown.json",
        sample_report(
            experiment="exp-unknown",
            experiment_hash="sha256:0123456789abcdef",
        ),
    )
    write_report(
        tmp_path / "buckets.json",
        sample_report(distance_bucket="13800", steps_bucket="138000"),
    )

    summary = aggregate_reports(tmp_path)
    assert summary["reports"] == {
        "total": 4,
        "valid": 0,
        "invalid": 4,
        "duplicates": 0,
        "withheld": 0,
    }
    assert {item["reason"] for item in summary["invalid_reports"]} == {"semantic"}
    assert summary["by_experiment"] == {}
    assert summary["testers"] == {"unique_hashes": 0}


def test_aggregate_all_withheld(tmp_path):
    report = sample_report()
    report["consent"]["share_aggregate"] = False
    write_report(tmp_path / "withheld.json", report)

    summary = aggregate_reports(tmp_path)
    assert summary["reports"]["withheld"] == 1
    assert summary["reports"]["valid"] == 0
    assert summary["by_experiment"] == {}
    assert summary["testers"] == {"unique_hashes": 0}


def test_aggregate_accepts_multiple_inputs(tmp_path):
    reports = tmp_path / "reports"
    reports.mkdir()
    extra = tmp_path / "extra"
    extra.mkdir()
    write_report(reports / "a.json", sample_report())
    write_report(extra / "b.json", sample_report(outcome="error", error_code=24))

    summary = aggregate_reports([reports, extra])
    assert summary["reports"]["total"] == 2
    assert summary["reports"]["valid"] == 2


def test_aggregate_rejects_output_as_direct_input(tmp_path):
    report = tmp_path / "report.json"
    write_report(report, sample_report())
    with pytest.raises(AggregateError, match="output path"):
        aggregate_reports([report], exclude=report)


def test_aggregate_requires_reports(tmp_path):
    with pytest.raises(AggregateError, match="not found"):
        aggregate_reports(tmp_path / "missing")
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(AggregateError, match="no report files"):
        aggregate_reports(empty)


def test_aggregate_cli_writes_summary(tmp_path, capsys):
    write_report(tmp_path / "a.json", sample_report(outcome="success"))
    write_report(tmp_path / "b.json", sample_report(outcome="error", error_code=24))
    out = tmp_path / "summary.json"

    assert main(["aggregate", "--reports", str(tmp_path), "--out", str(out)]) == 0
    assert "wrote" in capsys.readouterr().out
    summary = json.loads(out.read_text(encoding="utf-8"))
    assert summary["reports"]["valid"] == 2
    assert summary["by_experiment"]["exp-selruntime"]["error_codes"] == {"24": 1}
    assert TESTER_A not in out.read_text(encoding="utf-8")


def test_aggregate_cli_excludes_previous_output(tmp_path, capsys):
    reports = tmp_path / "reports"
    reports.mkdir()
    write_report(reports / "a.json", sample_report())
    out = reports / "summary.json"
    args = ["aggregate", "--reports", str(reports), "--out", str(out)]

    assert main(args) == 0
    first = json.loads(out.read_text(encoding="utf-8"))
    assert first["reports"]["total"] == 1
    assert first["reports"]["valid"] == 1

    assert main(args) == 0
    second = json.loads(out.read_text(encoding="utf-8"))
    assert second["reports"]["total"] == 1
    assert second["reports"]["valid"] == 1
    assert second["reports"]["invalid"] == 0


def test_aggregate_cli_uses_custom_catalog(tmp_path):
    report = tmp_path / "report.json"
    write_report(report, sample_report())
    catalog_path = tmp_path / "catalog.json"
    packaged = Path(str(files("jhp_testkit.data").joinpath("experiments.json")))
    payload = json.loads(packaged.read_text(encoding="utf-8"))
    payload["experiments"][0]["test"] = {"body.selRunTime": "custom"}
    catalog_path.write_text(json.dumps(payload), encoding="utf-8")

    out = tmp_path / "summary.json"
    assert main([
        "aggregate",
        "--catalog", str(catalog_path),
        "--reports", str(report),
        "--out", str(out),
    ]) == 0
    summary = json.loads(out.read_text(encoding="utf-8"))
    assert summary["reports"]["valid"] == 0
    assert summary["invalid_reports"] == [{"index": 0, "reason": "semantic"}]


def test_aggregate_cli_rejects_output_as_input(tmp_path, capsys):
    report = tmp_path / "report.json"
    write_report(report, sample_report())
    assert main([
        "aggregate",
        "--reports", str(report),
        "--out", str(report),
    ]) == 2
    assert "output path" in capsys.readouterr().err
