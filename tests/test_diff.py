"""Tests for the `datapeek diff` engine, terminal, JSON, HTML, and CLI."""

from __future__ import annotations

import json
import random
from pathlib import Path

import pandas as pd
import pytest

from datapeek.cli import run
from datapeek.diff import (
    DRIFT_MAJOR,
    DRIFT_MODERATE,
    DRIFT_NONE,
    diff_profiles,
    diff_to_dict,
)
from datapeek.diff_report import render_diff_html, write_diff_report
from datapeek.profiler import profile_dataframe


def _profile(df, *, path=None):
    p = profile_dataframe(df)
    if path:
        p.source_path = path
    return p


def _csv(tmp_path: Path, name: str, df: pd.DataFrame) -> str:
    path = tmp_path / name
    df.to_csv(path, index=False)
    return str(path)


# --------------------------------------------------------------------------- #
# Engine-level
# --------------------------------------------------------------------------- #

def test_identical_datasets_have_no_drift():
    rng = random.Random(0)
    rows = [{"x": rng.gauss(0, 1), "c": rng.choice(["a", "b", "c"])} for _ in range(500)]
    df = pd.DataFrame(rows)
    report = diff_profiles(_profile(df), _profile(df), df_a=df, df_b=df)
    assert report.added_columns == []
    assert report.removed_columns == []
    assert report.dtype_changes == []
    assert all(c.drift_severity == DRIFT_NONE for c in report.columns)


def test_added_and_removed_columns():
    a = pd.DataFrame({"x": [1, 2, 3], "y": [1.0, 2.0, 3.0]})
    b = pd.DataFrame({"x": [1, 2, 3], "z": ["a", "b", "c"]})
    report = diff_profiles(_profile(a), _profile(b), df_a=a, df_b=b)
    assert report.added_columns == ["z"]
    assert report.removed_columns == ["y"]


def test_dtype_change_flagged_as_major_drift():
    a = pd.DataFrame({"v": [1, 2, 3, 4, 5]})  # integer
    b = pd.DataFrame({"v": ["1", "2", "3", "4", "5"]})  # text
    report = diff_profiles(_profile(a), _profile(b), df_a=a, df_b=b)
    assert any(ch["name"] == "v" for ch in report.dtype_changes)
    cdiff = next(c for c in report.columns if c.name == "v")
    assert cdiff.semantic_changed is True
    assert cdiff.drift_severity == DRIFT_MAJOR


def test_numeric_drift_detected():
    rng = random.Random(0)
    a = pd.DataFrame({"x": [rng.gauss(0, 1) for _ in range(800)]})
    b = pd.DataFrame({"x": [rng.gauss(3, 1) for _ in range(800)]})  # mean shift
    report = diff_profiles(_profile(a), _profile(b), df_a=a, df_b=b)
    cdiff = next(c for c in report.columns if c.name == "x")
    assert cdiff.psi_kind == "numeric"
    assert cdiff.psi is not None and cdiff.psi > 0.25
    assert cdiff.drift_severity == DRIFT_MAJOR


def test_categorical_drift_detected():
    a = pd.DataFrame({"c": ["a"] * 400 + ["b"] * 400 + ["c"] * 200})
    b = pd.DataFrame({"c": ["a"] * 200 + ["b"] * 200 + ["c"] * 600})
    report = diff_profiles(_profile(a), _profile(b), df_a=a, df_b=b)
    cdiff = next(c for c in report.columns if c.name == "c")
    assert cdiff.psi_kind == "categorical"
    assert cdiff.psi is not None and cdiff.psi > 0.10


def test_null_rate_shift_flagged():
    a = pd.DataFrame({"v": [1, 2, 3, 4, 5] * 20})  # 0% null
    b_vals = [1, 2, 3, None, None] * 20  # 40% null
    b = pd.DataFrame({"v": b_vals})
    report = diff_profiles(_profile(a), _profile(b), df_a=a, df_b=b)
    cdiff = next(c for c in report.columns if c.name == "v")
    assert cdiff.null_shift_pp >= 30
    assert cdiff.drift_severity in (DRIFT_MODERATE, DRIFT_MAJOR)
    assert any("null rate shifted" in n for n in cdiff.notes)


def test_row_count_delta():
    a = pd.DataFrame({"x": list(range(100))})
    b = pd.DataFrame({"x": list(range(150))})
    report = diff_profiles(_profile(a), _profile(b), df_a=a, df_b=b)
    assert report.row_count_delta == 50
    assert report.row_count_pct_change is not None
    assert abs(report.row_count_pct_change - 50.0) < 1e-9


def test_summary_counts():
    a = pd.DataFrame({"x": list(range(100)), "y": list(range(100))})
    # remove y, change x distribution drastically, add z
    b = pd.DataFrame({"x": list(range(1000, 1100)), "z": ["a"] * 100})
    report = diff_profiles(_profile(a), _profile(b), df_a=a, df_b=b)
    s = report.summary()
    assert s["added_columns"] == 1
    assert s["removed_columns"] == 1
    assert s["shared_columns"] == 1


def test_psi_none_when_one_side_empty():
    a = pd.DataFrame({"v": [1, 2, 3, 4, 5]})
    b = pd.DataFrame({"v": [None, None, None, None, None]})
    report = diff_profiles(_profile(a), _profile(b), df_a=a, df_b=b)
    cdiff = next(c for c in report.columns if c.name == "v")
    # PSI not computable but null shift is huge -> at least moderate.
    assert cdiff.psi is None
    assert cdiff.drift_severity in (DRIFT_MODERATE, DRIFT_MAJOR)


def test_diff_to_dict_serializable():
    a = pd.DataFrame({"x": [1, 2, 3], "y": [1.0, 2.0, 3.0]})
    b = pd.DataFrame({"x": [1, 2, 3], "z": ["a", "b", "c"]})
    report = diff_profiles(_profile(a, path="a.csv"), _profile(b, path="b.csv"), df_a=a, df_b=b)
    payload = diff_to_dict(report)
    # Must round-trip through JSON.
    json.dumps(payload)
    assert payload["a"]["path"] == "a.csv"
    assert payload["b"]["path"] == "b.csv"
    assert "summary" in payload
    assert "schema" in payload


# --------------------------------------------------------------------------- #
# HTML report
# --------------------------------------------------------------------------- #

def test_diff_html_self_contained():
    a = pd.DataFrame({"x": list(range(100)), "y": list(range(100))})
    b = pd.DataFrame({"x": list(range(50, 150)), "z": ["a"] * 100})
    report = diff_profiles(_profile(a, path="a.csv"), _profile(b, path="b.csv"), df_a=a, df_b=b)
    html = render_diff_html(report)
    assert html.startswith("<!DOCTYPE html>")
    assert "</html>" in html
    assert "<script" not in html
    assert "cdn" not in html.lower()
    # Surfaces the things the user came for.
    assert "datapeek" in html.lower()
    assert "schema" in html.lower() or "drift" in html.lower()


def test_diff_html_escapes_column_names(tmp_path):
    a = pd.DataFrame({"<script>x</script>": [1, 2, 3]})
    b = pd.DataFrame({"<script>x</script>": [10, 20, 30]})
    report = diff_profiles(_profile(a), _profile(b), df_a=a, df_b=b)
    html = render_diff_html(report)
    assert "<script>x</script>" not in html
    assert "&lt;script&gt;x&lt;/script&gt;" in html


def test_diff_html_no_drift_message():
    a = pd.DataFrame({"x": list(range(100))})
    report = diff_profiles(_profile(a), _profile(a), df_a=a, df_b=a)
    html = render_diff_html(report)
    assert "No schema changes" in html
    assert "No drift" in html


def test_write_diff_report(tmp_path):
    a = pd.DataFrame({"x": list(range(50))})
    b = pd.DataFrame({"x": list(range(50, 100))})
    report = diff_profiles(_profile(a), _profile(b), df_a=a, df_b=b)
    out = tmp_path / "diff.html"
    write_diff_report(report, str(out))
    assert out.exists()
    assert "<svg" in out.read_text(encoding="utf-8") or "datapeek" in out.read_text(encoding="utf-8")


# --------------------------------------------------------------------------- #
# CLI end-to-end
# --------------------------------------------------------------------------- #

def test_cli_diff_basic_creates_report(tmp_path):
    a = _csv(tmp_path, "a.csv", pd.DataFrame({"x": list(range(100)), "y": list(range(100))}))
    b = _csv(tmp_path, "b.csv", pd.DataFrame({"x": list(range(100)), "z": ["c"] * 100}))
    out = tmp_path / "out.html"
    code = run(["diff", a, b, "-o", str(out), "-q"])
    assert code == 0
    assert out.exists()


def test_cli_diff_default_report_path(tmp_path):
    a = _csv(tmp_path, "a.csv", pd.DataFrame({"x": list(range(50))}))
    b = _csv(tmp_path, "b.csv", pd.DataFrame({"x": list(range(50))}))
    code = run(["diff", a, b, "-q"])
    assert code == 0
    assert Path(b + ".datapeek.diff.html").exists()


def test_cli_diff_json_stdout(tmp_path, capsys):
    a = _csv(tmp_path, "a.csv", pd.DataFrame({"x": list(range(50))}))
    b = _csv(tmp_path, "b.csv", pd.DataFrame({"x": list(range(50))}))
    code = run(["diff", a, b, "--json", "--no-html"])
    assert code == 0
    out = capsys.readouterr().out
    payload = json.loads(out)
    assert "summary" in payload
    assert "columns" in payload


def test_cli_diff_json_to_file(tmp_path):
    a = _csv(tmp_path, "a.csv", pd.DataFrame({"x": list(range(50))}))
    b = _csv(tmp_path, "b.csv", pd.DataFrame({"x": list(range(50))}))
    target = tmp_path / "d.json"
    code = run(["diff", a, b, "--json", str(target), "--no-html"])
    assert code == 0
    payload = json.loads(target.read_text(encoding="utf-8"))
    assert "summary" in payload


def test_cli_diff_fail_on_drift_schema(tmp_path):
    a = _csv(tmp_path, "a.csv", pd.DataFrame({"x": list(range(50)), "y": list(range(50))}))
    b = _csv(tmp_path, "b.csv", pd.DataFrame({"x": list(range(50))}))
    code = run(["diff", a, b, "--no-html", "-q", "--fail-on-drift"])
    assert code == 4  # schema change -> blocking


def test_cli_diff_fail_on_drift_distribution(tmp_path):
    rng = random.Random(0)
    a_df = pd.DataFrame({"x": [rng.gauss(0, 1) for _ in range(800)]})
    b_df = pd.DataFrame({"x": [rng.gauss(5, 1) for _ in range(800)]})
    a = _csv(tmp_path, "a.csv", a_df)
    b = _csv(tmp_path, "b.csv", b_df)
    code = run(["diff", a, b, "--no-html", "-q", "--fail-on-drift"])
    assert code == 4


def test_cli_diff_fail_on_drift_clean(tmp_path):
    df = pd.DataFrame({"x": list(range(100)), "c": ["a", "b"] * 50})
    a = _csv(tmp_path, "a.csv", df)
    b = _csv(tmp_path, "b.csv", df)
    code = run(["diff", a, b, "--no-html", "-q", "--fail-on-drift"])
    assert code == 0


def test_cli_diff_missing_file_errors(tmp_path):
    a = _csv(tmp_path, "a.csv", pd.DataFrame({"x": [1, 2, 3]}))
    code = run(["diff", a, "nope.csv", "--no-html", "-q"])
    assert code == 1


def test_cli_diff_invalid_bins(tmp_path, capsys):
    a = _csv(tmp_path, "a.csv", pd.DataFrame({"x": [1, 2, 3]}))
    b = _csv(tmp_path, "b.csv", pd.DataFrame({"x": [1, 2, 3]}))
    code = run(["diff", a, b, "--bins", "1", "--no-html", "-q"])
    assert code == 2


def test_cli_diff_help_shown(capsys):
    with pytest.raises(SystemExit):
        run(["diff", "--help"])
    out = capsys.readouterr().out
    assert "diff" in out.lower()
    assert "drift" in out.lower()


# --------------------------------------------------------------------------- #
# Backward compatibility: the old single-file UX must still work.
# --------------------------------------------------------------------------- #

def test_existing_profile_cli_unaffected(tmp_path):
    a = _csv(tmp_path, "data.csv", pd.DataFrame({"x": list(range(20))}))
    out = tmp_path / "p.html"
    code = run([a, "-o", str(out), "-q"])
    assert code == 0
    assert out.exists()
