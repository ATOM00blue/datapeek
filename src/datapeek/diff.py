"""Compare two datasets and surface schema changes and distribution drift.

This is the engine behind the ``datapeek diff old new`` CLI command. It takes
two profiles (and optionally the underlying DataFrames) and produces a
:class:`DiffReport` that captures:

* **Schema diff** — added, removed, and dtype-changed columns.
* **Dataset diff** — row-count delta, duplicate-rate delta.
* **Per-column drift** — for each column present in both sides:
    - null-rate shift (percentage points)
    - cardinality shift (% distinct shift)
    - numeric distribution drift via Population Stability Index (PSI)
    - categorical distribution drift via PSI on the union of top values
    - schema drift (semantic-type or dtype change)

PSI is computed using a small, dependency-free implementation (just pandas /
numpy, both already required). The thresholds follow the convention common in
the data-monitoring literature: <0.1 stable, 0.1-0.25 moderate drift, >=0.25
significant drift.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from typing import Any

import pandas as pd

from datapeek.profiler import (
    TYPE_BOOLEAN,
    TYPE_CATEGORICAL,
    TYPE_INTEGER,
    TYPE_NUMERIC,
    TYPE_TEXT,
    ColumnProfile,
    DatasetProfile,
)

# Drift severity buckets (industry-standard PSI thresholds).
DRIFT_NONE = "none"
DRIFT_MINOR = "minor"
DRIFT_MODERATE = "moderate"
DRIFT_MAJOR = "major"

PSI_MINOR = 0.05
PSI_MODERATE = 0.10
PSI_MAJOR = 0.25

# Drift severity sort order (worst first).
_DRIFT_ORDER = {DRIFT_MAJOR: 0, DRIFT_MODERATE: 1, DRIFT_MINOR: 2, DRIFT_NONE: 3}

# Threshold (percentage points) above which a null-rate shift is itself called out.
NULL_SHIFT_PP = 5.0
# Threshold (percentage points) for unique-rate shift.
UNIQUE_SHIFT_PP = 20.0


@dataclass
class ColumnDiff:
    """Drift report for a single column present in both datasets."""

    name: str
    semantic_type: str
    drift_severity: str  # one of DRIFT_*
    psi: float | None  # None if not computable (e.g. all-null on one side)
    psi_kind: str | None  # "numeric" | "categorical" | None
    null_pct_a: float
    null_pct_b: float
    null_shift_pp: float  # b - a, in percentage points
    unique_pct_a: float
    unique_pct_b: float
    unique_shift_pp: float
    dtype_a: str
    dtype_b: str
    semantic_changed: bool
    notes: list[str] = field(default_factory=list)

    def is_drifting(self) -> bool:
        return self.drift_severity != DRIFT_NONE or self.semantic_changed


@dataclass
class DiffReport:
    """Outcome of comparing two datasets."""

    # Source metadata.
    a_path: str | None
    b_path: str | None
    a_rows: int
    b_rows: int
    a_cols: int
    b_cols: int

    # Schema-level findings.
    added_columns: list[str]  # in B, not A
    removed_columns: list[str]  # in A, not B
    dtype_changes: list[dict]  # {name, dtype_a, dtype_b, semantic_a, semantic_b}

    # Dataset-level deltas.
    row_count_delta: int  # b_rows - a_rows
    row_count_pct_change: float | None  # None if a_rows == 0
    duplicate_pct_a: float
    duplicate_pct_b: float
    duplicate_pct_shift: float  # b - a, percentage points

    # Per-column drift for shared columns.
    columns: list[ColumnDiff]

    def summary(self) -> dict:
        """Counts useful for headlines and CI gating."""
        sev_counts = {DRIFT_MAJOR: 0, DRIFT_MODERATE: 0, DRIFT_MINOR: 0, DRIFT_NONE: 0}
        for c in self.columns:
            sev_counts[c.drift_severity] = sev_counts.get(c.drift_severity, 0) + 1
        return {
            "added_columns": len(self.added_columns),
            "removed_columns": len(self.removed_columns),
            "dtype_changes": len(self.dtype_changes),
            "drift_major": sev_counts[DRIFT_MAJOR],
            "drift_moderate": sev_counts[DRIFT_MODERATE],
            "drift_minor": sev_counts[DRIFT_MINOR],
            "drift_none": sev_counts[DRIFT_NONE],
            "shared_columns": len(self.columns),
        }


# --------------------------------------------------------------------------- #
# Public entry point
# --------------------------------------------------------------------------- #

def diff_profiles(
    profile_a: DatasetProfile,
    profile_b: DatasetProfile,
    *,
    df_a: pd.DataFrame | None = None,
    df_b: pd.DataFrame | None = None,
    bins: int = 10,
) -> DiffReport:
    """Compare two profiles and return a :class:`DiffReport`.

    DataFrames are optional but recommended: without them, distribution drift
    (PSI) cannot be computed for numeric columns and falls back to top-value
    overlap for categoricals.
    """
    cols_a = {c.name: c for c in profile_a.columns}
    cols_b = {c.name: c for c in profile_b.columns}
    names_a = set(cols_a)
    names_b = set(cols_b)

    added = sorted(names_b - names_a)
    removed = sorted(names_a - names_b)
    shared = sorted(names_a & names_b)

    dtype_changes: list[dict] = []
    for name in shared:
        a = cols_a[name]
        b = cols_b[name]
        if a.dtype != b.dtype or a.semantic_type != b.semantic_type:
            dtype_changes.append(
                {
                    "name": name,
                    "dtype_a": a.dtype,
                    "dtype_b": b.dtype,
                    "semantic_a": a.semantic_type,
                    "semantic_b": b.semantic_type,
                }
            )

    column_diffs: list[ColumnDiff] = []
    for name in shared:
        column_diffs.append(
            _diff_column(cols_a[name], cols_b[name], df_a, df_b, bins=bins)
        )
    column_diffs.sort(key=lambda c: (_DRIFT_ORDER.get(c.drift_severity, 99), c.name))

    row_delta = profile_b.n_rows - profile_a.n_rows
    row_pct_change = (
        (row_delta / profile_a.n_rows * 100.0) if profile_a.n_rows else None
    )

    return DiffReport(
        a_path=profile_a.source_path,
        b_path=profile_b.source_path,
        a_rows=profile_a.n_rows,
        b_rows=profile_b.n_rows,
        a_cols=profile_a.n_columns,
        b_cols=profile_b.n_columns,
        added_columns=added,
        removed_columns=removed,
        dtype_changes=dtype_changes,
        row_count_delta=row_delta,
        row_count_pct_change=row_pct_change,
        duplicate_pct_a=profile_a.pct_duplicate_rows,
        duplicate_pct_b=profile_b.pct_duplicate_rows,
        duplicate_pct_shift=round(
            profile_b.pct_duplicate_rows - profile_a.pct_duplicate_rows, 4
        ),
        columns=column_diffs,
    )


# --------------------------------------------------------------------------- #
# Per-column drift
# --------------------------------------------------------------------------- #

def _diff_column(
    a: ColumnProfile,
    b: ColumnProfile,
    df_a: pd.DataFrame | None,
    df_b: pd.DataFrame | None,
    *,
    bins: int,
) -> ColumnDiff:
    notes: list[str] = []

    null_shift = round(b.pct_missing - a.pct_missing, 4)
    unique_shift = round(b.pct_unique - a.pct_unique, 4)

    semantic_changed = a.semantic_type != b.semantic_type
    if semantic_changed:
        notes.append(
            f"semantic type changed: {a.semantic_type} -> {b.semantic_type}"
        )

    psi: float | None = None
    psi_kind: str | None = None

    # Compute distribution drift (only meaningful if both sides have data and
    # the semantic type is comparable).
    if not semantic_changed and a.count > 0 and b.count > 0:
        if a.semantic_type in (TYPE_NUMERIC, TYPE_INTEGER):
            psi_value = _numeric_psi(a, b, df_a, df_b, bins=bins)
            if psi_value is not None:
                psi = round(psi_value, 4)
                psi_kind = "numeric"
        elif a.semantic_type in (TYPE_CATEGORICAL, TYPE_TEXT, TYPE_BOOLEAN):
            psi_value = _categorical_psi(a, b, df_a, df_b)
            if psi_value is not None:
                psi = round(psi_value, 4)
                psi_kind = "categorical"

    # Severity = worst of (PSI bucket, schema change, big null shift, big unique shift).
    severity = _bucket_psi(psi)
    if semantic_changed:
        severity = _max_severity(severity, DRIFT_MAJOR)
    if abs(null_shift) >= NULL_SHIFT_PP:
        severity = _max_severity(severity, DRIFT_MODERATE)
        notes.append(
            f"null rate shifted by {null_shift:+.1f}pp "
            f"({a.pct_missing:.1f}% -> {b.pct_missing:.1f}%)"
        )
    if abs(unique_shift) >= UNIQUE_SHIFT_PP and a.semantic_type not in (TYPE_NUMERIC,):
        severity = _max_severity(severity, DRIFT_MINOR)
        notes.append(
            f"distinct rate shifted by {unique_shift:+.1f}pp "
            f"({a.pct_unique:.1f}% -> {b.pct_unique:.1f}%)"
        )

    return ColumnDiff(
        name=a.name,
        semantic_type=b.semantic_type,
        drift_severity=severity,
        psi=psi,
        psi_kind=psi_kind,
        null_pct_a=a.pct_missing,
        null_pct_b=b.pct_missing,
        null_shift_pp=null_shift,
        unique_pct_a=a.pct_unique,
        unique_pct_b=b.pct_unique,
        unique_shift_pp=unique_shift,
        dtype_a=a.dtype,
        dtype_b=b.dtype,
        semantic_changed=semantic_changed,
        notes=notes,
    )


def _bucket_psi(psi: float | None) -> str:
    if psi is None:
        return DRIFT_NONE
    if psi >= PSI_MAJOR:
        return DRIFT_MAJOR
    if psi >= PSI_MODERATE:
        return DRIFT_MODERATE
    if psi >= PSI_MINOR:
        return DRIFT_MINOR
    return DRIFT_NONE


def _max_severity(a: str, b: str) -> str:
    return a if _DRIFT_ORDER.get(a, 99) <= _DRIFT_ORDER.get(b, 99) else b


# --------------------------------------------------------------------------- #
# PSI helpers
# --------------------------------------------------------------------------- #

def _psi(p: list[float], q: list[float], *, eps: float = 1e-6) -> float:
    """Population Stability Index between two distributions (already normalized).

    PSI = sum( (p_i - q_i) * ln(p_i / q_i) ) over matching buckets.
    Empty buckets are smoothed by ``eps`` to avoid log(0).
    """
    total = 0.0
    for pi, qi in zip(p, q):
        pi = max(pi, eps)
        qi = max(qi, eps)
        total += (pi - qi) * math.log(pi / qi)
    return float(total)


def _numeric_psi(
    a: ColumnProfile,
    b: ColumnProfile,
    df_a: pd.DataFrame | None,
    df_b: pd.DataFrame | None,
    *,
    bins: int,
) -> float | None:
    """PSI between two numeric columns, using A's quantile edges as the bucketing."""
    if df_a is None or df_b is None:
        return None
    if a.name not in df_a.columns or b.name not in df_b.columns:
        return None
    sa = pd.to_numeric(df_a[a.name], errors="coerce").dropna()
    sb = pd.to_numeric(df_b[b.name], errors="coerce").dropna()
    if len(sa) < 2 or len(sb) < 2:
        return None

    try:
        import numpy as np

        # Build edges from A's quantiles so buckets are equally populated on A.
        qs = np.linspace(0, 1, bins + 1)
        edges = np.quantile(sa.to_numpy(dtype="float64"), qs)
        edges = np.unique(edges)
        if len(edges) < 2:
            # Constant on A; fall back to a single-bin equality check.
            same = float((sb == sa.iloc[0]).mean())
            # PSI of (1) vs (same, 1-same) — represents how concentrated B is.
            return _psi([1.0, 1e-9], [same, max(1.0 - same, 1e-9)])
        # Make extreme edges open so values outside A's range still fall in.
        edges[0] = -math.inf
        edges[-1] = math.inf
        ca, _ = np.histogram(sa.to_numpy(dtype="float64"), bins=edges)
        cb, _ = np.histogram(sb.to_numpy(dtype="float64"), bins=edges)
        pa = (ca / ca.sum()).tolist() if ca.sum() else [0.0] * len(ca)
        pb = (cb / cb.sum()).tolist() if cb.sum() else [0.0] * len(cb)
        return _psi(pa, pb)
    except Exception:  # pragma: no cover - numpy ships with pandas
        return None


def _categorical_psi(
    a: ColumnProfile,
    b: ColumnProfile,
    df_a: pd.DataFrame | None,
    df_b: pd.DataFrame | None,
) -> float | None:
    """PSI on the union of categorical values.

    Uses full value counts when DataFrames are available; otherwise falls back
    to the top-N values stored on each profile (less accurate but still useful).
    """
    counts_a, total_a = _value_counts(a, df_a)
    counts_b, total_b = _value_counts(b, df_b)
    if not counts_a or not counts_b or total_a == 0 or total_b == 0:
        return None

    keys = set(counts_a) | set(counts_b)
    if not keys:
        return None
    pa = [counts_a.get(k, 0) / total_a for k in keys]
    pb = [counts_b.get(k, 0) / total_b for k in keys]
    return _psi(pa, pb)


def _value_counts(
    col: ColumnProfile, df: pd.DataFrame | None
) -> tuple[dict[Any, int], int]:
    """Return ``(value -> count, total_non_null)`` for a categorical column."""
    if df is not None and col.name in getattr(df, "columns", []):
        try:
            vc = df[col.name].dropna().astype(str).value_counts()
            return vc.to_dict(), int(vc.sum())
        except Exception:  # pragma: no cover - defensive
            pass
    if col.top_values:
        d = {str(v): int(c) for v, c in col.top_values}
        return d, sum(d.values())
    return {}, 0


# --------------------------------------------------------------------------- #
# JSON serialization
# --------------------------------------------------------------------------- #

def diff_to_dict(report: DiffReport) -> dict:
    """Convert a :class:`DiffReport` to a JSON-friendly dictionary."""
    return {
        "a": {"path": report.a_path, "rows": report.a_rows, "columns": report.a_cols},
        "b": {"path": report.b_path, "rows": report.b_rows, "columns": report.b_cols},
        "summary": report.summary(),
        "schema": {
            "added": report.added_columns,
            "removed": report.removed_columns,
            "dtype_changes": report.dtype_changes,
        },
        "dataset": {
            "row_count_delta": report.row_count_delta,
            "row_count_pct_change": report.row_count_pct_change,
            "duplicate_pct_a": report.duplicate_pct_a,
            "duplicate_pct_b": report.duplicate_pct_b,
            "duplicate_pct_shift": report.duplicate_pct_shift,
        },
        "columns": [asdict(c) for c in report.columns],
    }
