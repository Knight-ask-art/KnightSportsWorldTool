"""Aggregate redacted reports into a public, non-identifying summary."""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from collections.abc import Iterable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .redact import PiiError, redact_report
from .report import validate_against_schema

AGGREGATE_SCHEMA = "jhp.testkit.aggregate/1"


class AggregateError(ValueError):
    """Raised when report input is missing or unreadable as a set."""


def _now() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def _files(inputs: Iterable[str | Path]) -> list[Path]:
    files: list[Path] = []
    for value in inputs:
        path = Path(value).expanduser()
        if path.is_dir():
            files.extend(
                sorted(item for item in path.rglob("*.json") if item.is_file())
            )
        elif path.is_file():
            files.append(path)
        else:
            raise AggregateError(f"report path not found: {path}")
    if not files:
        raise AggregateError("no report files found")
    return files


def _count(values: Iterable[Any]) -> dict[str, int]:
    return {str(value): count for value, count in sorted(Counter(values).items())}


def _result_values(reports: Iterable[dict[str, Any]], key: str) -> Iterable[Any]:
    for report in reports:
        result = report.get("result")
        if isinstance(result, dict) and key in result:
            yield result[key]


def _summarize(reports: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "total": len(reports),
        "by_variant": _count(report["variant_id"] for report in reports),
        "by_assignment": _count(report["assignment"] for report in reports),
        "outcomes": _count(report["result"]["outcome"] for report in reports),
        "error_codes": _count(_result_values(reports, "error_code")),
        "http_status": _count(_result_values(reports, "http_status")),
        "message_class": _count(_result_values(reports, "message_class")),
        "policy": _count(_result_values(reports, "policy")),
        "is_cheat": _count(_result_values(reports, "is_cheat")),
        "distance_bucket": _count(_result_values(reports, "distance_bucket")),
        "steps_bucket": _count(_result_values(reports, "steps_bucket")),
    }


def aggregate_reports(
    inputs: str | Path | Iterable[str | Path],
) -> dict[str, Any]:
    """Return counts by experiment and arm.

    Each input is validated against the report schema, redacted again, and
    deduplicated by file content.  The summary contains no tester hashes,
    rrid hashes, timestamps, or file paths.
    """
    if isinstance(inputs, (str, Path)):
        inputs = [inputs]
    files = _files(inputs)

    seen: set[str] = set()
    duplicates = 0
    withheld = 0
    reports: list[dict[str, Any]] = []
    invalid: list[dict[str, Any]] = []
    testers: set[str] = set()

    for index, path in enumerate(files):
        try:
            raw = path.read_bytes()
        except OSError:
            invalid.append({"index": index, "reason": "unreadable"})
            continue
        digest = hashlib.sha256(raw).hexdigest()
        if digest in seen:
            duplicates += 1
            continue
        seen.add(digest)
        try:
            report = json.loads(raw)
        except (UnicodeDecodeError, json.JSONDecodeError):
            invalid.append({"index": index, "reason": "invalid json"})
            continue
        if not isinstance(report, dict):
            invalid.append({"index": index, "reason": "not an object"})
            continue
        if validate_against_schema(report, "report.schema.json"):
            invalid.append({"index": index, "reason": "schema"})
            continue
        try:
            safe = redact_report(report)
        except PiiError:
            invalid.append({"index": index, "reason": "pii"})
            continue
        if safe.get("consent", {}).get("share_aggregate") is not True:
            withheld += 1
            continue
        reports.append(safe)
        testers.add(safe["tester"]["anonymous_id"])

    groups: dict[str, list[dict[str, Any]]] = {}
    for report in reports:
        groups.setdefault(report["experiment_id"], []).append(report)
    by_experiment = {
        experiment_id: {
            **_summarize(group),
            "definition_hashes": sorted(
                {report["experiment_hash"] for report in group}
            ),
        }
        for experiment_id, group in sorted(groups.items())
    }

    return {
        "schema": AGGREGATE_SCHEMA,
        "generated_at": _now(),
        "reports": {
            "total": len(files),
            "valid": len(reports),
            "invalid": len(invalid),
            "duplicates": duplicates,
            "withheld": withheld,
        },
        "testers": {"unique_hashes": len(testers)},
        "by_experiment": by_experiment,
        "invalid_reports": invalid,
    }
