"""Data-quality alert detection.

Each alert has a severity and a short, actionable message. Alerts power both the
terminal summary and the HTML report, and drive the ``--fail-on-issues`` exit code.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from datapeek.profiler import (
    TYPE_CATEGORICAL,
    TYPE_TEXT,
    ColumnProfile,
    DatasetProfile,
)

# Severities, ordered.
SEVERITY_HIGH = "high"
SEVERITY_MEDIUM = "medium"
SEVERITY_LOW = "low"
_SEVERITY_ORDER = {SEVERITY_HIGH: 0, SEVERITY_MEDIUM: 1, SEVERITY_LOW: 2}

# Thresholds.
HIGH_NULL_PCT = 50.0
SOME_NULL_PCT = 5.0
HIGH_CARDINALITY_PCT = 95.0
SKEWED_DOMINANCE_PCT = 95.0

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
# Phone: optional +, then 7-15 digits possibly grouped by spaces/()/-. Reject
# ISO-date / datetime shapes (handled below) to avoid false positives.
_PHONE_RE = re.compile(r"^\+?\(?\d[\d\s().-]{5,17}\d$")
_DATELIKE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}([ T]\d{2}:\d{2}.*)?$|^\d{1,2}[/.]\d{1,2}[/.]\d{2,4}$")
_CREDIT_RE = re.compile(r"^(?:\d[ -]?){13,19}$")
_PII_HINT_RE = re.compile(
    r"(email|e-mail|phone|mobile|ssn|social.?security|passport|credit.?card|"
    r"card.?number|address|dob|birth)",
    re.IGNORECASE,
)


@dataclass
class Alert:
    """A single data-quality finding."""

    severity: str
    category: str
    column: str | None
    message: str

    def sort_key(self):
        return (_SEVERITY_ORDER.get(self.severity, 99), self.category, self.column or "")


def _looks_like(values, pattern, threshold: float = 0.8) -> bool:
    """Return True if at least ``threshold`` of sampled values match ``pattern``."""
    sample = [str(v) for _, v in zip(range(50), values) if v is not None]
    sample = [s for s in sample if s and s.lower() != "nan"]
    if len(sample) < 5:
        return False
    matches = sum(1 for s in sample if pattern.match(s))
    return matches / len(sample) >= threshold


def _looks_like_phone(values, threshold: float = 0.8) -> bool:
    """Phone detection that ignores date/datetime strings and checks digit count."""
    sample = [str(v) for _, v in zip(range(50), values) if v is not None]
    sample = [s.strip() for s in sample if s and s.lower() != "nan"]
    if len(sample) < 5:
        return False
    matches = 0
    for s in sample:
        if _DATELIKE_RE.match(s):
            continue
        if not _PHONE_RE.match(s):
            continue
        digits = sum(c.isdigit() for c in s)
        if 7 <= digits <= 15:
            matches += 1
    return matches / len(sample) >= threshold


def detect_alerts(profile: DatasetProfile, df=None) -> list[Alert]:
    """Inspect a profile (and optionally the source DataFrame) for issues."""
    alerts: list[Alert] = []
    n_rows = profile.n_rows

    # Dataset-level.
    if profile.n_duplicate_rows > 0:
        alerts.append(
            Alert(
                SEVERITY_MEDIUM,
                "duplicates",
                None,
                f"{profile.n_duplicate_rows:,} duplicate rows "
                f"({profile.pct_duplicate_rows:.1f}% of dataset)",
            )
        )
    if n_rows == 0:
        alerts.append(Alert(SEVERITY_HIGH, "empty", None, "Dataset has no rows"))

    for col in profile.columns:
        alerts.extend(_column_alerts(col, n_rows, df))

    alerts.sort(key=lambda a: a.sort_key())
    return alerts


def _column_alerts(col: ColumnProfile, n_rows: int, df) -> list[Alert]:
    out: list[Alert] = []
    name = col.name

    # Entirely empty / all-null.
    if col.count == 0:
        out.append(Alert(SEVERITY_HIGH, "all-null", name, f"'{name}' is entirely empty (100% null)"))
        return out

    # Constant column.
    if col.n_unique == 1:
        out.append(
            Alert(SEVERITY_MEDIUM, "constant", name, f"'{name}' is constant (only one distinct value)")
        )

    # Null levels.
    if col.pct_missing >= HIGH_NULL_PCT:
        out.append(
            Alert(SEVERITY_HIGH, "high-null", name, f"'{name}' is {col.pct_missing:.1f}% null")
        )
    elif col.pct_missing >= SOME_NULL_PCT:
        out.append(
            Alert(SEVERITY_LOW, "missing", name, f"'{name}' has {col.pct_missing:.1f}% missing values")
        )

    # High cardinality / likely identifier.
    if col.count > 20 and col.pct_unique >= HIGH_CARDINALITY_PCT and col.n_unique > 1:
        out.append(
            Alert(
                SEVERITY_LOW,
                "high-cardinality",
                name,
                f"'{name}' is nearly unique ({col.pct_unique:.0f}% distinct) - likely an ID",
            )
        )

    # Outliers.
    if col.n_outliers > 0:
        pct = (col.n_outliers / col.count * 100.0) if col.count else 0.0
        sev = SEVERITY_MEDIUM if pct >= 5 else SEVERITY_LOW
        out.append(
            Alert(
                sev,
                "outliers",
                name,
                f"'{name}' has {col.n_outliers:,} outlier(s) outside the IQR fence ({pct:.1f}%)",
            )
        )

    # Skewed categorical (one value dominates).
    if col.semantic_type in (TYPE_CATEGORICAL, TYPE_TEXT) and col.top_values and col.count:
        top_count = col.top_values[0][1]
        dominance = top_count / col.count * 100.0
        if dominance >= SKEWED_DOMINANCE_PCT and col.n_unique > 1:
            out.append(
                Alert(
                    SEVERITY_LOW,
                    "imbalanced",
                    name,
                    f"'{name}' is dominated by one value ({dominance:.0f}% of rows)",
                )
            )

    # PII heuristics - by column name and by content.
    pii_kind = _detect_pii(col, df)
    if pii_kind:
        out.append(
            Alert(
                SEVERITY_MEDIUM,
                "pii",
                name,
                f"'{name}' may contain {pii_kind} (possible PII) - handle with care",
            )
        )

    return out


def _detect_pii(col: ColumnProfile, df) -> str | None:
    if col.semantic_type not in (TYPE_CATEGORICAL, TYPE_TEXT):
        return None
    # Content-based detection if we have the DataFrame.
    if df is not None and col.name in getattr(df, "columns", []):
        try:
            values = df[col.name].dropna().tolist()
        except Exception:  # pragma: no cover - defensive
            values = []
        if _looks_like(values, _EMAIL_RE):
            return "email addresses"
        if _looks_like(values, _CREDIT_RE):
            return "credit-card numbers"
        if _looks_like_phone(values):
            return "phone numbers"
    # Name-based hint.
    if _PII_HINT_RE.search(col.name):
        return "sensitive personal data (by column name)"
    return None
