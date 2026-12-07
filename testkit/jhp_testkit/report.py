"""Report validation and safe local writing."""

from __future__ import annotations

import json
import re
from importlib.resources import files
from pathlib import Path
from typing import Any

from .redact import redact_report

REPORT_SCHEMA = "jhp.testkit.report/1"
VALID_ASSIGNMENT = {"control", "test", "manual"}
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
HASH_RE = re.compile(r"^sha256:[0-9a-f]{16}$")
BUCKET_RE = re.compile(r"^[0-9]+(-[0-9]+|\+)?$")
REQUIRED_TOP = {
    "schema",
    "experiment_id",
    "variant_id",
    "assignment",
    "tester",
    "control",
    "test",
    "consent",
    "created_at",
}


class ReportError(ValueError):
    """Raised when a report is incomplete or the wrong shape."""


def _schema_path(name: str) -> Path | None:
    path = files("jhp_testkit.data").joinpath("schema").joinpath(name)
    return Path(str(path)) if path.is_file() else None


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


def validate_report(report: dict[str, Any]) -> list[str]:
    """Return a list of human-readable errors; empty means valid."""
    if not isinstance(report, dict):
        return ["report must be an object"]

    errors: list[str] = []
    for key in sorted(REQUIRED_TOP):
        if key not in report:
            errors.append(f"missing {key}")

    if report.get("schema") != REPORT_SCHEMA:
        errors.append(f"schema must be {REPORT_SCHEMA!r}")

    if not isinstance(report.get("experiment_id"), str) or not report.get("experiment_id"):
        errors.append("experiment_id must be a non-empty string")
    if not isinstance(report.get("variant_id"), str) or not report.get("variant_id"):
        errors.append("variant_id must be a non-empty string")
    assignment = report.get("assignment")
    if not isinstance(assignment, str) or assignment not in VALID_ASSIGNMENT:
        errors.append(f"assignment must be one of {sorted(VALID_ASSIGNMENT)}")

    tester = report.get("tester")
    if not isinstance(tester, dict):
        errors.append("tester must be an object")
    else:
        anonymous_id = tester.get("anonymous_id")
        if not isinstance(anonymous_id, str) or not HASH_RE.match(anonymous_id):
            errors.append("tester.anonymous_id must match sha256:<16 hex>")
        platform = tester.get("platform")
        if not isinstance(platform, str) or platform not in VALID_PLATFORM:
            errors.append(f"tester.platform must be one of {sorted(VALID_PLATFORM)}")
        school_tier = tester.get("school_tier")
        if not isinstance(school_tier, str) or school_tier not in VALID_SCHOOL_TIER:
            errors.append(f"tester.school_tier must be one of {sorted(VALID_SCHOOL_TIER)}")

    for part in ("control", "test"):
        result = report.get(part)
        if not isinstance(result, dict):
            errors.append(f"{part} must be an object")
            continue
        outcome = result.get("outcome")
        if not isinstance(outcome, str) or outcome not in VALID_OUTCOME:
            errors.append(f"{part}.outcome must be one of {sorted(VALID_OUTCOME)}")

        for key in ("error_code", "is_cheat", "policy"):
            value = result.get(key)
            if value is not None and (isinstance(value, bool) or not isinstance(value, int)):
                errors.append(f"{part}.{key} must be an integer")
            elif key == "error_code" and value is not None and not 0 <= value <= 999_999:
                errors.append(f"{part}.error_code must be between 0 and 999999")
            elif key in ("is_cheat", "policy") and value is not None and value not in (0, 1):
                errors.append(f"{part}.{key} must be 0 or 1")

        http_status = result.get("http_status")
        if http_status is not None and (
            isinstance(http_status, bool)
            or not isinstance(http_status, int)
            or not 100 <= http_status <= 599
        ):
            errors.append(f"{part}.http_status must be 100..599")

        rrid_hash = result.get("rrid_hash")
        if rrid_hash is not None and (
            not isinstance(rrid_hash, str) or not HASH_RE.match(rrid_hash)
        ):
            errors.append(f"{part}.rrid_hash must match sha256:<16 hex>")

        duration = result.get("duration_ms")
        if duration is not None and (
            isinstance(duration, bool) or not isinstance(duration, int) or duration < 0
        ):
            errors.append(f"{part}.duration_ms must be a non-negative integer")

        for key in ("distance_bucket", "steps_bucket"):
            value = result.get(key)
            if value is not None and (
                not isinstance(value, str) or not BUCKET_RE.match(value)
            ):
                errors.append(f"{part}.{key} must look like 1000-2000 or 1000+")

        message_class = result.get("message_class")
        if message_class is not None and (
            not isinstance(message_class, str) or message_class not in VALID_MESSAGE_CLASS
        ):
            errors.append(f"{part}.message_class is not a known class")

    consent = report.get("consent")
    if not isinstance(consent, dict):
        errors.append("consent must be an object")
    else:
        for key in ("own_account", "no_pii"):
            if consent.get(key) is not True:
                errors.append(f"consent.{key} must be true")
        if not isinstance(consent.get("share_aggregate"), bool):
            errors.append("consent.share_aggregate must be a boolean")

    if not isinstance(report.get("created_at"), str) or not report.get("created_at"):
        errors.append("created_at must be a non-empty string")

    return errors


def write_report(path: str | Path, report: dict[str, Any]) -> dict[str, Any]:
    """Redact, validate, and write a report atomically enough for local use."""
    safe = redact_report(report)
    errors = validate_report(safe)
    if errors:
        raise ReportError("; ".join(errors))
    errors = validate_against_schema(safe)
    if errors:
        raise ReportError("schema: " + "; ".join(errors))

    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(safe, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return safe
