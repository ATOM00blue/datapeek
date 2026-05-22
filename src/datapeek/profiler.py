"""Core profiling engine: compute per-column and dataset-level statistics."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

import pandas as pd
from pandas.api import types as pdt

# Semantic column types (a friendlier layer over pandas dtypes).
TYPE_NUMERIC = "numeric"
TYPE_INTEGER = "integer"
TYPE_BOOLEAN = "boolean"
TYPE_DATETIME = "datetime"
TYPE_CATEGORICAL = "categorical"
TYPE_TEXT = "text"
TYPE_EMPTY = "empty"


@dataclass
class ColumnProfile:
    """Profile of a single column."""

    name: str
    dtype: str
    semantic_type: str
    count: int  # non-null count
    n_missing: int
    pct_missing: float
    n_unique: int
    pct_unique: float
    memory_bytes: int

    # Numeric stats (None for non-numeric).
    minimum: float | None = None
    maximum: float | None = None
    mean: float | None = None
    std: float | None = None
    median: float | None = None
    q1: float | None = None
    q3: float | None = None
    zeros: int | None = None
    negatives: int | None = None

    # Outliers (numeric only).
    n_outliers: int = 0
    outlier_low: float | None = None
    outlier_high: float | None = None

    # Categorical / text.
    top_values: list[tuple[Any, int]] = field(default_factory=list)
    min_length: int | None = None
    max_length: int | None = None
    mean_length: float | None = None

    # Distribution for charts: (bin_edges, counts) for numeric; reuse top_values otherwise.
    histogram: tuple[list[float], list[int]] | None = None

    def is_numeric(self) -> bool:
        return self.semantic_type in (TYPE_NUMERIC, TYPE_INTEGER)


@dataclass
class DatasetProfile:
    """Profile of an entire dataset."""

    n_rows: int
    n_columns: int
    n_duplicate_rows: int
    pct_duplicate_rows: float
    memory_bytes: int
    columns: list[ColumnProfile]
    # Source metadata (filled in by the CLI).
    source_path: str | None = None
    fmt: str | None = None
    file_size: int | None = None
    total_rows: int | None = None
    sampled: bool = False
    sample_size: int | None = None
    alerts: list[Alert] = field(default_factory=list)  # noqa: F821

    def dtype_breakdown(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for col in self.columns:
            counts[col.semantic_type] = counts.get(col.semantic_type, 0) + 1
        return counts


def _infer_semantic_type(series: pd.Series) -> str:
    non_null = series.dropna()
    if len(non_null) == 0:
        return TYPE_EMPTY
    if pdt.is_bool_dtype(series):
        return TYPE_BOOLEAN
    if pdt.is_datetime64_any_dtype(series):
        return TYPE_DATETIME
    if pdt.is_integer_dtype(series):
        return TYPE_INTEGER
    if pdt.is_float_dtype(series):
        return TYPE_NUMERIC
    if pdt.is_numeric_dtype(series):
        return TYPE_NUMERIC
    # Object/string: decide categorical vs text by cardinality + length.
    n_unique = non_null.nunique()
    ratio = n_unique / len(non_null)
    try:
        avg_len = non_null.astype(str).str.len().mean()
    except Exception:  # pragma: no cover - defensive
        avg_len = 0
    if ratio <= 0.5 and n_unique <= 50:
        return TYPE_CATEGORICAL
    if avg_len is not None and avg_len > 40:
        return TYPE_TEXT
    if ratio > 0.9:
        return TYPE_TEXT
    return TYPE_CATEGORICAL


def _safe_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        f = float(value)
    except (TypeError, ValueError):
        return None
    if math.isnan(f) or math.isinf(f):
        return None
    return f


def _numeric_histogram(values: pd.Series, bins: int = 20) -> tuple[list[float], list[int]] | None:
    clean = values.dropna()
    if len(clean) == 0:
        return None
    vmin = float(clean.min())
    vmax = float(clean.max())
    if vmin == vmax:
        return ([vmin, vmax], [int(len(clean))])
    try:
        import numpy as np

        counts, edges = np.histogram(clean.to_numpy(dtype="float64"), bins=bins)
        return (edges.tolist(), counts.tolist())
    except Exception:  # pragma: no cover - numpy ships with pandas
        return None


def _outliers_iqr(values: pd.Series) -> tuple[int, float | None, float | None]:
    clean = values.dropna()
    if len(clean) < 4:
        return 0, None, None
    q1 = float(clean.quantile(0.25))
    q3 = float(clean.quantile(0.75))
    iqr = q3 - q1
    if iqr == 0:
        return 0, None, None
    low = q1 - 1.5 * iqr
    high = q3 + 1.5 * iqr
    n = int(((clean < low) | (clean > high)).sum())
    return n, low, high


def _has_unhashable(series: pd.Series) -> bool:
    """Detect object columns containing list/dict/set cells (e.g. from nested JSON)."""
    if series.dtype != object:
        return False
    for v in series.dropna().head(50):
        if isinstance(v, (list, dict, set)):
            return True
    return False


def _profile_column(name: str, series: pd.Series, top_n: int = 10) -> ColumnProfile:
    n_total = len(series)
    n_missing = int(series.isna().sum())
    count = n_total - n_missing
    pct_missing = (n_missing / n_total * 100.0) if n_total else 0.0

    # Columns with unhashable cells (lists/dicts from JSON) must be stringified for
    # cardinality/value-counts to work.
    unhashable = _has_unhashable(series)
    work = series.astype(str).where(series.notna(), other=None) if unhashable else series

    n_unique = int(work.nunique(dropna=True))
    pct_unique = (n_unique / count * 100.0) if count else 0.0
    semantic = TYPE_TEXT if unhashable else _infer_semantic_type(series)
    try:
        memory_bytes = int(series.memory_usage(deep=True))
    except Exception:  # pragma: no cover - defensive
        memory_bytes = 0

    profile = ColumnProfile(
        name=name,
        dtype=str(series.dtype),
        semantic_type=semantic,
        count=count,
        n_missing=n_missing,
        pct_missing=round(pct_missing, 4),
        n_unique=n_unique,
        pct_unique=round(pct_unique, 4),
        memory_bytes=memory_bytes,
    )

    if semantic in (TYPE_NUMERIC, TYPE_INTEGER):
        numeric = pd.to_numeric(series, errors="coerce")
        # Drop NaN and +/- inf so stats stay finite and quiet.
        numeric = numeric.replace([float("inf"), float("-inf")], pd.NA)
        clean = numeric.dropna().astype("float64")
        if len(clean):
            profile.minimum = _safe_float(clean.min())
            profile.maximum = _safe_float(clean.max())
            profile.mean = _safe_float(clean.mean())
            profile.std = _safe_float(clean.std())
            profile.median = _safe_float(clean.median())
            profile.q1 = _safe_float(clean.quantile(0.25))
            profile.q3 = _safe_float(clean.quantile(0.75))
            profile.zeros = int((clean == 0).sum())
            profile.negatives = int((clean < 0).sum())
            n_out, low, high = _outliers_iqr(clean)
            profile.n_outliers = n_out
            profile.outlier_low = _safe_float(low)
            profile.outlier_high = _safe_float(high)
            profile.histogram = _numeric_histogram(clean)
    elif semantic == TYPE_DATETIME:
        clean = series.dropna()
        if len(clean):
            profile.minimum = None
            profile.maximum = None
            # Store readable bounds in top_values for display.
            profile.top_values = [
                (f"min: {clean.min()}", 0),
                (f"max: {clean.max()}", 0),
            ]
    if semantic in (TYPE_CATEGORICAL, TYPE_TEXT, TYPE_BOOLEAN):
        vc = work.dropna().astype(str).value_counts().head(top_n)
        profile.top_values = [(idx, int(cnt)) for idx, cnt in vc.items()]
        lengths = work.dropna().astype(str).str.len()
        if len(lengths):
            profile.min_length = int(lengths.min())
            profile.max_length = int(lengths.max())
            profile.mean_length = round(float(lengths.mean()), 2)

    return profile


def _count_duplicate_rows(df: pd.DataFrame) -> int:
    try:
        return int(df.duplicated().sum())
    except TypeError:
        # Unhashable cell types (lists/dicts from JSON): stringify first.
        return int(df.astype(str).duplicated().sum())


def profile_dataframe(df: pd.DataFrame, *, top_n: int = 10) -> DatasetProfile:
    """Compute a full :class:`DatasetProfile` for a DataFrame.

    Alerts are *not* attached here; call :func:`datapeek.quality.detect_alerts`
    and assign the result to ``profile.alerts``.
    """
    n_rows = len(df)
    n_columns = df.shape[1]
    n_dupes = _count_duplicate_rows(df) if n_rows else 0
    pct_dupes = (n_dupes / n_rows * 100.0) if n_rows else 0.0
    try:
        memory_bytes = int(df.memory_usage(deep=True).sum())
    except Exception:  # pragma: no cover - defensive
        memory_bytes = 0

    columns = [_profile_column(str(name), df[name], top_n=top_n) for name in df.columns]

    return DatasetProfile(
        n_rows=n_rows,
        n_columns=n_columns,
        n_duplicate_rows=n_dupes,
        pct_duplicate_rows=round(pct_dupes, 4),
        memory_bytes=memory_bytes,
        columns=columns,
    )
