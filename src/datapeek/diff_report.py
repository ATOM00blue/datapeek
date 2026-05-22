"""Self-contained HTML report for a :class:`DiffReport`.

Same design philosophy as the main report: one file, no JS, no CDN, inline
SVG. Reuses the report.py stylesheet for visual consistency, with a few
diff-specific additions.
"""

from __future__ import annotations

import datetime as _dt
import html

from datapeek import __version__
from datapeek.diff import (
    DRIFT_MAJOR,
    DRIFT_MINOR,
    DRIFT_MODERATE,
    DRIFT_NONE,
    ColumnDiff,
    DiffReport,
)

_DRIFT_COLORS = {
    DRIFT_MAJOR: "#e53e3e",
    DRIFT_MODERATE: "#dd6b20",
    DRIFT_MINOR: "#3182ce",
    DRIFT_NONE: "#a0aec0",
}


def _e(text) -> str:
    return html.escape(str(text))


def render_diff_html(report: DiffReport) -> str:
    """Return a complete, self-contained HTML document for ``report``."""
    title = f"{report.a_path or 'A'}  vs  {report.b_path or 'B'}"
    generated = _dt.datetime.now().strftime("%Y-%m-%d %H:%M")

    parts: list[str] = []
    parts.append(_HEAD.format(title=_e(title)))
    parts.append('<div class="wrap">')
    parts.append(_header_html(report, generated))
    parts.append(_summary_html(report))
    parts.append(_schema_html(report))
    parts.append(_columns_html(report))
    parts.append(_footer_html())
    parts.append("</div></body></html>")
    return "".join(parts)


def write_diff_report(report: DiffReport, path: str) -> str:
    """Render and write the diff report to ``path``; return the path."""
    html_text = render_diff_html(report)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(html_text)
    return path


def _header_html(report: DiffReport, generated: str) -> str:
    pct = ""
    if report.row_count_pct_change is not None:
        pct = f" <span class=\"muted\">({report.row_count_pct_change:+.1f}%)</span>"
    return f"""
    <header>
      <div class="logo">data<span>peek</span> diff</div>
      <h1><span class="ab">A</span> {_e(report.a_path or 'A')}<br>
          <span class="ab">B</span> {_e(report.b_path or 'B')}</h1>
      <div class="meta">
        <span>{report.a_rows:,} -&gt; {report.b_rows:,} rows
              ({report.row_count_delta:+,}){pct}</span>
        <span>{report.a_cols:,} -&gt; {report.b_cols:,} columns</span>
        <span>generated {_e(generated)}</span>
      </div>
    </header>"""


def _summary_html(report: DiffReport) -> str:
    s = report.summary()
    cells = [
        ("Added columns", str(s["added_columns"]), "#2f855a" if s["added_columns"] else None),
        ("Removed columns", str(s["removed_columns"]), "#e53e3e" if s["removed_columns"] else None),
        ("Dtype changes", str(s["dtype_changes"]), "#dd6b20" if s["dtype_changes"] else None),
        ("Major drift", str(s["drift_major"]), _DRIFT_COLORS[DRIFT_MAJOR] if s["drift_major"] else None),
        ("Moderate drift", str(s["drift_moderate"]), _DRIFT_COLORS[DRIFT_MODERATE] if s["drift_moderate"] else None),
        ("Stable", str(s["drift_none"] + s["drift_minor"]), None),
    ]
    bits = []
    for k, v, color in cells:
        style = f' style="--c:{color}"' if color else ""
        cls = "stat colored" if color else "stat"
        bits.append(
            f'<div class="{cls}"{style}><div class="k">{_e(k)}</div>'
            f'<div class="v">{_e(v)}</div></div>'
        )
    return f"""
    <section class="overview">
      <div class="stats">{''.join(bits)}</div>
    </section>"""


def _schema_html(report: DiffReport) -> str:
    if not (report.added_columns or report.removed_columns or report.dtype_changes):
        return (
            '<section><h2 class="section">Schema</h2>'
            '<div class="noalert">No schema changes. ✓</div></section>'
        )
    rows = []
    for name in report.added_columns:
        rows.append(_schema_row("added", "#2f855a", name, "new column in B"))
    for name in report.removed_columns:
        rows.append(_schema_row("removed", "#e53e3e", name, "missing in B"))
    for ch in report.dtype_changes:
        detail = f"{_e(ch['dtype_a'])} &rarr; {_e(ch['dtype_b'])}"
        if ch["semantic_a"] != ch["semantic_b"]:
            detail += (
                f" <span class=\"muted\">({_e(ch['semantic_a'])} &rarr; "
                f"{_e(ch['semantic_b'])})</span>"
            )
        rows.append(_schema_row("dtype", "#dd6b20", ch["name"], detail))
    return (
        f'<section><h2 class="section">Schema changes '
        f"<small>({len(rows)})</small></h2>" + "".join(rows) + "</section>"
    )


def _schema_row(kind: str, color: str, name: str, detail: str) -> str:
    return (
        f'<div class="alert" style="--c:{color}">'
        f'<span class="sev">{_e(kind)}</span>'
        f'<span class="cat">{_e(name)}</span>'
        f'<span class="msg">{detail}</span></div>'
    )


def _columns_html(report: DiffReport) -> str:
    drifting = [c for c in report.columns if c.drift_severity != DRIFT_NONE or c.semantic_changed]
    if not drifting:
        return (
            '<section><h2 class="section">Drift</h2>'
            '<div class="noalert">No drift on shared columns. ✓</div></section>'
        )
    cards = "".join(_column_card_html(c) for c in drifting)
    return (
        '<section><h2 class="section">'
        f"Column drift <small>({len(drifting)} of {len(report.columns)} shared)</small></h2>"
        f'<div class="cols">{cards}</div></section>'
    )


def _column_card_html(c: ColumnDiff) -> str:
    color = _DRIFT_COLORS.get(c.drift_severity, "#a0aec0")
    psi = "—" if c.psi is None else f"{c.psi:.3f}"
    notes_html = (
        '<ul class="notes">' + "".join(f"<li>{_e(n)}</li>" for n in c.notes) + "</ul>"
        if c.notes
        else ""
    )
    return f"""
    <div class="card">
      <div class="card-head">
        <div class="cname" title="{_e(c.name)}">{_e(c.name)}</div>
        <span class="badge" style="--c:{color}">{_e(c.drift_severity)}</span>
      </div>
      <div class="kv">
        <span class="kvitem"><i>type</i>{_e(c.semantic_type)}</span>
        <span class="kvitem"><i>PSI</i>{_e(psi)}</span>
        <span class="kvitem"><i>kind</i>{_e(c.psi_kind or "—")}</span>
      </div>
      <div class="kv">
        <span class="kvitem"><i>null A&rarr;B</i>
          {c.null_pct_a:.1f}% &rarr; {c.null_pct_b:.1f}%
          ({c.null_shift_pp:+.1f}pp)</span>
        <span class="kvitem"><i>distinct A&rarr;B</i>
          {c.unique_pct_a:.1f}% &rarr; {c.unique_pct_b:.1f}%
          ({c.unique_shift_pp:+.1f}pp)</span>
      </div>
      <div class="kv">
        <span class="kvitem"><i>dtype</i>{_e(c.dtype_a)} &rarr; {_e(c.dtype_b)}</span>
      </div>
      {notes_html}
    </div>"""


def _footer_html() -> str:
    return (
        f'<footer>Generated by <a href="https://github.com/ATOM00blue/datapeek">'
        f"datapeek v{__version__}</a> &middot; <code>datapeek diff</code></footer>"
    )


_HEAD = """<!DOCTYPE html>
<html lang="en"><head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="generator" content="datapeek diff">
<title>datapeek diff &middot; {title}</title>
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
.logo {{ font-size:13px; font-weight:700; letter-spacing:.5px; color:var(--muted); text-transform:uppercase; }}
.logo span {{ color:var(--accent); }}
header h1 {{ font-size:18px; margin:6px 0 10px; word-break:break-all; line-height:1.5; }}
.ab {{ display:inline-block; min-width:18px; padding:1px 6px; border-radius:4px;
  background:var(--accent); color:#fff; font-size:11px; font-weight:700;
  margin-right:8px; vertical-align:middle; }}
.meta {{ display:flex; flex-wrap:wrap; gap:14px; color:var(--muted); font-size:12.5px; }}
.muted {{ color:var(--muted); }}
.section {{ font-size:15px; margin:30px 0 12px; padding-bottom:6px; border-bottom:1px solid var(--line); }}
.section small {{ color:var(--muted); font-weight:400; }}
.overview {{ margin-top:18px; }}
.stats {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(150px,1fr)); gap:12px; }}
.stat {{ background:var(--card); border:1px solid var(--line); border-radius:10px; padding:12px 14px; }}
.stat.colored {{ border-left:4px solid var(--c); }}
.stat .k {{ font-size:12px; color:var(--muted); }}
.stat .v {{ font-size:22px; font-weight:650; margin-top:2px; }}
.alert {{ display:grid; grid-template-columns:90px 240px 1fr; gap:10px; align-items:center;
  background:var(--card); border:1px solid var(--line); border-left:4px solid var(--c);
  border-radius:8px; padding:9px 12px; margin-bottom:7px; }}
.alert .sev {{ font-size:11px; font-weight:700; text-transform:uppercase; color:var(--c); }}
.alert .cat {{ font-size:12.5px; font-weight:600; font-family:ui-monospace,SFMono-Regular,Menlo,monospace; }}
.alert .msg {{ font-size:13px; }}
.noalert {{ background:#f0fdf4; border:1px solid #bbf7d0; color:#166534; padding:12px 14px;
  border-radius:8px; }}
.cols {{ display:grid; grid-template-columns:repeat(auto-fill,minmax(330px,1fr)); gap:14px; }}
.card {{ background:var(--card); border:1px solid var(--line); border-radius:12px; padding:14px;
  border-left:4px solid var(--line); }}
.card-head {{ display:flex; align-items:center; justify-content:space-between; gap:8px; }}
.cname {{ font-weight:650; font-size:14px; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }}
.badge {{ font-size:11px; padding:2px 9px; border-radius:6px; color:#fff; background:var(--c);
  flex:none; text-transform:uppercase; }}
.kv {{ display:flex; flex-wrap:wrap; gap:6px 14px; padding:6px 0;
  font-size:12.5px; border-top:1px solid var(--line); margin-top:6px; }}
.kvitem i {{ color:var(--muted); font-style:normal; margin-right:5px; }}
.notes {{ margin:8px 0 0; padding:0 0 0 18px; font-size:12.5px; color:var(--muted); }}
footer {{ margin-top:36px; padding-top:16px; border-top:1px solid var(--line); color:var(--muted);
  font-size:12.5px; text-align:center; }}
footer a {{ color:var(--accent); text-decoration:none; }}
</style>
</head><body>
"""
