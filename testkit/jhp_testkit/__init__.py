"""Self-contained test harness for 好想跑 experiments.

This package deliberately does not import the private client.  It owns the
experiment/plan/redaction/report layer; an optional adapter can be added later
for an actual submission client.

Safety defaults:
- no network code
- no submission adapter
- ``submission_enabled`` is false in the bundled catalog
- reports are allow-listed and checked for PII before writing
"""

from .assignment import anonymous_hash, assignment_for
from .experiment import CATALOG_SCHEMA, CatalogError, Experiment, ExperimentCatalog
from .patch import PatchError, apply_patch
from .redact import PiiError, redact_report
from .report import ReportError, validate_report

__version__ = "0.3.0.dev1"
CHANNEL = "0.3.0-test.1"

__all__ = [
    "CATALOG_SCHEMA",
    "CHANNEL",
    "CatalogError",
    "Experiment",
    "ExperimentCatalog",
    "PatchError",
    "PiiError",
    "ReportError",
    "__version__",
    "anonymous_hash",
    "apply_patch",
    "assignment_for",
    "redact_report",
    "validate_report",
]
