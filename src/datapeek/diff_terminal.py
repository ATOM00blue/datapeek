"""Rich terminal rendering of a :class:`DiffReport`."""

from __future__ import annotations

from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from datapeek.diff import (
    DRIFT_MAJOR,
    DRIFT_MINOR,
    DRIFT_MODERATE,
    DRIFT_NONE,
    DiffReport,
)
from datapeek.terminal import make_console

_DRIFT_STYLE = {
    DRIFT_MAJOR: "bold red",
    DRIFT_MODERATE: "bold yellow",
    DRIFT_MINOR: "blue",
    DRIFT_NONE: "dim",
}


def render_diff(report: DiffReport, *, no_color: bool = False) -> None:
    """Print the full terminal summary for a diff."""
    console = make_console(no_color=no_color)
    _render_header(console, report)
    _render_schema(console, report)
    _render_columns(console, report)
    console.print()


def _render_header(console, report: DiffReport) -> None:
    title = Text("datapeek diff", style="bold")
    a_label = report.a_path or "A"
    b_label = report.b_path or "B"
    s = report.summary()

    pct = ""
    if report.row_count_pct_change is not None:
        pct = f" ({report.row_count_pct_change:+.1f}%)"
    lines = [
        f"[cyan]A[/cyan]  {a_label}",
        f"[cyan]B[/cyan]  {b_label}",
        "",
        f"rows:    [b]{report.a_rows:,}[/b]  ->  [b]{report.b_rows:,}[/b]"
        f"   ({report.row_count_delta:+,}{pct})",
        f"columns: [b]{report.a_cols:,}[/b]  ->  [b]{report.b_cols:,}[/b]",
        f"duplicate%: {report.duplicate_pct_a:.1f}  ->  "
        f"{report.duplicate_pct_b:.1f} ({report.duplicate_pct_shift:+.1f}pp)",
    ]
    if s["added_columns"] or s["removed_columns"] or s["dtype_changes"]:
        lines.append(
            f"[bold]schema:[/bold] +{s['added_columns']} added, "
            f"-{s['removed_columns']} removed, {s['dtype_changes']} dtype change(s)"
        )
    drift_summary = (
        f"[red]major {s['drift_major']}[/red]  "
        f"[yellow]moderate {s['drift_moderate']}[/yellow]  "
        f"[blue]minor {s['drift_minor']}[/blue]  "
        f"[dim]stable {s['drift_none']}[/dim]"
    )
    lines.append(f"drift:   {drift_summary}")
    console.print()
    console.print(Panel("\n".join(lines), title=title, border_style="cyan", expand=False))


def _render_schema(console, report: DiffReport) -> None:
    if not (report.added_columns or report.removed_columns or report.dtype_changes):
        return
    table = Table(
        title="Schema changes",
        title_style="bold",
        show_lines=False,
        expand=False,
        border_style="dim",
    )
    table.add_column("change", no_wrap=True)
    table.add_column("column", style="bold", no_wrap=True)
    table.add_column("detail")

    for name in report.added_columns:
        table.add_row(Text("ADDED", style="bold green"), name, "—")
    for name in report.removed_columns:
        table.add_row(Text("REMOVED", style="bold red"), name, "—")
    for ch in report.dtype_changes:
        detail = f"{ch['dtype_a']} -> {ch['dtype_b']}"
        if ch["semantic_a"] != ch["semantic_b"]:
            detail += f"   ({ch['semantic_a']} -> {ch['semantic_b']})"
        table.add_row(Text("DTYPE", style="bold yellow"), ch["name"], detail)
    console.print(table)


def _render_columns(console, report: DiffReport) -> None:
    drifting = [c for c in report.columns if c.drift_severity != DRIFT_NONE or c.semantic_changed]
    if not drifting:
        console.print("[green]✓ No drift detected on shared columns.[/green]")
        return

    table = Table(
        title=f"Drift ({len(drifting)} of {len(report.columns)} shared columns)",
        title_style="bold",
        show_lines=False,
        expand=False,
        border_style="dim",
        pad_edge=False,
    )
    table.add_column("column", style="bold", no_wrap=True, max_width=28)
    table.add_column("type", no_wrap=True)
    table.add_column("drift", no_wrap=True)
    table.add_column("PSI", justify="right", no_wrap=True)
    table.add_column("null%  A -> B", no_wrap=True)
    table.add_column("note")

    for c in drifting:
        sev_style = _DRIFT_STYLE.get(c.drift_severity, "white")
        sev_cell = Text(c.drift_severity.upper(), style=sev_style)
        psi_cell = "—" if c.psi is None else f"{c.psi:.3f}"
        null_cell = f"{c.null_pct_a:.1f} -> {c.null_pct_b:.1f}  ({c.null_shift_pp:+.1f}pp)"
        note = "; ".join(c.notes) if c.notes else ""
        table.add_row(c.name, c.semantic_type, sev_cell, psi_cell, null_cell, note)
    console.print(table)
