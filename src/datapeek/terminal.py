"""Rich terminal rendering of a dataset profile."""

from __future__ import annotations

import sys

from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from datapeek.io import human_size
from datapeek.profiler import (
    ColumnProfile,
    DatasetProfile,
)
from datapeek.quality import SEVERITY_HIGH, SEVERITY_LOW, SEVERITY_MEDIUM

_TYPE_STYLE = {
    "numeric": "green",
    "integer": "green",
    "boolean": "magenta",
    "datetime": "yellow",
    "categorical": "cyan",
    "text": "white",
    "empty": "dim",
}

_SEV_STYLE = {
    SEVERITY_HIGH: "bold red",
    SEVERITY_MEDIUM: "bold yellow",
    SEVERITY_LOW: "blue",
}

_BLOCKS = " ▁▂▃▄▅▆▇█"
_ASCII_BLOCKS = " .:-=+*#%"


def _sparkline(counts, *, ascii_only: bool = False) -> str:
    if not counts:
        return ""
    blocks = _ASCII_BLOCKS if ascii_only else _BLOCKS
    cmax = max(counts) or 1
    out = []
    for c in counts:
        idx = int((c / cmax) * (len(blocks) - 1))
        out.append(blocks[idx])
    return "".join(out)


def _fmt_num(value) -> str:
    if value is None:
        return "—"
    try:
        f = float(value)
    except (TypeError, ValueError):
        return str(value)
    if f == int(f) and abs(f) < 1e15:
        return f"{int(f):,}"
    return f"{f:,.4g}"


def render_profile(profile: DatasetProfile, *, no_color: bool = False, top: int = 10) -> None:
    """Print the full terminal summary."""
    console = make_console(no_color=no_color)
    ascii_only = not _can_encode_unicode(console.file)
    _render_header(console, profile, ascii_only=ascii_only)
    _render_alerts(console, profile.alerts, ascii_only=ascii_only)
    _render_columns(console, profile, top=top, ascii_only=ascii_only)
    console.print()


def _render_header(console: Console, profile: DatasetProfile, *, ascii_only: bool = False) -> None:
    title = Text("datapeek", style="bold")
    title.append(f"  {profile.source_path or 'dataset'}", style="bold cyan")
    times = "x" if ascii_only else "×"
    lines = [
        f"[b]{profile.n_rows:,}[/b] rows  {times}  [b]{profile.n_columns:,}[/b] columns",
        f"format: [cyan]{profile.fmt or '?'}[/cyan]   "
        + (f"size: {human_size(profile.file_size)}   " if profile.file_size else "")
        + f"memory: {human_size(profile.memory_bytes)}",
        f"duplicate rows: [b]{profile.n_duplicate_rows:,}[/b] "
        f"({profile.pct_duplicate_rows:.1f}%)",
    ]
    if profile.sampled:
        extra = f" of {profile.total_rows:,}" if profile.total_rows else ""
        warn = "!" if ascii_only else "⚠"
        dash = "-" if ascii_only else "—"
        lines.append(
            f"[yellow]{warn} sampled {profile.n_rows:,} rows{extra} {dash} "
            f"stats are estimates[/yellow]"
        )
    console.print()
    console.print(Panel("\n".join(lines), title=title, border_style="cyan", expand=False))


def _render_alerts(console: Console, alerts, *, ascii_only: bool = False) -> None:
    if not alerts:
        check = "[OK]" if ascii_only else "✓"
        console.print(f"[green]{check} No data-quality issues detected.[/green]")
        return
    table = Table(
        title=f"Data-quality alerts ({len(alerts)})",
        title_style="bold",
        show_lines=False,
        expand=False,
        border_style="dim",
    )
    table.add_column("severity", no_wrap=True)
    table.add_column("category", style="dim", no_wrap=True)
    table.add_column("detail")
    for a in alerts:  # type: Alert
        style = _SEV_STYLE.get(a.severity, "white")
        table.add_row(Text(a.severity.upper(), style=style), a.category, a.message)
    console.print(table)


def _render_columns(
    console: Console, profile: DatasetProfile, *, top: int, ascii_only: bool = False
) -> None:
    table = Table(
        title="Columns",
        title_style="bold",
        show_lines=False,
        expand=False,
        border_style="dim",
        pad_edge=False,
    )
    table.add_column("column", style="bold", no_wrap=True, max_width=24)
    table.add_column("type", no_wrap=True)
    table.add_column("null%", justify="right", no_wrap=True)
    table.add_column("unique", justify="right", no_wrap=True)
    table.add_column("min", justify="right", no_wrap=True)
    table.add_column("mean", justify="right", no_wrap=True)
    table.add_column("max", justify="right", no_wrap=True)
    table.add_column("distribution / top", no_wrap=False)

    for col in profile.columns:
        table.add_row(*_column_row(col, top=top, ascii_only=ascii_only))
    console.print(table)


def _column_row(col: ColumnProfile, *, top: int, ascii_only: bool = False):
    type_style = _TYPE_STYLE.get(col.semantic_type, "white")
    type_cell = Text(col.semantic_type, style=type_style)

    null_style = "red" if col.pct_missing >= 50 else ("yellow" if col.pct_missing >= 5 else "dim")
    null_cell = Text(f"{col.pct_missing:.1f}", style=null_style)
    unique_cell = f"{col.n_unique:,}"
    dash = "-" if ascii_only else "—"

    if col.is_numeric():
        mn = _fmt_num(col.minimum)
        me = _fmt_num(col.mean)
        mx = _fmt_num(col.maximum)
        if col.histogram is not None:
            _, counts = col.histogram
            dist = Text(_sparkline(counts, ascii_only=ascii_only), style="cyan")
            if col.n_outliers:
                flag = "!" if ascii_only else "⚑"
                dist.append(f"  {flag}{col.n_outliers} outliers", style="yellow")
        else:
            dist = Text("")
    else:
        mn = me = mx = dash
        dist = _top_values_text(col, top=top, ascii_only=ascii_only)

    return [col.name, type_cell, null_cell, unique_cell, mn, me, mx, dist]


def _top_values_text(col: ColumnProfile, *, top: int, ascii_only: bool = False) -> Text:
    if not col.top_values:
        return Text("")
    if all(c == 0 for _, c in col.top_values):
        # datetime min/max display rows
        return Text("  ".join(str(v) for v, _ in col.top_values), style="dim")
    ellipsis = "..." if ascii_only else "…"
    parts = Text()
    for i, (val, cnt) in enumerate(col.top_values[:3]):
        if i:
            parts.append("  ")
        label = str(val)
        if len(label) > 18:
            label = label[:17] + ellipsis
        parts.append(label, style="cyan")
        parts.append(f"({cnt})", style="dim")
    if col.n_unique > 3:
        parts.append(f"  +{col.n_unique - 3} more", style="dim")
    return parts


def _can_encode_unicode(stream) -> bool:
    """Whether the output stream can encode the box/sparkline glyphs we use."""
    enc = getattr(stream, "encoding", None) or ""
    return "utf" in enc.lower()


def make_console(no_color: bool = False, *, stderr: bool = False) -> Console:
    """Build a Console that degrades gracefully on non-UTF-8 terminals.

    On legacy Windows code pages (cp1252) or when piped to a non-UTF-8 consumer,
    rich would otherwise raise ``UnicodeEncodeError``. We detect that and fall
    back to ASCII-safe box drawing plus an error-tolerant writer.
    """
    stream = sys.stderr if stderr else sys.stdout
    unicode_ok = _can_encode_unicode(stream)
    # Reconfigure the underlying stream to replace un-encodable chars instead of
    # crashing (available on TextIOWrapper, i.e. real files/pipes).
    reconfigure = getattr(stream, "reconfigure", None)
    if reconfigure is not None:
        try:
            reconfigure(errors="replace")
        except (ValueError, OSError):  # pragma: no cover - non-reconfigurable stream
            pass
    return Console(
        no_color=no_color,
        highlight=False,
        safe_box=not unicode_ok,
        file=stream,
    )
