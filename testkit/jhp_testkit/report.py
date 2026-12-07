"""Report validation and safe local writing."""

from __future__ import annotations

import json
import os
import re
import tempfile
from datetime import datetime
from importlib.resources import files
from pathlib import Path
from typing import Any

from .experiment import CatalogError, ExperimentCatalog
from .redact import PHONE_RE, redact_report

REPORT_SCHEMA = "jhp.testkit.report/1"
VALID_ASSIGNMENT = {"control", "test"}
VALID_OUTCOME = {"success", "error", "unknown"}
VALID_PLATFORM = {"android", "ios", "other"}
VALID_SCHOOL_TIER = {"A", "B", "C", "unknown"}
VALID_MESSAGE_CLASS = {
    "app_parameter_24",
    "timeout",
    "network",
    "auth",
    "obs",
    "other",
}
EXPERIMENT_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{2,63}$")
HASH_RE = re.compile(r"^sha256:[0-9a-f]{16}$")
BUCKET_RE = re.compile(r"^[0-9]{1,6}(-[0-9]{1,6}|\+)?$")
RFC3339_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?(Z|[+-]\d{2}:\d{2})$"
)

REQUIRED_TOP = {
    "schema",
    "experiment_id",
    "variant_id",
    "experiment_hash",
    "assignment",
    "tester",
    "result",
    "consent",
    "created_at",
}
ALLOWED_TOP = set(REQUIRED_TOP)
ALLOWED_TESTER = {"anonymous_id", "platform", "school_tier"}
ALLOWED_RESULT = {
    "outcome",
    "error_code",
    "http_status",
    "rrid_hash",
    "duration_ms",
    "distance_bucket",
    "steps_bucket",
    "is_cheat",
    "policy",
    "message_class",
}
ALLOWED_CONSENT = {"own_account", "no_pii", "share_aggregate"}


class ReportError(ValueError):
    """Raised when a report is incomplete or the wrong shape."""


def _schema_path(name: str) -> Path | None:
    path = files("jhp_testkit.data").joinpath("schema").joinpath(name)
    return Path(str(path)) if path.is_file() else None


def _packaged_catalog() -> ExperimentCatalog:
    path = files("jhp_testkit.data").joinpath("experiments.json")
    if not path.is_file():
        raise CatalogError("packaged experiments.json is missing")
    return ExperimentCatalog.load(Path(str(path)))


def validate_against_schema(report: dict[str, Any], name: str = "report.schema.json") -> list[str]:
    """Validate against the packaged schema; fail closed if it is unavailable."""
    path = _schema_path(name)
    if path is None:
        return [f"schema {name} not found"]
    try:
        import jsonschema
    except ImportError:
        return ["jsonschema is required to validate reports"]
    try:
        schema = json.loads(path.read_text(encoding="utf-8"))
        validator = jsonschema.Draft202012Validator(schema)
        return [
            f"{'/'.join(str(part) for part in error.path)}: {error.message}"
            for error in sorted(validator.iter_errors(report), key=lambda e: list(e.path))
        ]
    except (OSError, ValueError, jsonschema.SchemaError) as exc:
        return [f"schema error: {exc}"]


def _bucket_error(value: Any) -> str | None:
    if not isinstance(value, str) or not BUCKET_RE.fullmatch(value):
        return "must look like 1000-2000 or 1000+"
    if "-" in value:
        low, high = (int(part) for part in value.split("-", 1))
        if low > high:
            return "range must be low-high"
    return None


def _created_at_error(value: Any) -> str | None:
    if not isinstance(value, str) or not RFC3339_RE.fullmatch(value):
        return "must be an RFC3339 timestamp with timezone"
    try:
        datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return "must be a valid RFC3339 timestamp"
    return None


def validate_report(
    report: dict[str, Any],
    catalog: ExperimentCatalog | None = None,
) -> list[str]:
    """Return a list of human-readable errors; empty means valid."""
    if not isinstance(report, dict):
        return ["report must be an object"]

    errors: list[str] = []
    for key in sorted(REQUIRED_TOP):
        if key not in report:
            errors.append(f"missing {key}")
    for key in sorted(set(report) - ALLOWED_TOP):
        errors.append(f"unexpected top-level key: {key}")

    if report.get("schema") != REPORT_SCHEMA:
        errors.append(f"schema must be {REPORT_SCHEMA!r}")

    experiment_id = report.get("experiment_id")
    if not isinstance(experiment_id, str) or not EXPERIMENT_ID_RE.fullmatch(experiment_id):
        errors.append("experiment_id must be a lowercase experiment id")
        experiment_id = ""

    assignment = report.get("assignment")
    if not isinstance(assignment, str) or assignment not in VALID_ASSIGNMENT:
        errors.append(f"assignment must be one of {sorted(VALID_ASSIGNMENT)}")
        assignment = ""

    variant_id = report.get("variant_id")
    if not isinstance(variant_id, str) or not experiment_id or not assignment:
        errors.append("variant_id must be a non-empty string")
    elif variant_id != f"{experiment_id}.{assignment}":
        errors.append("variant_id must be <experiment_id>.<assignment>")

    experiment_hash = report.get("experiment_hash")
    if not isinstance(experiment_hash, str) or not HASH_RE.fullmatch(experiment_hash):
        errors.append("experiment_hash must match sha256:<16 hex>")

    if catalog is None:
        try:
            catalog = _packaged_catalog()
        except CatalogError as exc:
            errors.append(str(exc))
            catalog = None
    if catalog is not None and experiment_id:
        try:
            experiment = catalog.get(experiment_id)
        except CatalogError as exc:
            errors.append(str(exc))
        else:
            if experiment.definition_hash() != experiment_hash:
                errors.append("experiment_hash does not match the catalog")

    tester = report.get("tester")
    if not isinstance(tester, dict):
        errors.append("tester must be an object")
    else:
        for key in sorted(set(tester) - ALLOWED_TESTER):
            errors.append(f"unexpected tester key: {key}")
        anonymous_id = tester.get("anonymous_id")
        if not isinstance(anonymous_id, str) or not HASH_RE.fullmatch(anonymous_id):
            errors.append("tester.anonymous_id must match sha256:<16 hex>")
        platform = tester.get("platform")
        if not isinstance(platform, str) or platform not in VALID_PLATFORM:
            errors.append(f"tester.platform must be one of {sorted(VALID_PLATFORM)}")
        school_tier = tester.get("school_tier")
        if not isinstance(school_tier, str) or school_tier not in VALID_SCHOOL_TIER:
            errors.append(f"tester.school_tier must be one of {sorted(VALID_SCHOOL_TIER)}")

    result = report.get("result")
    if not isinstance(result, dict):
        errors.append("result must be an object")
    else:
        for key in sorted(set(result) - ALLOWED_RESULT):
            errors.append(f"unexpected result key: {key}")
        outcome = result.get("outcome")
        if not isinstance(outcome, str) or outcome not in VALID_OUTCOME:
            errors.append(f"result.outcome must be one of {sorted(VALID_OUTCOME)}")

        for key in ("error_code", "is_cheat", "policy"):
            value = result.get(key)
            if value is not None and (isinstance(value, bool) or not isinstance(value, int)):
                errors.append(f"result.{key} must be an integer")
            elif key == "error_code" and value is not None and not 0 <= value <= 999_999:
                errors.append("result.error_code must be between 0 and 999999")
            elif key in ("is_cheat", "policy") and value is not None and value not in (0, 1):
                errors.append(f"result.{key} must be 0 or 1")

        http_status = result.get("http_status")
        if http_status is not None and (
            isinstance(http_status, bool)
            or not isinstance(http_status, int)
            or not 100 <= http_status <= 599
        ):
            errors.append("result.http_status must be 100..599")

        rrid_hash = result.get("rrid_hash")
        if rrid_hash is not None and (
            not isinstance(rrid_hash, str) or not HASH_RE.fullmatch(rrid_hash)
        ):
            errors.append("result.rrid_hash must match sha256:<16 hex>")

        duration = result.get("duration_ms")
        if duration is not None and (
            isinstance(duration, bool)
            or not isinstance(duration, int)
            or not 0 <= duration <= 86_400_000
        ):
            errors.append("result.duration_ms must be between 0 and 86400000")

        bucket_digits = []
        for key in ("distance_bucket", "steps_bucket"):
            value = result.get(key)
            if value is not None:
                problem = _bucket_error(value)
                if problem:
                    errors.append(f"result.{key} {problem}")
                elif isinstance(value, str):
                    digits = "".join(ch for ch in value if ch.isdigit())
                    bucket_digits.append(digits)
                    if PHONE_RE.search(digits):
                        errors.append(f"result.{key} looks like a phone number")
        combined = "".join(bucket_digits)
        if len(combined) >= 11 and PHONE_RE.search(combined):
            errors.append("result buckets combine into a phone-like number")

        message_class = result.get("message_class")
        if message_class is not None and (
            not isinstance(message_class, str) or message_class not in VALID_MESSAGE_CLASS
        ):
            errors.append("result.message_class is not a known class")

    consent = report.get("consent")
    if not isinstance(consent, dict):
        errors.append("consent must be an object")
    else:
        for key in sorted(set(consent) - ALLOWED_CONSENT):
            errors.append(f"unexpected consent key: {key}")
        for key in ("own_account", "no_pii"):
            if consent.get(key) is not True:
                errors.append(f"consent.{key} must be true")
        if not isinstance(consent.get("share_aggregate"), bool):
            errors.append("consent.share_aggregate must be a boolean")

    problem = _created_at_error(report.get("created_at"))
    if problem:
        errors.append(f"created_at {problem}")

    return errors


def write_report(
    path: str | Path,
    report: dict[str, Any],
    catalog: ExperimentCatalog | None = None,
) -> dict[str, Any]:
    """Redact, validate, and atomically write a report."""
    if catalog is None:
        catalog = _packaged_catalog()
    safe = redact_report(report)
    errors = validate_report(safe, catalog=catalog)
    if errors:
        raise ReportError("; ".join(errors))
    errors = validate_against_schema(safe)
    if errors:
        raise ReportError("schema: " + "; ".join(errors))

    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(dir=out.parent, prefix=out.name, suffix=".tmp")
    os.close(fd)
    temp_path = Path(temp_name)
    try:
        temp_path.write_text(
            json.dumps(safe, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        os.replace(temp_path, out)
    except OSError:
        temp_path.unlink(missing_ok=True)
        raise
    return safe
