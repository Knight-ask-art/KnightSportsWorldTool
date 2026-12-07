import json
from pathlib import Path

from jhp_testkit.cli import main


def catalog_payload(active=False, enabled=False):
    return {
        "schema": "jhp.testkit.experiments/1",
        "updated_at": "2026-12-07T00:00:00Z",
        "submission_enabled": enabled,
        "experiments": [
            {
                "id": "exp-selruntime",
                "title": "selRunTime",
                "status": "active" if active else "draft",
                "risk": "low",
                "control": {"body.selRunTime": "actual_duration"},
                "test": {"body.selRunTime": "policy_min"},
                "max_submits": 2,
                "cooldown_s": 600,
                "daily_cap": 3,
                "requires_official_control": False,
                "min_sdk": "0.3.0.dev1",
            }
        ],
    }


def write_catalog(tmp_path, active=False, enabled=False):
    path = tmp_path / "experiments.json"
    path.write_text(json.dumps(catalog_payload(active, enabled)), encoding="utf-8")
    return path


def make_plan(tmp_path, catalog, *extra):
    plan_path = tmp_path / "plan.json"
    assert main([
        "plan",
        "--catalog", str(catalog),
        "--experiment", "exp-selruntime",
        "--anonymous-id", "tester-1",
        "--out", str(plan_path),
        *extra,
    ]) == 0
    return plan_path


def test_doctor_uses_packaged_catalog(capsys):
    assert main(["doctor"]) == 0
    out = capsys.readouterr().out
    assert "submission_enabled false" in out
    assert "experiments" in out
    assert main(["experiments"]) == 0
    assert "exp-selruntime" in capsys.readouterr().out


def test_shipped_example_plan_runs(capsys):
    path = Path(__file__).resolve().parent.parent / "examples" / "plan.selruntime.json"
    assert main(["run", "--plan", str(path)]) == 0
    assert '"submitted": false' in capsys.readouterr().out



def test_plan_run_and_submit_refusal(tmp_path, capsys):
    catalog = write_catalog(tmp_path)
    plan_path = make_plan(tmp_path, catalog)
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    assert plan["schema"] == "jhp.testkit.plan/1"
    assert plan["assignment"] in {"control", "test"}
    assert plan["experiment_hash"].startswith("sha256:")

    assert main(["run", "--catalog", str(catalog), "--plan", str(plan_path)]) == 0
    assert '"submitted": false' in capsys.readouterr().out

    assert main([
        "submit",
        "--catalog", str(catalog),
        "--plan", str(plan_path),
        "--ledger", str(tmp_path / "ledger.json"),
        "--confirm",
    ]) == 2
    assert "disabled" in capsys.readouterr().err


def test_report_writes_single_arm_result(tmp_path, capsys):
    catalog = write_catalog(tmp_path, active=True)
    plan_path = make_plan(tmp_path, catalog)
    report_path = tmp_path / "report.json"
    assert main([
        "report",
        "--catalog", str(catalog),
        "--plan", str(plan_path),
        "--anonymous-id", "tester-1",
        "--out", str(report_path),
        "--outcome", "error",
        "--error-code", "24",
        "--http-status", "200",
        "--rrid", "1234567890",
        "--i-own-account",
        "--no-pii",
    ]) == 0
    text = report_path.read_text(encoding="utf-8")
    assert "1234567890" not in text
    assert '"rrid_hash"' in text
    assert '"result"' in text


def test_manual_assignment_is_marked_and_rejected(tmp_path, capsys):
    catalog = write_catalog(tmp_path, active=True, enabled=True)
    plan_path = make_plan(tmp_path, catalog, "--assignment", "control")
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    assert plan["assignment"] == "manual"
    assert plan["manual_assignment"] == "control"
    assert plan["deterministic_assignment"] in {"control", "test"}

    assert main([
        "submit",
        "--catalog", str(catalog),
        "--plan", str(plan_path),
        "--ledger", str(tmp_path / "ledger.json"),
        "--confirm",
    ]) == 2
    assert "manual" in capsys.readouterr().err

    assert main([
        "report",
        "--catalog", str(catalog),
        "--plan", str(plan_path),
        "--anonymous-id", "tester-1",
        "--out", str(tmp_path / "report.json"),
        "--outcome", "success",
        "--i-own-account",
        "--no-pii",
    ]) == 2
    assert "manual" in capsys.readouterr().err


def test_submit_with_active_catalog_still_needs_adapter(tmp_path, capsys):
    catalog = write_catalog(tmp_path, active=True, enabled=True)
    plan_path = make_plan(tmp_path, catalog)
    assert main([
        "submit",
        "--catalog", str(catalog),
        "--plan", str(plan_path),
        "--ledger", str(tmp_path / "ledger.json"),
        "--confirm",
    ]) == 2
    assert "no client adapter" in capsys.readouterr().err


def test_tampered_experiment_id_is_rejected(tmp_path, capsys):
    catalog = write_catalog(tmp_path, active=True)
    plan_path = make_plan(tmp_path, catalog)
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    plan["experiment_id"] = "eyJhbGciOiJIUzI1NiJ9"
    plan_path.write_text(json.dumps(plan), encoding="utf-8")

    report_path = tmp_path / "report.json"
    assert main([
        "report",
        "--catalog", str(catalog),
        "--plan", str(plan_path),
        "--anonymous-id", "tester-1",
        "--out", str(report_path),
        "--outcome", "success",
        "--i-own-account",
        "--no-pii",
    ]) == 2
    assert not report_path.exists()


def test_tampered_anonymous_id_hash_is_rejected(tmp_path, capsys):
    catalog = write_catalog(tmp_path, active=True)
    plan_path = make_plan(tmp_path, catalog)
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    plan["anonymous_id_hash"] = "sha256:13800138000abcde"
    plan_path.write_text(json.dumps(plan), encoding="utf-8")

    report_path = tmp_path / "report.json"
    assert main([
        "report",
        "--catalog", str(catalog),
        "--plan", str(plan_path),
        "--anonymous-id", "tester-1",
        "--out", str(report_path),
        "--outcome", "success",
        "--i-own-account",
        "--no-pii",
    ]) == 2
    assert not report_path.exists()
    assert "anonymous_id" in capsys.readouterr().err


def test_tampered_arm_is_rejected(tmp_path, capsys):
    catalog = write_catalog(tmp_path, active=True)
    plan_path = make_plan(tmp_path, catalog)
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    other = "test" if plan["assignment"] == "control" else "control"
    plan["assignment"] = other
    plan["deterministic_assignment"] = other
    plan["variant_id"] = f"exp-selruntime.{other}"
    plan_path.write_text(json.dumps(plan), encoding="utf-8")

    report_path = tmp_path / "report.json"
    assert main([
        "report",
        "--catalog", str(catalog),
        "--plan", str(plan_path),
        "--anonymous-id", "tester-1",
        "--out", str(report_path),
        "--outcome", "success",
        "--i-own-account",
        "--no-pii",
    ]) == 2
    assert not report_path.exists()
    assert "deterministic_assignment" in capsys.readouterr().err


def test_tampered_variant_id_is_rejected(tmp_path, capsys):
    catalog = write_catalog(tmp_path, active=True)
    plan_path = make_plan(tmp_path, catalog)
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    plan["variant_id"] = "31.2304,121.4737"
    plan_path.write_text(json.dumps(plan), encoding="utf-8")

    assert main([
        "report",
        "--catalog", str(catalog),
        "--plan", str(plan_path),
        "--anonymous-id", "tester-1",
        "--out", str(tmp_path / "report.json"),
        "--outcome", "success",
        "--i-own-account",
        "--no-pii",
    ]) == 2


def test_tampered_constraints_are_rejected(tmp_path, capsys):
    catalog = write_catalog(tmp_path, active=True, enabled=True)
    plan_path = make_plan(tmp_path, catalog)
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    plan["constraints"]["max_submits"] = 10
    plan_path.write_text(json.dumps(plan), encoding="utf-8")

    assert main([
        "submit",
        "--catalog", str(catalog),
        "--plan", str(plan_path),
        "--ledger", str(tmp_path / "ledger.json"),
        "--confirm",
    ]) == 2
    assert "constraints" in capsys.readouterr().err


def test_malformed_plan_is_a_clean_error(tmp_path, capsys):
    catalog = write_catalog(tmp_path)
    plan_path = make_plan(tmp_path, catalog)
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    plan["assignment"] = ["control"]
    plan_path.write_text(json.dumps(plan), encoding="utf-8")

    assert main(["run", "--catalog", str(catalog), "--plan", str(plan_path)]) == 2
    assert "plan schema" in capsys.readouterr().err


def test_phone_like_anonymous_id_is_rejected(tmp_path, capsys):
    catalog = write_catalog(tmp_path)
    for value in ("13800138000", "138-0013-8000", "+8613800138000", "138 0013 8000"):
        assert main([
            "plan",
            "--catalog", str(catalog),
            "--experiment", "exp-selruntime",
            "--anonymous-id", value,
            "--out", str(tmp_path / "plan.json"),
        ]) == 2
        assert "random tester id" in capsys.readouterr().err


def test_imei_like_bucket_is_rejected(tmp_path, capsys):
    catalog = write_catalog(tmp_path, active=True)
    plan_path = make_plan(tmp_path, catalog)
    assert main([
        "report",
        "--catalog", str(catalog),
        "--plan", str(plan_path),
        "--anonymous-id", "tester-1",
        "--out", str(tmp_path / "report.json"),
        "--outcome", "success",
        "--distance-bucket", "356938035643809",
        "--i-own-account",
        "--no-pii",
    ]) == 2
    assert "distance_bucket" in capsys.readouterr().err


def test_min_sdk_too_new_is_rejected(tmp_path, capsys):
    payload = catalog_payload(active=True, enabled=True)
    payload["experiments"][0]["min_sdk"] = "99.0.0"
    catalog = tmp_path / "experiments.json"
    catalog.write_text(json.dumps(payload), encoding="utf-8")

    assert main([
        "plan",
        "--catalog", str(catalog),
        "--experiment", "exp-selruntime",
        "--anonymous-id", "tester-1",
        "--out", str(tmp_path / "plan.json"),
    ]) == 2
    assert "min_sdk" in capsys.readouterr().err


def test_submit_ledger_enforces_cooldown(tmp_path, capsys, monkeypatch):
    class FakeAdapter:
        name = "fake"

        def dry_run(self, plan):
            return {"submitted": False}

        def submit(self, plan, *, confirm):
            return {"submitted": True, "outcome": "success"}

    monkeypatch.setattr("jhp_testkit.cli.load_adapter", lambda name: FakeAdapter())
    catalog = write_catalog(tmp_path, active=True, enabled=True)
    plan_path = make_plan(tmp_path, catalog)
    ledger = tmp_path / "ledger.json"

    args = [
        "submit",
        "--catalog", str(catalog),
        "--plan", str(plan_path),
        "--ledger", str(ledger),
        "--confirm",
    ]
    assert main(args) == 0
    assert ledger.exists()
    assert main(args) == 2
    assert "cooldown" in capsys.readouterr().err


def test_adapter_without_submission_does_not_record(tmp_path, capsys, monkeypatch):
    class FakeAdapter:
        name = "fake"

        def dry_run(self, plan):
            return {"submitted": False}

        def submit(self, plan, *, confirm):
            return {"submitted": False, "outcome": "error"}

    monkeypatch.setattr("jhp_testkit.cli.load_adapter", lambda name: FakeAdapter())
    catalog = write_catalog(tmp_path, active=True, enabled=True)
    plan_path = make_plan(tmp_path, catalog)
    ledger = tmp_path / "ledger.json"

    assert main([
        "submit",
        "--catalog", str(catalog),
        "--plan", str(plan_path),
        "--ledger", str(ledger),
        "--confirm",
    ]) == 2
    assert "did not confirm" in capsys.readouterr().err
    assert not ledger.exists()
