"""Tests for the HTML report and SVG helpers."""

from __future__ import annotations

from datapeek.profiler import profile_dataframe
from datapeek.quality import detect_alerts
from datapeek.report import render_html, write_report
from datapeek.svg import hbar_svg, histogram_svg, ratio_bar_svg


def _full_profile(df):
    p = profile_dataframe(df)
    p.source_path = "test.csv"
    p.fmt = "csv"
    p.file_size = 1234
    p.total_rows = len(df)
    p.alerts = detect_alerts(p, df=df)
    return p


def test_render_html_is_self_contained(sample_df):
    p = _full_profile(sample_df)
    html = render_html(p)
    assert html.startswith("<!DOCTYPE html>")
    assert "</html>" in html
    # No external resources.
    assert "http://" not in html.replace("http://www.w3.org/2000/svg", "")
    assert "<script" not in html
    assert "cdn" not in html.lower()
    # Inline SVG present.
    assert "<svg" in html


def test_render_html_contains_columns(sample_df):
    p = _full_profile(sample_df)
    html = render_html(p)
    for col in sample_df.columns:
        assert col in html


def test_render_html_contains_alerts(sample_df):
    p = _full_profile(sample_df)
    html = render_html(p)
    assert "Data quality" in html


def test_write_report(tmp_path, sample_df):
    p = _full_profile(sample_df)
    out = tmp_path / "r.html"
    write_report(p, str(out))
    assert out.exists()
    text = out.read_text(encoding="utf-8")
    assert "datapeek" in text
    assert len(text) > 1000


def test_escaping_prevents_injection(tmp_path):
    import pandas as pd

    df = pd.DataFrame({"<script>evil</script>": ["a", "b"], "x": [1, 2]})
    p = _full_profile(df)
    html = render_html(p)
    assert "<script>evil" not in html
    assert "&lt;script&gt;evil" in html


def test_sample_banner_present():
    import pandas as pd

    df = pd.DataFrame({"x": range(10)})
    p = profile_dataframe(df)
    p.sampled = True
    p.total_rows = 1000
    p.alerts = []
    html = render_html(p)
    assert "sample" in html.lower()


def test_histogram_svg():
    svg = histogram_svg([0, 1, 2, 3], [5, 10, 3])
    assert svg.startswith("<svg")
    assert "<rect" in svg


def test_hbar_svg():
    svg = hbar_svg([("apple", 10), ("banana", 4)])
    assert "<svg" in svg
    assert "apple" in svg


def test_ratio_bar_svg_clamps():
    svg = ratio_bar_svg(150)
    assert "<svg" in svg
    svg2 = ratio_bar_svg(-5)
    assert "<svg" in svg2


def test_empty_chart_handled():
    svg = histogram_svg([], [])
    assert "<svg" in svg
