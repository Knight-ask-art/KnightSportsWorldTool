"""Apply dotted-path patches to a nested experiment payload."""

from __future__ import annotations

import copy
from typing import Any


class PatchError(ValueError):
    """Raised when a patch path is malformed or collides with a scalar."""


def apply_patch(base: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    """Return a deep copy of ``base`` with ``patch`` applied.

    Paths are dot-separated dictionary keys, for example::

        {"body.selRunTime": "policy_min"}

    Lists are treated as values, not traversed.  The original ``base`` is never
    mutated.
    """
    if not isinstance(base, dict):
        raise PatchError("base must be a dict")
    if not isinstance(patch, dict):
        raise PatchError("patch must be a dict")

    out = copy.deepcopy(base)
    for path, value in patch.items():
        if not isinstance(path, str) or not path:
            raise PatchError(f"invalid patch path: {path!r}")
        parts = path.split(".")
        if any(not part for part in parts):
            raise PatchError(f"invalid patch path: {path!r}")

        node = out
        for part in parts[:-1]:
            current = node.get(part)
            if current is None:
                current = {}
                node[part] = current
            elif not isinstance(current, dict):
                raise PatchError(
                    f"patch path {path!r} crosses non-dict key {part!r}"
                )
            node = current
        node[parts[-1]] = copy.deepcopy(value)

    return out
