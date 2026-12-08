"""Aggregate redacted reports into a public, non-identifying summary."""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from .experiment import ExperimentCatalog
from .redact import PiiError, redact_report
from .report import _packaged_catalog, validate_against_schema, validate_report

AGGREGATE_SCHEMA = "jhp.testkit.aggregate/1"


class AggregateError(ValueError):
    """Raised when report input is missing or unreadable as a set."""


def _exclude_path(value: str | Path | None) -> Path | None:
    if value is None:
        return None
    return Path(value).expanduser().resolve()


def _files(
    inputs: Iterable[str | Path],
    *,
    exclude: str | Path | None = None,
) -> list[Path]:
    excluded = _exclude_path(exclude)
    files: list[Path] = []
    for value in inputs:
        path = Path(value).expanduser()
        if path.is_dir():
            for item in sorted(path.rglob("*")):
                if (
                    item.is_file()
                    and item.suffix.lower() == ".json"
                    and item.resolve() != excluded
                ):
                    files.append(item)
        elif path.is_file():
            if excluded is not None and path.resolve() == excluded:
                raise AggregateError("output path is also an input report")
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
    *,
    catalog: ExperimentCatalog | None = None,
    exclude: str | Path | None = None,
) -> dict[str, Any]:
    """Return counts by experiment and arm.

    Each input is validated against the report schema, redacted again, checked
    against the experiment catalog, and deduplicated by file content.  The
    summary contains no tester hashes, rrid hashes, timestamps, or file paths.
    Only reports with ``share_aggregate=true`` enter the counts.
    """
    if isinstance(inputs, (str, Path)):
        inputs = [inputs]
    files = _files(inputs, exclude=exclude)
    if catalog is None:
        catalog = _packaged_catalog()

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
        # Dedupe before parsing; a repeated broken file counts as a duplicate.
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
        if validate_report(safe, catalog):
            invalid.append({"index": index, "reason": "semantic"})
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
        experiment_id: _summarize(group)
        for experiment_id, group in sorted(groups.items())
    }

    return {
        "schema": AGGREGATE_SCHEMA,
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
