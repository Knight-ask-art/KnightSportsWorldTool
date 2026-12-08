"""Command-line interface for the self-contained testkit core."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from importlib.resources import files
from pathlib import Path
from typing import Any

from packaging.version import InvalidVersion, Version

from . import CHANNEL, __version__
from .adapter import AdapterError, load_adapter
from .aggregate import AggregateError, aggregate_reports
from .assignment import anonymous_hash, assignment_for
from .experiment import CatalogError, Experiment, ExperimentCatalog
from .identity import (
    Identity,
    IdentityError,
    IdentityNotFound,
    identity_path,
    validate_anonymous_id,
)
from .ledger import DEFAULT_LEDGER, Ledger, LedgerError
from .patch import PatchError
from .redact import PiiError, hash_value, message_class
from .report import ReportError, validate_against_schema, write_report

PLAN_SCHEMA = "jhp.testkit.plan/1"
REPORT_SCHEMA = "jhp.testkit.report/1"
PLAN_KEYS = {
    "schema",
    "experiment_id",
    "variant_id",
    "experiment_hash",
    "assignment",
    "deterministic_assignment",
    "manual_assignment",
    "anonymous_id_hash",
    "seed",
    "route_hash",
    "control_patch",
    "test_patch",
    "constraints",
    "created_at",
}


def _now() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def _resolve_catalog(value: str | None) -> Path:
    if value is None:
        packaged = files("jhp_testkit.data").joinpath("experiments.json")
        if not packaged.is_file():
            raise CatalogError("packaged experiments.json is missing")
        return Path(str(packaged))
    return Path(value)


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


def _resolve_anonymous_id(
    args: argparse.Namespace, *, create: bool
) -> tuple[str, str | None]:
    """Return ``(anonymous_id, salt)``.

    Omitting ``--anonymous-id`` uses the persistent local identity (random id
    plus per-install salt).  Passing ``--anonymous-id`` keeps the legacy
    unsalted hash unless ``--identity`` is also given.  Only ``plan`` may
    create the identity file; ``report`` must use an existing one.
    """
    if args.anonymous_id is not None:
        validate_anonymous_id(args.anonymous_id)
        if args.identity is None:
            return args.anonymous_id, None
    identity = Identity.resolve(
        args.identity,
        anonymous_id=args.anonymous_id,
        create=create,
    )
    return identity.anonymous_id, identity.salt


def _check_min_sdk(experiment: Experiment) -> None:
    try:
        current = Version(__version__)
    except InvalidVersion as exc:
        raise CatalogError(f"invalid testkit version: {__version__!r}") from exc
    try:
        required = Version(experiment.min_sdk)
    except InvalidVersion as exc:
        raise CatalogError(
            f"experiment {experiment.id} has invalid min_sdk: {experiment.min_sdk!r}"
        ) from exc
    if current < required:
        raise CatalogError(
            f"testkit {__version__} is older than {experiment.id} min_sdk {experiment.min_sdk}"
        )


def _validate_plan(
    plan: dict[str, Any],
    catalog: ExperimentCatalog,
    *,
    require_active: bool,
) -> tuple[Any, str]:
    experiment = catalog.get(plan.get("experiment_id", ""))
    _check_min_sdk(experiment)
    if experiment.status == "retired":
        raise CatalogError(f"experiment {experiment.id} is retired")
    if require_active and experiment.status != "active":
        raise CatalogError(f"experiment {experiment.id} is not active")

    deterministic = plan.get("deterministic_assignment")
    manual = plan.get("manual_assignment")
    assignment = plan.get("assignment")
    if deterministic not in {"control", "test"}:
        raise CatalogError("deterministic_assignment must be control or test")
    if manual not in {None, "control", "test"}:
        raise CatalogError("manual_assignment must be control, test or null")

    if manual is not None:
        if assignment != "manual":
            raise CatalogError("manual plan must use assignment=manual")
        arm = manual
    else:
        if assignment != deterministic:
            raise CatalogError("assignment must match deterministic_assignment")
        arm = deterministic

    if plan.get("variant_id") != f"{experiment.id}.{arm}":
        raise CatalogError("variant_id must be <experiment_id>.<arm>")
    if plan.get("experiment_hash") != experiment.definition_hash():
        raise CatalogError("experiment_hash does not match the catalog")
    if plan.get("control_patch") != experiment.control:
        raise CatalogError("control_patch does not match the catalog")
    if plan.get("test_patch") != experiment.test:
        raise CatalogError("test_patch does not match the catalog")

    expected_constraints = {
        "max_submits": experiment.max_submits,
        "cooldown_s": experiment.cooldown_s,
        "daily_cap": experiment.daily_cap,
        "requires_official_control": experiment.requires_official_control,
    }
    if plan.get("constraints") != expected_constraints:
        raise CatalogError("plan constraints do not match the catalog")

    return experiment, arm


def _normalize_plan(plan: dict[str, Any]) -> dict[str, Any]:
    return {key: plan[key] for key in PLAN_KEYS if key in plan}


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
    identity_file = identity_path(args.identity).resolve()
    print(f"jhp-testkit {__version__} (channel {CHANNEL})")
    print(f"python {sys.version.split()[0]}")
    print(f"catalog {_resolve_catalog(args.catalog)}")
    print(f"experiments {len(catalog.experiments)}")
    print(f"submission_enabled {str(catalog.submission_enabled).lower()}")
    if not identity_file.exists():
        print(f"identity {identity_file} (not created)")
    else:
        try:
            identity = Identity.load(identity_file)
        except IdentityError as exc:
            print(f"identity {identity_file} (invalid)")
            print(f"identity_error {exc}")
        else:
            identity_hash = anonymous_hash(identity.anonymous_id, salt=identity.salt)
            print(f"identity {identity_file} (present)")
            print(f"identity_hash {identity_hash}")
    print("adapter null (dry-run only)")
    return 0


def cmd_experiments(args: argparse.Namespace) -> int:
    catalog = _load_catalog(args)
    print(f"submission_enabled={str(catalog.submission_enabled).lower()}")
    for experiment in catalog.experiments:
        print(f"{experiment.id:24} {experiment.status:8} {experiment.risk:6} {experiment.title}")
    return 0


def cmd_plan(args: argparse.Namespace) -> int:
    if args.anonymous_id is not None:
        validate_anonymous_id(args.anonymous_id)
    catalog = _load_catalog(args)
    experiment = catalog.get(args.experiment)
    _check_min_sdk(experiment)
    if experiment.status == "retired":
        raise CatalogError(f"experiment {experiment.id} is retired")

    anonymous_id, salt = _resolve_anonymous_id(args, create=True)
    deterministic = assignment_for(anonymous_id, experiment.id, salt=salt)
    manual = args.assignment
    arm = manual or deterministic
    assignment = "manual" if manual else deterministic
    plan = {
        "schema": PLAN_SCHEMA,
        "experiment_id": experiment.id,
        "variant_id": f"{experiment.id}.{arm}",
        "experiment_hash": experiment.definition_hash(),
        "assignment": assignment,
        "deterministic_assignment": deterministic,
        "manual_assignment": manual,
        "anonymous_id_hash": anonymous_hash(anonymous_id, salt=salt),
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
    catalog = _load_catalog(args)
    plan = _load_plan(args.plan)
    _validate_plan(plan, catalog, require_active=False)
    adapter = load_adapter(args.adapter)
    result = adapter.dry_run(_normalize_plan(plan))
    _print_json(result)
    return 0


def cmd_submit(args: argparse.Namespace) -> int:
    catalog = _load_catalog(args)
    if not catalog.submission_enabled:
        raise AdapterError("submission is disabled in the catalog")
    plan = _load_plan(args.plan)
    experiment, arm = _validate_plan(plan, catalog, require_active=True)
    if plan.get("assignment") == "manual" or plan.get("manual_assignment") is not None:
        raise AdapterError("manual assignment is analysis-only; re-plan with random assignment")
    if not args.confirm:
        raise AdapterError("submit requires --confirm")

    with Ledger.locked(args.ledger) as ledger:
        ledger.check(experiment, plan["anonymous_id_hash"])
        ledger.ensure_writable()

        adapter = load_adapter(args.adapter)
        result = adapter.submit(_normalize_plan(plan), confirm=True)
        if not isinstance(result, dict) or result.get("submitted") is not True:
            raise AdapterError("adapter did not confirm a submission")
        outcome = result.get("outcome", "submitted")
        try:
            ledger.record(experiment, plan["anonymous_id_hash"], arm, outcome=str(outcome))
        except OSError as exc:
            raise LedgerError(
                "submission succeeded but the ledger could not be written; "
                "do not retry blindly"
            ) from exc
    _print_json(result)
    return 0


def cmd_report(args: argparse.Namespace) -> int:
    catalog = _load_catalog(args)
    plan = _load_plan(args.plan)
    _validate_plan(plan, catalog, require_active=True)
    if plan.get("assignment") == "manual" or plan.get("manual_assignment") is not None:
        raise ValueError("manual assignment is analysis-only; use a random plan for reports")
    if not args.i_own_account or not args.no_pii:
        raise ValueError("report requires --i-own-account and --no-pii")

    try:
        anonymous_id, salt = _resolve_anonymous_id(args, create=False)
    except IdentityNotFound as exc:
        raise IdentityNotFound(
            f"{exc}; report needs the identity file that created the plan"
        ) from exc
    expected_hash = anonymous_hash(anonymous_id, salt=salt)
    if plan.get("anonymous_id_hash") != expected_hash:
        raise ValueError(
            "anonymous_id does not match the plan; use the same --anonymous-id "
            "and --identity that created it (legacy plans use --anonymous-id only)"
        )
    expected_deterministic = assignment_for(
        anonymous_id, plan["experiment_id"], salt=salt
    )
    if plan.get("deterministic_assignment") != expected_deterministic:
        raise ValueError("deterministic_assignment does not match the anonymous id")
    if plan.get("assignment") != expected_deterministic:
        raise ValueError("assignment does not match the anonymous id")

    result = _without_none({
        "outcome": args.outcome,
        "error_code": args.error_code,
        "http_status": args.http_status,
        "rrid_hash": hash_value(args.rrid) if args.rrid else None,
        "duration_ms": args.duration_ms,
        "distance_bucket": args.distance_bucket,
        "steps_bucket": args.steps_bucket,
        "is_cheat": args.is_cheat,
        "policy": args.policy,
        "message_class": message_class(args.message) if args.message else None,
    })
    report = {
        "schema": REPORT_SCHEMA,
        "experiment_id": plan["experiment_id"],
        "variant_id": plan["variant_id"],
        "experiment_hash": plan["experiment_hash"],
        "assignment": plan["assignment"],
        "tester": {
            "anonymous_id": expected_hash,
            "platform": args.platform,
            "school_tier": args.school_tier,
        },
        "result": result,
        "consent": {
            "own_account": True,
            "no_pii": True,
            "share_aggregate": bool(args.share_aggregate),
        },
        "created_at": _now(),
    }
    safe = write_report(args.out, report, catalog=catalog)
    print(f"wrote {args.out}")
    print(json.dumps(safe, ensure_ascii=False, indent=2))
    return 0


def cmd_aggregate(args: argparse.Namespace) -> int:
    catalog = _load_catalog(args)
    summary = aggregate_reports(
        args.reports,
        catalog=catalog,
        exclude=args.out,
    )
    if args.out:
        _write_json(args.out, summary)
        print(f"wrote {args.out}")
    else:
        _print_json(summary)
    return 0


def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--catalog",
        default=None,
        help="experiment catalog (default: packaged jhp_testkit/data/experiments.json)",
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
    doctor.add_argument(
        "--identity",
        default=None,
        help="identity file (default: ~/.jhp-testkit/identity.json)",
    )
    doctor.set_defaults(func=cmd_doctor)

    experiments = sub.add_parser("experiments", parents=[common], help="list experiments")
    experiments.set_defaults(func=cmd_experiments)

    plan = sub.add_parser("plan", parents=[common], help="create a single-variable plan")
    plan.add_argument("--experiment", required=True)
    plan.add_argument(
        "--anonymous-id",
        default=None,
        help="optional legacy tester id; omit to use the local identity",
    )
    plan.add_argument(
        "--identity",
        default=None,
        help="identity file (default: ~/.jhp-testkit/identity.json)",
    )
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
    submit.add_argument(
        "--ledger",
        default=None,
        help=f"local submission ledger (default: {DEFAULT_LEDGER})",
    )
    submit.set_defaults(func=cmd_submit)

    report = sub.add_parser("report", parents=[common], help="write a single-arm report")
    report.add_argument("--plan", required=True)
    report.add_argument("--out", required=True)
    report.add_argument(
        "--anonymous-id",
        default=None,
        help="the same tester id used to plan; omit to use the local identity",
    )
    report.add_argument(
        "--identity",
        default=None,
        help="identity file used to plan (default: ~/.jhp-testkit/identity.json)",
    )
    report.add_argument("--outcome", choices=["success", "error", "unknown"], required=True)
    report.add_argument("--error-code", type=int, default=None)
    report.add_argument("--http-status", type=int, default=None)
    report.add_argument("--rrid", default=None)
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

    aggregate = sub.add_parser(
        "aggregate",
        parents=[common],
        help="summarize redacted reports without tester hashes",
    )
    aggregate.add_argument(
        "--reports",
        nargs="+",
        required=True,
        help="report JSON files or directories",
    )
    aggregate.add_argument("--out", default=None)
    aggregate.set_defaults(func=cmd_aggregate)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except (
        AdapterError,
        AggregateError,
        CatalogError,
        IdentityError,
        LedgerError,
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
