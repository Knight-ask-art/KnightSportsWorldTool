"""Command-line interface for the self-contained testkit core."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from importlib.resources import files
from pathlib import Path
from typing import Any

from . import CHANNEL, __version__
from .adapter import AdapterError, load_adapter
from .assignment import anonymous_hash, assignment_for
from .experiment import CatalogError, ExperimentCatalog
from .patch import PatchError
from .redact import PiiError, hash_value, message_class
from .report import ReportError, validate_against_schema, write_report

DEFAULT_CATALOG = "experiments.json"
PLAN_SCHEMA = "jhp.testkit.plan/1"
REPORT_SCHEMA = "jhp.testkit.report/1"


def _now() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def _resolve_catalog(value: str) -> Path:
    path = Path(value)
    if path.exists():
        return path
    if value == DEFAULT_CATALOG:
        packaged = files("jhp_testkit.data").joinpath("experiments.json")
        if packaged.is_file():
            return Path(str(packaged))
    return path


def _load_catalog(args: argparse.Namespace) -> ExperimentCatalog:
    return ExperimentCatalog.load(_resolve_catalog(args.catalog))


def _load_plan(path: str | Path) -> dict[str, Any]:
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except OSError as exc:
        raise ValueError(f"cannot read plan {path}: {exc}") from exc
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"cannot parse plan {path}: {exc}") from exc
    if not isinstance(raw, dict) or raw.get("schema") != PLAN_SCHEMA:
        raise ValueError(f"plan schema must be {PLAN_SCHEMA!r}")
    errors = validate_against_schema(raw, "plan.schema.json")
    if errors:
        raise ValueError("plan schema: " + "; ".join(errors))
    return raw


def _write_json(path: str | Path, value: dict[str, Any]) -> None:
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _print_json(value: dict[str, Any]) -> None:
    print(json.dumps(value, ensure_ascii=False, indent=2))


def _without_none(value: dict[str, Any]) -> dict[str, Any]:
    return {key: item for key, item in value.items() if item is not None}


def cmd_doctor(args: argparse.Namespace) -> int:
    catalog = _load_catalog(args)
    print(f"jhp-testkit {__version__} (channel {CHANNEL})")
    print(f"python {sys.version.split()[0]}")
    print(f"catalog {_resolve_catalog(args.catalog)}")
    print(f"experiments {len(catalog.experiments)}")
    print(f"submission_enabled {str(catalog.submission_enabled).lower()}")
    print("adapter null (dry-run only)")
    return 0


def cmd_experiments(args: argparse.Namespace) -> int:
    catalog = _load_catalog(args)
    print(f"submission_enabled={str(catalog.submission_enabled).lower()}")
    for experiment in catalog.experiments:
        print(f"{experiment.id:24} {experiment.status:8} {experiment.risk:6} {experiment.title}")
    return 0


def cmd_plan(args: argparse.Namespace) -> int:
    catalog = _load_catalog(args)
    experiment = catalog.get(args.experiment)
    if experiment.status == "retired":
        raise CatalogError(f"experiment {experiment.id} is retired")

    deterministic = assignment_for(args.anonymous_id, experiment.id)
    manual = args.assignment
    arm = manual or deterministic
    assignment = "manual" if manual else deterministic
    plan = {
        "schema": PLAN_SCHEMA,
        "experiment_id": experiment.id,
        "variant_id": f"{experiment.id}.{arm}",
        "assignment": assignment,
        "deterministic_assignment": deterministic,
        "manual_assignment": manual,
        "anonymous_id_hash": anonymous_hash(args.anonymous_id),
        "seed": args.seed,
        "route_hash": args.route_hash,
        "control_patch": experiment.control,
        "test_patch": experiment.test,
        "constraints": {
            "max_submits": experiment.max_submits,
            "cooldown_s": experiment.cooldown_s,
            "daily_cap": experiment.daily_cap,
            "requires_official_control": experiment.requires_official_control,
        },
        "created_at": _now(),
    }
    if args.out:
        _write_json(args.out, plan)
        print(f"wrote {args.out}")
    else:
        _print_json(plan)
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    plan = _load_plan(args.plan)
    adapter = load_adapter(args.adapter)
    result = adapter.dry_run(plan)
    _print_json(result)
    return 0


def cmd_submit(args: argparse.Namespace) -> int:
    plan = _load_plan(args.plan)
    catalog = _load_catalog(args)
    experiment = catalog.get(plan.get("experiment_id", ""))
    if not catalog.submission_enabled:
        raise AdapterError("submission is disabled in the catalog")
    if experiment.status != "active":
        raise AdapterError(f"experiment {experiment.id} is not active")
    if (
        plan.get("assignment") == "manual"
        or plan.get("manual_assignment") is not None
        or plan.get("assignment") != plan.get("deterministic_assignment")
    ):
        raise AdapterError("manual assignment is analysis-only; re-plan with random assignment")
    if plan.get("control_patch") != experiment.control or plan.get("test_patch") != experiment.test:
        raise AdapterError("plan patches do not match the experiment catalog")
    if not args.confirm:
        raise AdapterError("submit requires --confirm")
    adapter = load_adapter(args.adapter)
    result = adapter.submit(plan, confirm=True)
    _print_json(result)
    return 0


def cmd_report(args: argparse.Namespace) -> int:
    plan = _load_plan(args.plan)
    if not args.i_own_account or not args.no_pii:
        raise ValueError("report requires --i-own-account and --no-pii")

    control = _without_none({
        "outcome": args.control_outcome,
        "error_code": args.control_error,
        "http_status": args.control_http,
    })
    test = _without_none({
        "outcome": args.test_outcome,
        "error_code": args.test_error,
        "http_status": args.test_http,
        "rrid_hash": hash_value(args.test_rrid) if args.test_rrid else None,
        "duration_ms": args.duration_ms,
        "distance_bucket": args.distance_bucket,
        "steps_bucket": args.steps_bucket,
        "is_cheat": args.is_cheat,
        "policy": args.policy,
        "message_class": message_class(args.message) if args.message else None,
    })
    report = {
        "schema": REPORT_SCHEMA,
        "experiment_id": plan.get("experiment_id"),
        "variant_id": plan.get("variant_id"),
        "assignment": plan.get("assignment"),
        "tester": {
            "anonymous_id": plan.get("anonymous_id_hash"),
            "platform": args.platform,
            "school_tier": args.school_tier,
        },
        "control": control,
        "test": test,
        "consent": {
            "own_account": True,
            "no_pii": True,
            "share_aggregate": bool(args.share_aggregate),
        },
        "created_at": _now(),
    }
    safe = write_report(args.out, report)
    print(f"wrote {args.out}")
    print(json.dumps(safe, ensure_ascii=False, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--catalog",
        default=DEFAULT_CATALOG,
        help=f"experiment catalog (default: {DEFAULT_CATALOG})",
    )

    parser = argparse.ArgumentParser(
        prog="jhp-testkit",
        description="Self-contained experiment harness. Dry-run only by default.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__} ({CHANNEL})",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    doctor = sub.add_parser("doctor", parents=[common], help="show local status")
    doctor.set_defaults(func=cmd_doctor)

    experiments = sub.add_parser("experiments", parents=[common], help="list experiments")
    experiments.set_defaults(func=cmd_experiments)

    plan = sub.add_parser("plan", parents=[common], help="create a single-variable plan")
    plan.add_argument("--experiment", required=True)
    plan.add_argument("--anonymous-id", required=True, help="local-only tester id")
    plan.add_argument("--assignment", choices=["control", "test"], default=None)
    plan.add_argument("--seed", type=int, default=0)
    plan.add_argument("--route-hash", default=None)
    plan.add_argument("--out", default=None)
    plan.set_defaults(func=cmd_plan)

    run = sub.add_parser("run", parents=[common], help="dry-run a plan")
    run.add_argument("--plan", required=True)
    run.add_argument("--adapter", default="null")
    run.set_defaults(func=cmd_run)

    submit = sub.add_parser("submit", parents=[common], help="submit via a configured adapter")
    submit.add_argument("--plan", required=True)
    submit.add_argument("--confirm", action="store_true")
    submit.add_argument("--adapter", default="null")
    submit.set_defaults(func=cmd_submit)

    report = sub.add_parser("report", parents=[common], help="write a redacted report")
    report.add_argument("--plan", required=True)
    report.add_argument("--out", required=True)
    report.add_argument("--control-outcome", choices=["success", "error", "unknown"], required=True)
    report.add_argument("--test-outcome", choices=["success", "error", "unknown"], required=True)
    report.add_argument("--control-error", type=int, default=None)
    report.add_argument("--test-error", type=int, default=None)
    report.add_argument("--control-http", type=int, default=None)
    report.add_argument("--test-http", type=int, default=None)
    report.add_argument("--test-rrid", default=None)
    report.add_argument("--duration-ms", type=int, default=None)
    report.add_argument("--distance-bucket", default=None)
    report.add_argument("--steps-bucket", default=None)
    report.add_argument("--is-cheat", type=int, default=None)
    report.add_argument("--policy", type=int, default=None)
    report.add_argument("--message", default=None, help="mapped to a class; raw text is dropped")
    report.add_argument("--platform", default="android", choices=["android", "ios", "other"])
    report.add_argument("--school-tier", default="unknown", choices=["A", "B", "C", "unknown"])
    report.add_argument("--share-aggregate", action="store_true")
    report.add_argument("--i-own-account", action="store_true")
    report.add_argument("--no-pii", action="store_true")
    report.set_defaults(func=cmd_report)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except (
        AdapterError,
        CatalogError,
        PatchError,
        PiiError,
        ReportError,
        TypeError,
        ValueError,
        OSError,
    ) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
