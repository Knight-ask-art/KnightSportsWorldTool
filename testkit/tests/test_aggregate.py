import json

import pytest

from jhp_testkit.aggregate import AggregateError, aggregate_reports
from jhp_testkit.cli import main

TESTER_A = "sha256:0123456789abcdef"
TESTER_B = "sha256:fedcba9876543210"


def sample_report(
    experiment="exp-selruntime",
    assignment="control",
    outcome="success",
    tester=TESTER_A,
    **result,
):
    return {
        "schema": "jhp.testkit.report/1",
        "experiment_id": experiment,
        "variant_id": f"{experiment}.{assignment}",
        "experiment_hash": "sha256:200898edcb74b001",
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
    assert sel["definition_hashes"] == ["sha256:200898edcb74b001"]

    policy = summary["by_experiment"]["exp-policy"]
    assert policy["total"] == 2
    assert policy["by_assignment"] == {"control": 1, "test": 1}


def test_aggregate_skips_invalid_and_pii(tmp_path):
    write_report(tmp_path / "valid.json", sample_report())
    (tmp_path / "broken.json").write_text("{not json", encoding="utf-8")
    write_report(
        tmp_path / "pii.json",
        sample_report(rrid_hash="sha256:0000013800138000"),
    )

    summary = aggregate_reports(tmp_path)
    assert summary["reports"] == {
        "total": 3,
        "valid": 1,
        "invalid": 2,
        "duplicates": 0,
        "withheld": 0,
    }
    reasons = {item["reason"] for item in summary["invalid_reports"]}
    assert reasons == {"invalid json", "pii"}

    text = json.dumps(summary)
    assert TESTER_A not in text
    assert "sha256:0000013800138000" not in text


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
