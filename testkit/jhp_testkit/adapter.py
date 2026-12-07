"""Client adapter boundary.

The core testkit never submits.  A concrete adapter must be supplied by the
operator (for example a private client build).  This keeps the open-source
package free of credentials and network code.
"""

from __future__ import annotations

from typing import Any, Protocol


class AdapterError(RuntimeError):
    """Raised when no adapter is configured or a submission is refused."""


class ClientAdapter(Protocol):
    name: str

    def dry_run(self, plan: dict[str, Any]) -> dict[str, Any]:
        ...

    def submit(self, plan: dict[str, Any], *, confirm: bool) -> dict[str, Any]:
        ...


class NullAdapter:
    """Safe default: explain the plan, never touch the network."""

    name = "null"

    def dry_run(self, plan: dict[str, Any]) -> dict[str, Any]:
        return {
            "adapter": self.name,
            "submitted": False,
            "experiment_id": plan.get("experiment_id"),
            "variant_id": plan.get("variant_id"),
            "assignment": plan.get("assignment"),
            "patches": {
                "control": plan.get("control_patch"),
                "test": plan.get("test_patch"),
            },
        }

    def submit(self, plan: dict[str, Any], *, confirm: bool) -> dict[str, Any]:
        if not confirm:
            raise AdapterError("submit requires explicit confirmation")
        raise AdapterError(
            "no client adapter is configured; this testkit build is dry-run only"
        )


def load_adapter(name: str | None) -> ClientAdapter:
    if name in (None, "", "null", "dry-run"):
        return NullAdapter()
    raise AdapterError(
        f"unknown adapter {name!r}; this open-source build only ships the null adapter"
    )
