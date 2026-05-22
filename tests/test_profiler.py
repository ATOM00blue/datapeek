"""Tests for the profiling engine."""

from __future__ import annotations

import numpy as np
import pandas as pd

from datapeek.profiler import (
    TYPE_BOOLEAN,
    TYPE_CATEGORICAL,
    TYPE_DATETIME,
    TYPE_EMPTY,
    TYPE_INTEGER,
    TYPE_NUMERIC,
    TYPE_TEXT,
    profile_dataframe,
)


def _col(profile, name):
    return next(c for c in profile.columns if c.name == name)


def test_basic_shape(sample_df):
    p = profile_dataframe(sample_df)
    assert p.n_columns == sample_df.shape[1]
    assert p.n_rows == len(sample_df)
    assert len(p.columns) == sample_df.shape[1]


def test_duplicate_detection(sample_df):
    p = profile_dataframe(sample_df)
    assert p.n_duplicate_rows >= 1


def test_null_counts(sample_df):
    p = profile_dataframe(sample_df)
    age = _col(p, "age")
    assert age.n_missing > 0
    assert 0 < age.pct_missing < 100


def test_numeric_stats():
    df = pd.DataFrame({"x": [1, 2, 3, 4, 5]})
    p = profile_dataframe(df)
    x = _col(p, "x")
    assert x.semantic_type in (TYPE_INTEGER, TYPE_NUMERIC)
    assert x.minimum == 1
    assert x.maximum == 5
    assert x.mean == 3
    assert x.median == 3
    assert x.histogram is not None


def test_outlier_detection():
    data = list(range(100)) + [100000]
    df = pd.DataFrame({"v": data})
    p = profile_dataframe(df)
    v = _col(p, "v")
    assert v.n_outliers >= 1
    assert v.outlier_high is not None


def test_no_outliers_on_uniform():
    df = pd.DataFrame({"v": [5] * 50})
    p = profile_dataframe(df)
    v = _col(p, "v")
    assert v.n_outliers == 0


def test_categorical_top_values():
    df = pd.DataFrame({"c": ["a", "a", "b", "c", "a", "b"]})
    p = profile_dataframe(df)
    c = _col(p, "c")
    assert c.semantic_type == TYPE_CATEGORICAL
    assert c.top_values[0] == ("a", 3)


def test_boolean_type():
    df = pd.DataFrame({"b": [True, False, True, True]})
    p = profile_dataframe(df)
    assert _col(p, "b").semantic_type == TYPE_BOOLEAN


def test_datetime_type():
    df = pd.DataFrame({"d": pd.to_datetime(["2020-01-01", "2021-06-15", "2022-12-31"])})
    p = profile_dataframe(df)
    assert _col(p, "d").semantic_type == TYPE_DATETIME


def test_empty_column():
    df = pd.DataFrame({"e": [None, None, None]})
    p = profile_dataframe(df)
    e = _col(p, "e")
    assert e.semantic_type == TYPE_EMPTY
    assert e.pct_missing == 100.0


def test_text_type():
    df = pd.DataFrame({"t": [f"a long unique sentence number {i} here padded" for i in range(60)]})
    p = profile_dataframe(df)
    assert _col(p, "t").semantic_type == TYPE_TEXT


def test_unique_count():
    df = pd.DataFrame({"u": [1, 1, 2, 3, 3, 3]})
    p = profile_dataframe(df)
    assert _col(p, "u").n_unique == 3


def test_empty_dataframe():
    df = pd.DataFrame({"a": pd.Series([], dtype="float64")})
    p = profile_dataframe(df)
    assert p.n_rows == 0
    assert p.n_duplicate_rows == 0


def test_nan_inf_safe():
    df = pd.DataFrame({"x": [1.0, 2.0, np.inf, -np.inf, np.nan]})
    p = profile_dataframe(df)
    x = _col(p, "x")
    # Should not raise and stats are finite or None.
    for val in (x.minimum, x.maximum, x.mean):
        assert val is None or np.isfinite(val)


def test_dtype_breakdown(sample_df):
    p = profile_dataframe(sample_df)
    breakdown = p.dtype_breakdown()
    assert sum(breakdown.values()) == p.n_columns


def test_unhashable_json_cells_duplicates():
    df = pd.DataFrame({"tags": [["a", "b"], ["a", "b"], ["c"]]})
    p = profile_dataframe(df)
    # Stringify path should kick in; duplicates counted without raising.
    assert p.n_duplicate_rows >= 1
