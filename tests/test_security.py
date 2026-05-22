"""Security regression tests.

Headline risk: stored/HTML XSS in the generated report. A malicious dataset must
never be able to inject live script or break out of the report markup. These
tests assert that every data-derived sink (column names, categorical/text values,
nested-JSON cells, datetime bounds, alert messages) is HTML-escaped, plus a few
robustness/hardening checks (CLI argument validation, SVG color validation).
"""

from __future__ import annotations

import pandas as pd

from datapeek.cli import run
from datapeek.profiler import profile_dataframe
from datapeek.quality import detect_alerts
from datapeek.report import render_html
from datapeek.svg import _safe_color, hbar_svg, histogram_svg, ratio_bar_svg

# A spread of payloads covering tag injection, </script> / </style> breakouts,
# event handlers, and HTML-attribute breakouts.
_PAYLOADS = [
    "<script>alert(1)</script>",
    "</script><svg onload=alert(2)>",
    "</style><script>alert(3)</script>",
    '"><img src=x onerror=alert(4)>',
    "' onmouseover='alert(5)",
    '" onmouseover="alert(6)',
]

# Raw tag-openings that must never appear unescaped (data payloads always carry
# their own '<', which must render as '&lt;'). The report itself contains no
# <script>, <img>, or <svg onload>; its only legitimate tag from this set is the
# single <style> CSS block.
_FORBIDDEN_RAW_TAGS = ["<script", "</script>", "<img", "<svg onload", "<iframe"]


def _assert_no_live_payload(html_text: str) -> None:
    # 1. No payload renders its '<' raw — every dangerous tag must be escaped.
    for tag in _FORBIDDEN_RAW_TAGS:
        assert tag not in html_text, f"unescaped {tag!r} present in report"
    # 2. Each literal payload must be entity-escaped, never present verbatim.
    #    (Verbatim presence would mean a successful breakout: an unescaped '<',
    #    '"', or "'" capable of escaping its HTML/attribute context.)
    for payload in _PAYLOADS:
        assert payload not in html_text, f"verbatim (unescaped) payload in report: {payload!r}"
    # 3. The only legitimate style block is the report's own CSS: exactly one each.
    assert html_text.count("<style>") == 1, "injected <style> tag in report"
    assert html_text.count("</style>") == 1, "injected </style> tag in report"


def _full_profile(df: pd.DataFrame):
    p = profile_dataframe(df)
    p.alerts = detect_alerts(p, df=df)
    return p


def test_xss_in_column_names_is_escaped():
    df = pd.DataFrame({p: [1, 2, 3] for p in _PAYLOADS})
    html_text = render_html(_full_profile(df))
    _assert_no_live_payload(html_text)
    assert "&lt;script&gt;" in html_text


def test_xss_in_categorical_values_is_escaped():
    # Repeated values become "top values" rendered as SVG hbar labels + <title>.
    col = [_PAYLOADS[0]] * 10 + [_PAYLOADS[3]] * 10 + ["safe"] * 5
    df = pd.DataFrame({"cat": col})
    html_text = render_html(_full_profile(df))
    _assert_no_live_payload(html_text)
    assert "&lt;script&gt;" in html_text


def test_xss_in_text_values_is_escaped():
    df = pd.DataFrame({"notes": [p + " " + "x" * 60 for p in _PAYLOADS]})
    html_text = render_html(_full_profile(df))
    _assert_no_live_payload(html_text)


def test_xss_in_nested_json_cells_is_escaped():
    # List/dict cells (from nested JSON) are stringified for profiling.
    df = pd.DataFrame({"nested": [["<script>a</script>"], {"k": "</style><b>"}, [1]]})
    html_text = render_html(_full_profile(df))
    _assert_no_live_payload(html_text)


def test_xss_in_source_path_and_fmt_is_escaped():
    df = pd.DataFrame({"x": [1, 2, 3]})
    p = _full_profile(df)
    p.source_path = "</title><script>alert(1)</script>"
    p.fmt = '"><svg onload=alert(2)>'
    html_text = render_html(p)
    _assert_no_live_payload(html_text)


def test_attribute_breakout_in_column_name_is_escaped():
    # Column name is placed in title="..." — quotes must be escaped.
    df = pd.DataFrame({'" onmouseover="alert(1)': [1, 2, 3]})
    html_text = render_html(_full_profile(df))
    _assert_no_live_payload(html_text)
    assert "&quot;" in html_text


def test_end_to_end_cli_report_escapes_payloads(tmp_path):
    """Write a CSV full of payloads, run the CLI, scan the report file."""
    rows = ["a,b,c"]
    rows.append("<script>alert(1)</script>,normal,first")
    for i in range(20):
        rows.append(f"</style><script>steal{i}</script>,cat{i % 3},<img src=x onerror=go({i})>")
    src = tmp_path / "xss.csv"
    src.write_text("\n".join(rows), encoding="utf-8")
    out = tmp_path / "report.html"

    code = run([str(src), "-o", str(out), "-q"])
    assert code == 0
    html_text = out.read_text(encoding="utf-8")
    _assert_no_live_payload(html_text)
    assert "&lt;script&gt;" in html_text


# --- CLI argument validation (robustness) ---


def _tiny_csv(tmp_path) -> str:
    p = tmp_path / "t.csv"
    p.write_text("a,b\n1,x\n2,y\n3,z\n", encoding="utf-8")
    return str(p)


def test_negative_sample_is_rejected_cleanly(tmp_path):
    code = run([_tiny_csv(tmp_path), "--sample", "-5", "--no-html", "-q"])
    assert code == 2


def test_negative_head_is_rejected_cleanly(tmp_path):
    code = run([_tiny_csv(tmp_path), "--head", "-1", "--no-html", "-q"])
    assert code == 2


def test_nonpositive_top_is_rejected_cleanly(tmp_path):
    code = run([_tiny_csv(tmp_path), "--top", "0", "--no-html", "-q"])
    assert code == 2


def test_multichar_delimiter_is_rejected_cleanly(tmp_path):
    code = run([_tiny_csv(tmp_path), "--delimiter", "", "--no-html", "-q"])
    assert code == 2


# --- SVG color hardening (defense-in-depth) ---


def test_safe_color_accepts_valid_colors():
    assert _safe_color("#fff") == "#fff"
    assert _safe_color("#4f8cff") == "#4f8cff"
    assert _safe_color("rgb(10, 20, 30)") == "rgb(10, 20, 30)"
    assert _safe_color("red") == "red"


def test_safe_color_rejects_injection():
    bad = '#fff" onload="alert(1)'
    assert _safe_color(bad) != bad
    assert 'onload' not in _safe_color(bad)
    assert _safe_color('"><script>') == "#000000"


def test_svg_helpers_drop_malicious_colors():
    payload = '"><script>alert(1)</script>'
    for svg in (
        histogram_svg([0, 1, 2], [3, 4], bar=payload, axis=payload),
        hbar_svg([("a", 1)], bar=payload, text=payload, track=payload),
        ratio_bar_svg(50, fill=payload, track=payload),
    ):
        assert "<script>" not in svg
        assert "alert(1)" not in svg
