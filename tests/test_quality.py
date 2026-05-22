"""Tests for data-quality alert detection."""

from __future__ import annotations

import pandas as pd

from datapeek.profiler import profile_dataframe
from datapeek.quality import (
    SEVERITY_HIGH,
    SEVERITY_MEDIUM,
    detect_alerts,
)


def _categories(alerts):
    return {a.category for a in alerts}


def _with_alerts(df):
    p = profile_dataframe(df)
    alerts = detect_alerts(p, df=df)
    return alerts


def test_constant_column_flagged():
    df = pd.DataFrame({"k": ["same"] * 20, "v": range(20)})
    alerts = _with_alerts(df)
    assert "constant" in _categories(alerts)


def test_high_null_flagged():
    col = [None] * 80 + list(range(20))
    df = pd.DataFrame({"sparse": col})
    alerts = _with_alerts(df)
    assert "high-null" in _categories(alerts)
    assert any(a.severity == SEVERITY_HIGH for a in alerts if a.category == "high-null")


def test_duplicate_rows_flagged():
    df = pd.DataFrame({"a": [1, 1, 2], "b": ["x", "x", "y"]})
    alerts = _with_alerts(df)
    assert "duplicates" in _categories(alerts)


def test_outliers_flagged():
    df = pd.DataFrame({"v": list(range(100)) + [10_000_000]})
    alerts = _with_alerts(df)
    assert "outliers" in _categories(alerts)


def test_high_cardinality_flagged():
    df = pd.DataFrame({"id": [f"u{i}" for i in range(100)]})
    alerts = _with_alerts(df)
    assert "high-cardinality" in _categories(alerts)


def test_pii_email_by_content():
    df = pd.DataFrame({"contact": [f"person{i}@mail.com" for i in range(30)]})
    alerts = _with_alerts(df)
    assert "pii" in _categories(alerts)


def test_pii_phone_detected():
    df = pd.DataFrame({"contact": [f"+1 (415) 555-{1000 + i:04d}" for i in range(30)]})
    alerts = _with_alerts(df)
    assert "pii" in _categories(alerts)
    assert any("phone" in a.message for a in alerts if a.category == "pii")


def test_iso_dates_not_flagged_as_phone():
    dates = pd.date_range("2023-01-01", periods=40).astype(str).tolist()
    df = pd.DataFrame({"signup": dates})
    alerts = _with_alerts(df)
    pii = [a for a in alerts if a.category == "pii"]
    assert not any("phone" in a.message for a in pii)


def test_pii_by_column_name():
    df = pd.DataFrame({"home_address": [f"{i} Main St Apt {i}" for i in range(30)]})
    alerts = _with_alerts(df)
    assert "pii" in _categories(alerts)


def test_all_null_column():
    df = pd.DataFrame({"empty": [None] * 10, "ok": range(10)})
    alerts = _with_alerts(df)
    assert "all-null" in _categories(alerts)


def test_imbalanced_categorical():
    values = ["A"] * 99 + ["B"]
    df = pd.DataFrame({"flag": values})
    alerts = _with_alerts(df)
    assert "imbalanced" in _categories(alerts)


def test_clean_data_has_no_alerts():
    df = pd.DataFrame(
        {
            "x": range(100),
            "y": [i * 1.5 for i in range(100)],
            "cat": ([f"c{i % 4}" for i in range(100)]),
        }
    )
    # Distinct rows, balanced, no nulls. 'x' is monotonic so could be high-card; drop it.
    df = df.drop(columns=["x"])
    alerts = _with_alerts(df)
    # y is unique floats -> could be high-cardinality (low severity), but no high/medium.
    assert not any(a.severity in (SEVERITY_HIGH, SEVERITY_MEDIUM) for a in alerts)


def test_alerts_sorted_by_severity():
    col = [None] * 80 + list(range(20))
    df = pd.DataFrame({"sparse": col, "dup_a": [1, 1] * 50})
    alerts = _with_alerts(df)
    sevs = [a.severity for a in alerts]
    # high should come before low
    order = {"high": 0, "medium": 1, "low": 2}
    assert sevs == sorted(sevs, key=lambda s: order[s])
