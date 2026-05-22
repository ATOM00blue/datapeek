"""Self-contained HTML report generation.

The output is a single ``.html`` file with no external CSS/JS/CDN dependencies —
charts are inline SVG. It opens offline and is small (tens of KB).
"""

from __future__ import annotations

import datetime as _dt
import html

from datapeek import __version__
from datapeek.io import human_size
from datapeek.profiler import (
    TYPE_BOOLEAN,
    TYPE_CATEGORICAL,
    TYPE_DATETIME,
    TYPE_EMPTY,
    TYPE_INTEGER,
    TYPE_NUMERIC,
    TYPE_TEXT,
    ColumnProfile,
    DatasetProfile,
)
from datapeek.quality import (
    SEVERITY_HIGH,
    SEVERITY_LOW,
    SEVERITY_MEDIUM,
    Alert,
)
from datapeek.svg import hbar_svg, histogram_svg, ratio_bar_svg

ACCENT = "#4f8cff"

_TYPE_COLORS = {
    TYPE_NUMERIC: "#2f855a",
    TYPE_INTEGER: "#2f855a",
    TYPE_BOOLEAN: "#805ad5",
    TYPE_DATETIME: "#dd6b20",
    TYPE_CATEGORICAL: "#3182ce",
    TYPE_TEXT: "#718096",
    TYPE_EMPTY: "#a0aec0",
}

_SEVERITY_COLORS = {
    SEVERITY_HIGH: "#e53e3e",
    SEVERITY_MEDIUM: "#dd6b20",
    SEVERITY_LOW: "#3182ce",
}


def _e(text) -> str:
    return html.escape(str(text))


def _num(value, default: str = "—") -> str:
    if value is None:
        return default
    try:
        f = float(value)
    except (TypeError, ValueError):
        return _e(value)
    if f == int(f) and abs(f) < 1e15:
        return f"{int(f):,}"
    return f"{f:,.4g}"


def render_html(profile: DatasetProfile) -> str:
    """Return a complete, self-contained HTML document for ``profile``."""
    title = profile.source_path or "dataset"
    generated = _dt.datetime.now().strftime("%Y-%m-%d %H:%M")

    parts: list[str] = []
    parts.append(_HEAD.format(title=_e(title)))
    parts.append('<div class="wrap">')
    parts.append(_header_html(profile, generated))
    parts.append(_overview_html(profile))
    parts.append(_alerts_html(profile.alerts))
    parts.append('<h2 class="section">Columns</h2>')
    parts.append('<div class="cols">')
    for col in profile.columns:
        parts.append(_column_card_html(col, profile.n_rows))
    parts.append("</div>")
    parts.append(_footer_html())
    parts.append("</div></body></html>")
    return "".join(parts)


def _header_html(profile: DatasetProfile, generated: str) -> str:
    sample_banner = ""
    if profile.sampled:
        sample_banner = (
            f'<div class="banner">Profiled a random sample of '
            f"<b>{profile.n_rows:,}</b> rows"
            + (f" out of <b>{profile.total_rows:,}</b>" if profile.total_rows else "")
            + ". Statistics are estimates.</div>"
        )
    return f"""
    <header>
      <div class="logo">data<span>peek</span></div>
      <h1>{_e(profile.source_path or "dataset")}</h1>
      <div class="meta">
        <span>{profile.n_rows:,} rows</span>
        <span>{profile.n_columns:,} columns</span>
        <span>{_e(profile.fmt or "")}</span>
        {f'<span>{_e(human_size(profile.file_size))}</span>' if profile.file_size else ""}
        <span>generated {generated}</span>
      </div>
      {sample_banner}
    </header>"""


def _overview_html(profile: DatasetProfile) -> str:
    breakdown = profile.dtype_breakdown()
    chips = "".join(
        f'<span class="chip" style="--c:{_TYPE_COLORS.get(t, "#718096")}">'
        f"{_e(t)} · {n}</span>"
        for t, n in sorted(breakdown.items(), key=lambda kv: -kv[1])
    )
    cells = [
        ("Rows", f"{profile.n_rows:,}"),
        ("Columns", f"{profile.n_columns:,}"),
        ("Duplicate rows", f"{profile.n_duplicate_rows:,} ({profile.pct_duplicate_rows:.1f}%)"),
        ("Memory", human_size(profile.memory_bytes)),
        ("Alerts", f"{len(profile.alerts)}"),
    ]
    stat_html = "".join(
        f'<div class="stat"><div class="k">{_e(k)}</div><div class="v">{_e(v)}</div></div>'
        for k, v in cells
    )
    return f"""
    <section class="overview">
      <div class="stats">{stat_html}</div>
      <div class="chips">{chips}</div>
    </section>"""


def _alerts_html(alerts: list[Alert]) -> str:
    if not alerts:
        return (
            '<section class="alerts ok"><h2 class="section">Data quality</h2>'
            '<div class="noalert">No data-quality issues detected. ✓</div></section>'
        )
    rows = []
    for a in alerts:
        color = _SEVERITY_COLORS.get(a.severity, "#718096")
        rows.append(
            f'<div class="alert" style="--c:{color}">'
            f'<span class="sev">{_e(a.severity)}</span>'
            f'<span class="cat">{_e(a.category)}</span>'
            f'<span class="msg">{_e(a.message)}</span></div>'
        )
    return (
        '<section class="alerts"><h2 class="section">'
        f"Data quality <small>({len(alerts)} issue(s))</small></h2>" + "".join(rows) + "</section>"
    )


def _column_card_html(col: ColumnProfile, n_rows: int) -> str:
    color = _TYPE_COLORS.get(col.semantic_type, "#718096")
    chart = _column_chart_html(col)
    stats = _column_stats_html(col)
    null_bar = ratio_bar_svg(col.pct_missing, fill="#e53e3e")
    uniq_bar = ratio_bar_svg(col.pct_unique, fill=ACCENT)
    return f"""
    <div class="card">
      <div class="card-head">
        <div class="cname" title="{_e(col.name)}">{_e(col.name)}</div>
        <span class="badge" style="--c:{color}">{_e(col.semantic_type)}</span>
      </div>
      <div class="bars">
        <div class="barrow"><span>null</span>{null_bar}<b>{col.pct_missing:.1f}%</b></div>
        <div class="barrow"><span>unique</span>{uniq_bar}<b>{col.n_unique:,}</b></div>
      </div>
      <div class="chart">{chart}</div>
      <div class="kv">{stats}</div>
    </div>"""


def _column_chart_html(col: ColumnProfile) -> str:
    if col.histogram is not None:
        edges, counts = col.histogram
        return histogram_svg(edges, counts, bar=ACCENT)
    if col.top_values:
        items = [(str(v), c) for v, c in col.top_values[:8]]
        if all(c == 0 for _, c in items):
            # datetime min/max display rows
            return "".join(f'<div class="dtline">{_e(v)}</div>' for v, _ in items)
        return hbar_svg(items, bar=ACCENT)
    return '<div class="nochart">no distribution</div>'


def _column_stats_html(col: ColumnProfile) -> str:
    pairs = []
    if col.is_numeric():
        pairs += [
            ("min", _num(col.minimum)),
            ("max", _num(col.maximum)),
            ("mean", _num(col.mean)),
            ("median", _num(col.median)),
            ("std", _num(col.std)),
            ("zeros", _num(col.zeros)),
        ]
        if col.n_outliers:
            pairs.append(("outliers", f"{col.n_outliers:,}"))
    elif col.semantic_type in (TYPE_CATEGORICAL, TYPE_TEXT, TYPE_BOOLEAN):
        pairs += [
            ("count", _num(col.count)),
            ("distinct", _num(col.n_unique)),
        ]
        if col.mean_length is not None:
            pairs += [
                ("min len", _num(col.min_length)),
                ("max len", _num(col.max_length)),
                ("avg len", _num(col.mean_length)),
            ]
    else:
        pairs += [("count", _num(col.count)), ("distinct", _num(col.n_unique))]
    pairs.append(("dtype", _e(col.dtype)))
    return "".join(
        f'<span class="kvitem"><i>{_e(k)}</i>{v}</span>' for k, v in pairs
    )


def _footer_html() -> str:
    return (
        f'<footer>Generated by <a href="https://github.com/ATOM00blue/datapeek">'
        f"datapeek v{__version__}</a> — a fast, lean data profiler.</footer>"
    )


_HEAD = """<!DOCTYPE html>
<html lang="en"><head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="generator" content="datapeek">
<title>datapeek · {title}</title>
<style>
:root {{
  --bg:#f6f8fc; --card:#ffffff; --ink:#1f2933; --muted:#667085;
  --line:#e3e9f2; --accent:#4f8cff;
}}
* {{ box-sizing:border-box; }}
body {{
  margin:0; background:var(--bg); color:var(--ink);
  font:14px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,sans-serif;
}}
.wrap {{ max-width:1180px; margin:0 auto; padding:28px 20px 60px; }}
header h1 {{ font-size:20px; margin:6px 0 10px; word-break:break-all; }}
.logo {{ font-size:13px; font-weight:700; letter-spacing:.5px; color:var(--muted); text-transform:uppercase; }}
.logo span {{ color:var(--accent); }}
.meta {{ display:flex; flex-wrap:wrap; gap:14px; color:var(--muted); font-size:12.5px; }}
.banner {{ margin-top:12px; padding:10px 14px; background:#fff7ed; border:1px solid #fed7aa;
  border-radius:8px; color:#9a3412; font-size:13px; }}
.section {{ font-size:15px; margin:30px 0 12px; padding-bottom:6px; border-bottom:1px solid var(--line); }}
.section small {{ color:var(--muted); font-weight:400; }}
.overview {{ margin-top:18px; }}
.stats {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(150px,1fr)); gap:12px; }}
.stat {{ background:var(--card); border:1px solid var(--line); border-radius:10px; padding:12px 14px; }}
.stat .k {{ font-size:12px; color:var(--muted); }}
.stat .v {{ font-size:18px; font-weight:650; margin-top:2px; }}
.chips {{ display:flex; flex-wrap:wrap; gap:8px; margin-top:14px; }}
.chip {{ font-size:12px; padding:3px 10px; border-radius:20px; color:#fff; background:var(--c); }}
.alerts .alert {{ display:grid; grid-template-columns:74px 120px 1fr; gap:10px; align-items:center;
  background:var(--card); border:1px solid var(--line); border-left:4px solid var(--c);
  border-radius:8px; padding:9px 12px; margin-bottom:7px; }}
.alert .sev {{ font-size:11px; font-weight:700; text-transform:uppercase; color:var(--c); }}
.alert .cat {{ font-size:12px; color:var(--muted); font-family:ui-monospace,SFMono-Regular,Menlo,monospace; }}
.alert .msg {{ font-size:13px; }}
.noalert {{ background:#f0fdf4; border:1px solid #bbf7d0; color:#166534; padding:12px 14px;
  border-radius:8px; }}
.cols {{ display:grid; grid-template-columns:repeat(auto-fill,minmax(330px,1fr)); gap:14px; }}
.card {{ background:var(--card); border:1px solid var(--line); border-radius:12px; padding:14px; }}
.card-head {{ display:flex; align-items:center; justify-content:space-between; gap:8px; }}
.cname {{ font-weight:650; font-size:14px; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }}
.badge {{ font-size:11px; padding:2px 9px; border-radius:6px; color:#fff; background:var(--c);
  flex:none; }}
.bars {{ margin:12px 0 6px; }}
.barrow {{ display:flex; align-items:center; gap:8px; font-size:12px; color:var(--muted); margin:4px 0; }}
.barrow span {{ width:46px; flex:none; }}
.barrow b {{ margin-left:auto; color:var(--ink); font-weight:600; }}
.chart {{ margin:10px 0; min-height:24px; }}
.chart svg {{ max-width:100%; height:auto; }}
.dtline {{ font-family:ui-monospace,SFMono-Regular,Menlo,monospace; font-size:12px; color:var(--muted); }}
.nochart {{ font-size:12px; color:var(--muted); padding:6px 0; }}
.kv {{ display:flex; flex-wrap:wrap; gap:6px 14px; border-top:1px solid var(--line); padding-top:10px;
  margin-top:6px; font-size:12.5px; }}
.kvitem i {{ color:var(--muted); font-style:normal; margin-right:5px; }}
footer {{ margin-top:36px; padding-top:16px; border-top:1px solid var(--line); color:var(--muted);
  font-size:12.5px; text-align:center; }}
footer a {{ color:var(--accent); text-decoration:none; }}
</style>
</head><body>
"""


def write_report(profile: DatasetProfile, path: str) -> str:
    """Render and write the report to ``path``; return the path."""
    html_text = render_html(profile)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(html_text)
    return path
