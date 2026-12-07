import json

from jhp_testkit.cli import main


def catalog_payload():
    return {
        "schema": "jhp.testkit.experiments/1",
        "updated_at": "2026-12-07T00:00:00Z",
        "submission_enabled": False,
        "experiments": [
            {
                "id": "exp-selruntime",
                "title": "selRunTime",
                "status": "draft",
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


def write_catalog(tmp_path):
    path = tmp_path / "experiments.json"
    path.write_text(json.dumps(catalog_payload()), encoding="utf-8")
    return path


def write_active_catalog(tmp_path):
    payload = catalog_payload()
    payload["submission_enabled"] = True
    payload["experiments"][0]["status"] = "active"
    path = tmp_path / "experiments.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def test_doctor_and_experiments(tmp_path, capsys):
    catalog = write_catalog(tmp_path)
    assert main(["doctor", "--catalog", str(catalog)]) == 0
    out = capsys.readouterr().out
    assert "submission_enabled false" in out
    assert main(["experiments", "--catalog", str(catalog)]) == 0
    assert "exp-selruntime" in capsys.readouterr().out


def test_plan_run_and_submit_refusal(tmp_path, capsys):
    catalog = write_catalog(tmp_path)
    plan_path = tmp_path / "plan.json"
    assert main([
        "plan",
        "--catalog", str(catalog),
        "--experiment", "exp-selruntime",
        "--anonymous-id", "tester-1",
        "--out", str(plan_path),
    ]) == 0
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    assert plan["schema"] == "jhp.testkit.plan/1"
    assert plan["assignment"] in {"control", "test"}

    assert main([
        "run",
        "--catalog", str(catalog),
        "--plan", str(plan_path),
    ]) == 0
    assert '"submitted": false' in capsys.readouterr().out

    assert main([
        "submit",
        "--catalog", str(catalog),
        "--plan", str(plan_path),
        "--confirm",
    ]) == 2
    assert "disabled" in capsys.readouterr().err


def test_report_writes_redacted_json(tmp_path, capsys):
    catalog = write_catalog(tmp_path)
    plan_path = tmp_path / "plan.json"
    assert main([
        "plan",
        "--catalog", str(catalog),
        "--experiment", "exp-selruntime",
        "--anonymous-id", "tester-1",
        "--out", str(plan_path),
    ]) == 0

    report_path = tmp_path / "report.json"
    assert main([
        "report",
        "--catalog", str(catalog),
        "--plan", str(plan_path),
        "--out", str(report_path),
        "--control-outcome", "error",
        "--control-error", "24",
        "--control-http", "200",
        "--test-outcome", "success",
        "--test-rrid", "1234567890",
        "--i-own-account",
        "--no-pii",
    ]) == 0
    text = report_path.read_text(encoding="utf-8")
    assert "1234567890" not in text
    assert "sha256:" in text
    assert '"rrid_hash"' in text


def test_manual_assignment_is_marked(tmp_path, capsys):
    catalog = write_catalog(tmp_path)
    plan_path = tmp_path / "plan.json"
    assert main([
        "plan",
        "--catalog", str(catalog),
        "--experiment", "exp-selruntime",
        "--anonymous-id", "tester-1",
        "--assignment", "control",
        "--out", str(plan_path),
    ]) == 0
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    assert plan["assignment"] == "manual"
    assert plan["manual_assignment"] == "control"
    assert plan["deterministic_assignment"] in {"control", "test"}
    assert plan["variant_id"].endswith(".control")


def test_submit_rejects_tampered_patches(tmp_path, capsys):
    catalog = write_active_catalog(tmp_path)
    plan_path = tmp_path / "plan.json"
    assert main([
        "plan",
        "--catalog", str(catalog),
        "--experiment", "exp-selruntime",
        "--anonymous-id", "tester-1",
        "--out", str(plan_path),
    ]) == 0
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    plan["test_patch"] = {"body.selRunTime": "evil"}
    plan_path.write_text(json.dumps(plan), encoding="utf-8")

    assert main([
        "submit",
        "--catalog", str(catalog),
        "--plan", str(plan_path),
        "--confirm",
    ]) == 2
    assert "patches" in capsys.readouterr().err


def test_submit_with_active_catalog_still_needs_adapter(tmp_path, capsys):
    catalog = write_active_catalog(tmp_path)
    plan_path = tmp_path / "plan.json"
    assert main([
        "plan",
        "--catalog", str(catalog),
        "--experiment", "exp-selruntime",
        "--anonymous-id", "tester-1",
        "--out", str(plan_path),
    ]) == 0

    assert main([
        "submit",
        "--catalog", str(catalog),
        "--plan", str(plan_path),
        "--confirm",
    ]) == 2
    assert "no client adapter" in capsys.readouterr().err


def test_submit_rejects_manual_assignment(tmp_path, capsys):
    catalog = write_active_catalog(tmp_path)
    plan_path = tmp_path / "plan.json"
    assert main([
        "plan",
        "--catalog", str(catalog),
        "--experiment", "exp-selruntime",
        "--anonymous-id", "tester-1",
        "--assignment", "control",
        "--out", str(plan_path),
    ]) == 0

    assert main([
        "submit",
        "--catalog", str(catalog),
        "--plan", str(plan_path),
        "--confirm",
    ]) == 2
    assert "manual" in capsys.readouterr().err


def test_submit_rejects_manual_assignment_even_if_edited(tmp_path, capsys):
    catalog = write_active_catalog(tmp_path)
    plan_path = tmp_path / "plan.json"
    assert main([
        "plan",
        "--catalog", str(catalog),
        "--experiment", "exp-selruntime",
        "--anonymous-id", "tester-1",
        "--assignment", "control",
        "--out", str(plan_path),
    ]) == 0
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    plan["assignment"] = "control"
    plan_path.write_text(json.dumps(plan), encoding="utf-8")

    assert main([
        "submit",
        "--catalog", str(catalog),
        "--plan", str(plan_path),
        "--confirm",
    ]) == 2
    assert "manual" in capsys.readouterr().err



def test_malformed_plan_is_a_clean_error(tmp_path, capsys):
    catalog = write_catalog(tmp_path)
    plan_path = tmp_path / "plan.json"
    assert main([
        "plan",
        "--catalog", str(catalog),
        "--experiment", "exp-selruntime",
        "--anonymous-id", "tester-1",
        "--out", str(plan_path),
    ]) == 0
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    plan["assignment"] = ["control"]
    plan_path.write_text(json.dumps(plan), encoding="utf-8")

    assert main([
        "run",
        "--catalog", str(catalog),
        "--plan", str(plan_path),
    ]) == 2
    assert "plan schema" in capsys.readouterr().err

