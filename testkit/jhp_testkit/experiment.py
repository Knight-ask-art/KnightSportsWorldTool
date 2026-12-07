"""Experiment catalog: strict, versioned, and safe to load from disk."""

from __future__ import annotations

import copy
import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from packaging.version import InvalidVersion, Version

from .patch import PatchError, apply_patch

CATALOG_SCHEMA = "jhp.testkit.experiments/1"
VALID_STATUS = {"draft", "active", "paused", "retired"}
VALID_RISK = {"low", "medium", "high"}
_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{2,63}$")


def _validate_patch_values(name: str, patch: dict[str, Any]) -> None:
    for path, value in patch.items():
        if isinstance(value, dict):
            raise CatalogError(
                f"{name} patch value for {path!r} must not be an object; "
                "use dotted paths"
            )


def _validate_patch_paths(name: str, patch: dict[str, Any]) -> None:
    paths = sorted(patch)
    for index, left in enumerate(paths):
        for right in paths[index + 1:]:
            if right.startswith(left + "."):
                raise CatalogError(
                    f"{name} patch has overlapping paths: {left!r} and {right!r}"
                )


def _validate_cross_arm_paths(control: dict[str, Any], test: dict[str, Any]) -> None:
    for left in control:
        for right in test:
            if left == right:
                continue
            if left.startswith(right + ".") or right.startswith(left + "."):
                raise CatalogError(
                    "control/test patch paths overlap: "
                    f"{left!r} and {right!r}"
                )


def _diff_paths(left: Any, right: Any, prefix: str = "") -> set[str]:
    """Return leaf paths that differ, treating missing as distinct from null."""
    out: set[str] = set()
    if isinstance(left, dict) and isinstance(right, dict):
        for key in set(left) | set(right):
            path = f"{prefix}.{key}" if prefix else key
            if key not in left:
                value = right[key]
                if isinstance(value, dict) and value:
                    out |= _diff_paths({}, value, path)
                else:
                    out.add(path)
            elif key not in right:
                value = left[key]
                if isinstance(value, dict) and value:
                    out |= _diff_paths(value, {}, path)
                else:
                    out.add(path)
            else:
                out |= _diff_paths(left[key], right[key], path)
        return out
    if isinstance(left, bool) != isinstance(right, bool) or left != right:
        out.add(prefix or "<root>")
    return out


class CatalogError(ValueError):
    """Raised when the catalog is missing, malformed, or inconsistent."""


def _require_str(raw: dict[str, Any], key: str) -> str:
    value = raw.get(key)
    if not isinstance(value, str) or not value.strip():
        raise CatalogError(f"{key} must be a non-empty string")
    return value.strip()


def _require_int(raw: dict[str, Any], key: str, default: int, low: int, high: int) -> int:
    value = raw.get(key, default)
    if isinstance(value, bool) or not isinstance(value, int):
        raise CatalogError(f"{key} must be an integer")
    if not low <= value <= high:
        raise CatalogError(f"{key} must be between {low} and {high}")
    return value


@dataclass(frozen=True)
class Experiment:
    id: str
    title: str
    status: str
    risk: str
    control: dict[str, Any]
    test: dict[str, Any]
    max_submits: int = 2
    cooldown_s: int = 600
    daily_cap: int = 3
    requires_official_control: bool = False
    min_sdk: str = "0.3.0.dev1"

    @classmethod
    def from_dict(cls, raw: Any) -> Experiment:
        if not isinstance(raw, dict):
            raise CatalogError("experiment must be an object")

        experiment_id = _require_str(raw, "id")
        if not _ID_RE.match(experiment_id):
            raise CatalogError(
                f"invalid experiment id {experiment_id!r}; "
                "use lowercase letters, digits and hyphens"
            )
        title = _require_str(raw, "title")
        status = _require_str(raw, "status")
        if status not in VALID_STATUS:
            raise CatalogError(f"invalid status {status!r}")
        risk = _require_str(raw, "risk")
        if risk not in VALID_RISK:
            raise CatalogError(f"invalid risk {risk!r}")

        control = raw.get("control")
        test = raw.get("test")
        if not isinstance(control, dict):
            raise CatalogError("control must be an object")
        if not isinstance(test, dict) or not test:
            raise CatalogError("test must be a non-empty object")
        control = dict(control)
        test = dict(test)

        try:
            _validate_patch_values("control", control)
            _validate_patch_values("test", test)
            _validate_patch_paths("control", control)
            _validate_patch_paths("test", test)
            _validate_cross_arm_paths(control, test)
            applied_control = apply_patch({}, control)
            applied_test = apply_patch({}, test)
        except PatchError as exc:
            raise CatalogError(f"invalid patch: {exc}") from exc
        differing = _diff_paths(applied_control, applied_test)
        if len(differing) != 1:
            raise CatalogError(
                "experiment must change exactly one leaf "
                f"(found {sorted(differing)})"
            )

        requires_official_control = raw.get("requires_official_control", False)
        if not isinstance(requires_official_control, bool):
            raise CatalogError("requires_official_control must be a boolean")

        min_sdk = raw.get("min_sdk", "0.3.0.dev1")
        if not isinstance(min_sdk, str) or not min_sdk:
            raise CatalogError("min_sdk must be a non-empty string")
        try:
            Version(min_sdk)
        except InvalidVersion as exc:
            raise CatalogError(f"min_sdk is not a valid version: {min_sdk!r}") from exc

        return cls(
            id=experiment_id,
            title=title,
            status=status,
            risk=risk,
            control=control,
            test=test,
            max_submits=_require_int(raw, "max_submits", 2, 1, 10),
            cooldown_s=_require_int(raw, "cooldown_s", 600, 0, 86_400),
            daily_cap=_require_int(raw, "daily_cap", 3, 1, 10),
            requires_official_control=requires_official_control,
            min_sdk=min_sdk,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "status": self.status,
            "risk": self.risk,
            "control": copy.deepcopy(self.control),
            "test": copy.deepcopy(self.test),
            "max_submits": self.max_submits,
            "cooldown_s": self.cooldown_s,
            "daily_cap": self.daily_cap,
            "requires_official_control": self.requires_official_control,
            "min_sdk": self.min_sdk,
        }

    def definition_hash(self) -> str:
        payload = json.dumps(
            {
                "id": self.id,
                "control": copy.deepcopy(self.control),
                "test": copy.deepcopy(self.test),
                "max_submits": self.max_submits,
                "cooldown_s": self.cooldown_s,
                "daily_cap": self.daily_cap,
                "requires_official_control": self.requires_official_control,
                "min_sdk": self.min_sdk,
            },
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
        return "sha256:" + hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


@dataclass(frozen=True)
class ExperimentCatalog:
    schema: str
    updated_at: str
    submission_enabled: bool
    experiments: tuple[Experiment, ...]

    @classmethod
    def from_dict(cls, raw: Any) -> ExperimentCatalog:
        if not isinstance(raw, dict):
            raise CatalogError("catalog must be an object")
        if raw.get("schema") != CATALOG_SCHEMA:
            raise CatalogError(f"catalog schema must be {CATALOG_SCHEMA!r}")
        updated_at = raw.get("updated_at")
        if not isinstance(updated_at, str) or not updated_at:
            raise CatalogError("updated_at must be a non-empty string")
        submission_enabled = raw.get("submission_enabled", False)
        if not isinstance(submission_enabled, bool):
            raise CatalogError("submission_enabled must be a boolean")

        items = raw.get("experiments")
        if not isinstance(items, list):
            raise CatalogError("experiments must be a list")

        experiments: list[Experiment] = []
        seen: set[str] = set()
        for item in items:
            experiment = Experiment.from_dict(item)
            if experiment.id in seen:
                raise CatalogError(f"duplicate experiment id: {experiment.id}")
            seen.add(experiment.id)
            experiments.append(experiment)

        return cls(
            schema=CATALOG_SCHEMA,
            updated_at=updated_at,
            submission_enabled=submission_enabled,
            experiments=tuple(experiments),
        )

    @classmethod
    def load(cls, path: str | Path) -> ExperimentCatalog:
        try:
            raw = json.loads(Path(path).read_text(encoding="utf-8"))
        except OSError as exc:
            raise CatalogError(f"cannot read catalog {path}: {exc}") from exc
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise CatalogError(f"cannot parse catalog {path}: {exc}") from exc
        return cls.from_dict(raw)

    def get(self, experiment_id: str) -> Experiment:
        for experiment in self.experiments:
            if experiment.id == experiment_id:
                return experiment
        raise CatalogError(f"unknown experiment: {experiment_id}")

    def visible(self) -> tuple[Experiment, ...]:
        return tuple(
            experiment
            for experiment in self.experiments
            if experiment.status in {"draft", "active"}
        )
