"""Allow-listed report redaction and a conservative PII guard."""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any

PHONE_RE = re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
LONG_HEX_RE = re.compile(r"\b[0-9a-fA-F]{32,}\b")
HASH_RE = re.compile(r"^sha256:[0-9a-f]{16}$")

FORBIDDEN_KEYS = {
    "token",
    "password",
    "passwd",
    "phone",
    "mobile",
    "uid",
    "user_id",
    "account",
    "cookie",
    "lat",
    "lon",
    "latitude",
    "longitude",
    "gps",
    "imei",
    "androidid",
    "android_id",
    "mac",
    "blmac",
    "wifimac",
    "ip",
    "har",
    "authorization",
    "session",
    "secret",
    "salt",
}

ALLOWED_TOP = {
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


class PiiError(ValueError):
    """Raised when a report still looks like it contains personal data."""


def hash_value(value: Any) -> str:
    """Return a short pseudonymous hash for an opaque identifier.

    This is a stable 64-bit prefix, not an anonymity guarantee.  Callers should
    use a random tester id rather than a phone number or student id.
    """
    text = str(value)
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def message_class(message: Any) -> str:
    """Map a free-form server message to a small, non-identifying class."""
    text = str(message or "").lower()
    if "timeout" in text or "timed out" in text:
        return "timeout"
    if "network" in text or "connect" in text:
        return "network"
    if "token" in text or "auth" in text or "login" in text:
        return "auth"
    if re.search(r"\bobs\b", text):
        return "obs"
    if (
        re.search(r"(?<!\d)24(?!\d)", text)
        and ("app" in text or "参数" in text or "parameter" in text)
    ):
        return "app_parameter_24"
    return "other"


def _copy_result(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raw = {}
    out = {key: raw[key] for key in ALLOWED_RESULT if key in raw}
    if "rrid" in raw and "rrid_hash" not in out:
        out["rrid_hash"] = hash_value(raw["rrid"])
    if "message" in raw and "message_class" not in out:
        out["message_class"] = message_class(raw["message"])
    return out


def _phone_like_hash(value: Any) -> bool:
    if not isinstance(value, str) or not HASH_RE.fullmatch(value):
        return False
    digits = value[7:]
    for index in range(len(digits) - 10):
        run = digits[index:index + 11]
        if run.isdigit() and run[0] == "1" and run[1] in "3456789":
            return True
    return False


def redact_report(report: dict[str, Any]) -> dict[str, Any]:
    """Return a new report containing only allow-listed fields.

    Unknown keys are dropped deliberately: a new field must be added to the
    allow-list and reviewed before it can leave a tester's machine.
    """
    if not isinstance(report, dict):
        raise PiiError("report must be an object")

    out: dict[str, Any] = {
        key: report[key] for key in ALLOWED_TOP if key in report
    }

    tester = report.get("tester")
    if isinstance(tester, dict):
        out["tester"] = {
            key: tester[key] for key in ALLOWED_TESTER if key in tester
        }

    if "result" in report:
        out["result"] = _copy_result(report["result"])

    consent = report.get("consent")
    if isinstance(consent, dict):
        out["consent"] = {
            key: consent[key] for key in ALLOWED_CONSENT if key in consent
        }

    tester = out.get("tester")
    if isinstance(tester, dict) and _phone_like_hash(tester.get("anonymous_id")):
        raise PiiError("report contains a phone-like tester hash")
    result = out.get("result")
    if isinstance(result, dict) and _phone_like_hash(result.get("rrid_hash")):
        raise PiiError("report contains a phone-like rrid hash")

    assert_no_pii(out)
    return out


def assert_no_pii(value: Any) -> None:
    """Reject obvious PII or long opaque tokens anywhere in the object."""
    if isinstance(value, dict):
        for key, item in value.items():
            if str(key).lower() in FORBIDDEN_KEYS:
                raise PiiError(f"forbidden report key: {key}")
            assert_no_pii(item)
        return
    if isinstance(value, list):
        for item in value:
            assert_no_pii(item)
        return
    if not isinstance(value, str):
        return
    if value.startswith("sha256:"):
        if HASH_RE.fullmatch(value):
            return
        raise PiiError("report contains a malformed hash")
    if PHONE_RE.search(value):
        raise PiiError("report contains a phone-number-like value")
    if EMAIL_RE.search(value):
        raise PiiError("report contains an email-like value")
    if LONG_HEX_RE.search(value):
        raise PiiError("report contains a long hex token")


def to_json(report: dict[str, Any]) -> str:
    """Serialize a redacted report for local inspection."""
    return json.dumps(redact_report(report), ensure_ascii=False, indent=2) + "\n"
