import json
import os
from pathlib import Path

import pytest

from jhp_testkit.assignment import anonymous_hash, assignment_for
from jhp_testkit.cli import main
from jhp_testkit.identity import Identity
from jhp_testkit.ledger import LedgerError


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


def make_plan(tmp_path, catalog, *extra, anonymous_id="tester-1"):
    plan_path = tmp_path / "plan.json"
    assert main([
        "plan",
        "--catalog", str(catalog),
        "--experiment", "exp-selruntime",
        "--anonymous-id", anonymous_id,
        "--out", str(plan_path),
        *extra,
    ]) == 0
    return plan_path


def write_catalog_limits(tmp_path, **limits):
    payload = catalog_payload(active=True, enabled=True)
    payload["experiments"][0].update(limits)
    path = tmp_path / "experiments.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def submit_args(catalog, plan_path, ledger):
    return [
        "submit",
        "--catalog", str(catalog),
        "--plan", str(plan_path),
        "--ledger", str(ledger),
        "--confirm",
    ]


class RecordingAdapter:
    name = "fake"

    def __init__(self, submitted=True, outcome="success"):
        self.calls = 0
        self.submitted = submitted
        self.outcome = outcome
        self.confirm = None

    def dry_run(self, plan):
        return {"submitted": False}

    def submit(self, plan, *, confirm):
        self.calls += 1
        self.confirm = confirm
        return {"submitted": self.submitted, "outcome": self.outcome}


def test_doctor_uses_packaged_catalog(capsys):
    assert main(["doctor"]) == 0
    out = capsys.readouterr().out
    assert "submission_enabled false" in out
    assert "experiments" in out
    assert "identity" in out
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


def test_plan_uses_persistent_identity_and_salted_hash(tmp_path, capsys):
    catalog = write_catalog(tmp_path, active=True)
    identity = tmp_path / "identity.json"
    plan_path = tmp_path / "plan.json"
    plan_args = [
        "plan",
        "--catalog", str(catalog),
        "--experiment", "exp-selruntime",
        "--identity", str(identity),
        "--out", str(plan_path),
    ]
    assert main(plan_args) == 0
    plan_text = plan_path.read_text(encoding="utf-8")
    plan = json.loads(plan_text)
    stored = Identity.load(identity)
    assert stored.anonymous_id not in plan_text
    assert stored.salt not in plan_text
    assert plan["anonymous_id_hash"] == anonymous_hash(
        stored.anonymous_id, salt=stored.salt
    )
    assert plan["deterministic_assignment"] == assignment_for(
        stored.anonymous_id, "exp-selruntime", salt=stored.salt
    )

    second_path = tmp_path / "plan2.json"
    assert main(plan_args[:-1] + [str(second_path)]) == 0
    second = json.loads(second_path.read_text(encoding="utf-8"))
    assert second["anonymous_id_hash"] == plan["anonymous_id_hash"]

    report_path = tmp_path / "report.json"
    assert main([
        "report",
        "--catalog", str(catalog),
        "--plan", str(plan_path),
        "--identity", str(identity),
        "--out", str(report_path),
        "--outcome", "success",
        "--i-own-account",
        "--no-pii",
    ]) == 0
    report_text = report_path.read_text(encoding="utf-8")
    assert stored.anonymous_id not in report_text
    assert stored.salt not in report_text
    report = json.loads(report_text)
    assert report["tester"]["anonymous_id"] == plan["anonymous_id_hash"]


def test_report_with_wrong_identity_is_rejected(tmp_path, capsys):
    catalog = write_catalog(tmp_path, active=True)
    identity = tmp_path / "identity.json"
    plan_path = tmp_path / "plan.json"
    assert main([
        "plan",
        "--catalog", str(catalog),
        "--experiment", "exp-selruntime",
        "--identity", str(identity),
        "--out", str(plan_path),
    ]) == 0

    other = tmp_path / "other-identity.json"
    assert main([
        "plan",
        "--catalog", str(catalog),
        "--experiment", "exp-selruntime",
        "--identity", str(other),
        "--out", str(tmp_path / "other-plan.json"),
    ]) == 0

    assert main([
        "report",
        "--catalog", str(catalog),
        "--plan", str(plan_path),
        "--identity", str(other),
        "--out", str(tmp_path / "report.json"),
        "--outcome", "success",
        "--i-own-account",
        "--no-pii",
    ]) == 2
    assert "does not match" in capsys.readouterr().err


def test_report_does_not_create_missing_identity(tmp_path, capsys):
    catalog = write_catalog(tmp_path, active=True)
    identity = tmp_path / "identity.json"
    plan_path = tmp_path / "plan.json"
    assert main([
        "plan",
        "--catalog", str(catalog),
        "--experiment", "exp-selruntime",
        "--identity", str(identity),
        "--out", str(plan_path),
    ]) == 0

    missing = tmp_path / "missing-identity.json"
    assert main([
        "report",
        "--catalog", str(catalog),
        "--plan", str(plan_path),
        "--identity", str(missing),
        "--out", str(tmp_path / "report.json"),
        "--outcome", "success",
        "--i-own-account",
        "--no-pii",
    ]) == 2
    assert "not found" in capsys.readouterr().err
    assert not missing.exists()


def test_explicit_id_with_identity_is_salted(tmp_path):
    catalog = write_catalog(tmp_path, active=True)
    identity = tmp_path / "identity.json"
    plan_path = tmp_path / "plan.json"
    assert main([
        "plan",
        "--catalog", str(catalog),
        "--experiment", "exp-selruntime",
        "--anonymous-id", "tester-1",
        "--identity", str(identity),
        "--out", str(plan_path),
    ]) == 0
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    stored = Identity.load(identity)
    assert stored.anonymous_id == "tester-1"
    assert plan["anonymous_id_hash"] == anonymous_hash("tester-1", salt=stored.salt)

    assert main([
        "report",
        "--catalog", str(catalog),
        "--plan", str(plan_path),
        "--identity", str(identity),
        "--out", str(tmp_path / "report.json"),
        "--outcome", "success",
        "--i-own-account",
        "--no-pii",
    ]) == 0


def test_phone_like_generated_identity_round_trip(tmp_path):
    catalog = write_catalog(tmp_path, active=True)
    identity = tmp_path / "identity.json"
    identity.write_text(
        json.dumps(
            {
                "schema": "jhp.testkit.identity/1",
                "anonymous_id": "anon-7df6764c0da1c16551338518b92fe749",
                "salt": "00" * 32,
                "created_at": "2026-12-08T00:00:00Z",
            }
        ),
        encoding="utf-8",
    )
    plan_path = tmp_path / "plan.json"
    assert main([
        "plan",
        "--catalog", str(catalog),
        "--experiment", "exp-selruntime",
        "--identity", str(identity),
        "--out", str(plan_path),
    ]) == 0
    assert main([
        "report",
        "--catalog", str(catalog),
        "--plan", str(plan_path),
        "--identity", str(identity),
        "--out", str(tmp_path / "report.json"),
        "--outcome", "success",
        "--i-own-account",
        "--no-pii",
    ]) == 0


def test_explicit_id_without_identity_stays_legacy(tmp_path):
    catalog = write_catalog(tmp_path)
    plan_path = make_plan(tmp_path, catalog)
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    assert plan["anonymous_id_hash"] == anonymous_hash("tester-1")


def test_default_identity_is_created_under_testkit_home(tmp_path):
    catalog = write_catalog(tmp_path, active=True)
    plan_path = tmp_path / "plan.json"
    assert main([
        "plan",
        "--catalog", str(catalog),
        "--experiment", "exp-selruntime",
        "--out", str(plan_path),
    ]) == 0
    home = Path(os.environ["JHP_TESTKIT_HOME"])
    assert (home / "identity.json").exists()
    assert main([
        "report",
        "--catalog", str(catalog),
        "--plan", str(plan_path),
        "--out", str(tmp_path / "report.json"),
        "--outcome", "success",
        "--i-own-account",
        "--no-pii",
    ]) == 0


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


def test_submit_ledger_enforces_max_submits(tmp_path, capsys, monkeypatch):
    adapter = RecordingAdapter()
    monkeypatch.setattr("jhp_testkit.cli.load_adapter", lambda name: adapter)
    catalog = write_catalog_limits(
        tmp_path, max_submits=1, cooldown_s=0, daily_cap=10
    )
    plan_path = make_plan(tmp_path, catalog)
    ledger = tmp_path / "ledger.json"
    args = submit_args(catalog, plan_path, ledger)

    assert main(args) == 0
    assert adapter.calls == 1
    assert main(args) == 2
    assert "max_submits" in capsys.readouterr().err
    assert adapter.calls == 1


def test_submit_ledger_enforces_daily_cap(tmp_path, capsys, monkeypatch):
    adapter = RecordingAdapter()
    monkeypatch.setattr("jhp_testkit.cli.load_adapter", lambda name: adapter)
    catalog = write_catalog_limits(
        tmp_path, max_submits=10, cooldown_s=0, daily_cap=1
    )
    plan_path = make_plan(tmp_path, catalog)
    ledger = tmp_path / "ledger.json"
    args = submit_args(catalog, plan_path, ledger)

    assert main(args) == 0
    assert adapter.calls == 1
    assert main(args) == 2
    assert "daily_cap" in capsys.readouterr().err
    assert adapter.calls == 1


def test_submit_rejects_corrupt_ledger(tmp_path, capsys, monkeypatch):
    adapter = RecordingAdapter()
    monkeypatch.setattr("jhp_testkit.cli.load_adapter", lambda name: adapter)
    catalog = write_catalog(tmp_path, active=True, enabled=True)
    plan_path = make_plan(tmp_path, catalog)
    ledger = tmp_path / "ledger.json"
    ledger.write_text("{not json", encoding="utf-8")

    assert main(submit_args(catalog, plan_path, ledger)) == 2
    assert "cannot parse ledger" in capsys.readouterr().err
    assert adapter.calls == 0
    assert ledger.read_text(encoding="utf-8") == "{not json"


def test_submit_reports_ledger_write_failure(tmp_path, capsys, monkeypatch):
    adapter = RecordingAdapter()
    monkeypatch.setattr("jhp_testkit.cli.load_adapter", lambda name: adapter)

    def fail_replace(*_args, **_kwargs):
        raise OSError("disk full")

    # Patches stdlib os.replace; only the ledger's atomic save calls it here.
    monkeypatch.setattr("jhp_testkit.ledger.os.replace", fail_replace)
    catalog = write_catalog(tmp_path, active=True, enabled=True)
    plan_path = make_plan(tmp_path, catalog)
    ledger = tmp_path / "ledger.json"

    assert main(submit_args(catalog, plan_path, ledger)) == 2
    assert "do not retry blindly" in capsys.readouterr().err
    assert adapter.calls == 1
    assert not ledger.exists()


def test_submit_lock_failure_skips_adapter(tmp_path, capsys, monkeypatch):
    adapter = RecordingAdapter()
    monkeypatch.setattr("jhp_testkit.cli.load_adapter", lambda name: adapter)

    def fail_lock(_handle):
        raise LedgerError("another submit is holding the ledger lock")

    monkeypatch.setattr("jhp_testkit.ledger._lock_handle", fail_lock)
    catalog = write_catalog(tmp_path, active=True, enabled=True)
    plan_path = make_plan(tmp_path, catalog)
    ledger = tmp_path / "ledger.json"

    assert main(submit_args(catalog, plan_path, ledger)) == 2
    assert "holding the ledger lock" in capsys.readouterr().err
    assert adapter.calls == 0
    assert not ledger.exists()


@pytest.mark.parametrize("anonymous_id", ["tester-1", "tester-4"])
def test_submit_ledger_records_outcome_and_arm(tmp_path, monkeypatch, anonymous_id):
    adapter = RecordingAdapter(outcome="error")
    monkeypatch.setattr("jhp_testkit.cli.load_adapter", lambda name: adapter)
    catalog = write_catalog(tmp_path, active=True, enabled=True)
    plan_path = make_plan(tmp_path, catalog, anonymous_id=anonymous_id)
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    ledger = tmp_path / "ledger.json"

    assert main(submit_args(catalog, plan_path, ledger)) == 0
    entries = json.loads(ledger.read_text(encoding="utf-8"))["entries"]
    assert len(entries) == 1
    assert entries[0]["outcome"] == "error"
    assert entries[0]["arm"] == plan["assignment"]
    assert adapter.confirm is True

