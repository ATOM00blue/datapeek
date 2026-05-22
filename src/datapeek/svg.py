"""Tiny hand-rolled SVG chart helpers — no external charting deps.

Everything returns a self-contained ``<svg>`` string suitable for inlining into
an HTML document. Colors are passed in so the report can theme them.
"""

from __future__ import annotations

import html
from collections.abc import Sequence


def _fmt(n: float) -> str:
    """Compact numeric label."""
    if n == 0:
        return "0"
    a = abs(n)
    if a >= 1_000_000_000:
        return f"{n / 1_000_000_000:.1f}B"
    if a >= 1_000_000:
        return f"{n / 1_000_000:.1f}M"
    if a >= 1_000:
        return f"{n / 1_000:.1f}k"
    if a >= 1 or n == int(n):
        return f"{n:.0f}" if n == int(n) else f"{n:.2f}"
    return f"{n:.3g}"


def histogram_svg(
    edges: Sequence[float],
    counts: Sequence[int],
    *,
    width: int = 320,
    height: int = 90,
    bar: str = "#4f8cff",
    axis: str = "#9aa7bd",
) -> str:
    """Render a numeric histogram as an inline SVG bar chart."""
    if not counts:
        return _empty_svg(width, height, "no data")
    n = len(counts)
    pad_b = 16
    pad_t = 4
    plot_h = height - pad_b - pad_t
    cmax = max(counts) or 1
    bw = width / n
    bars = []
    for i, c in enumerate(counts):
        h = (c / cmax) * plot_h
        x = i * bw
        y = pad_t + (plot_h - h)
        bars.append(
            f'<rect x="{x:.2f}" y="{y:.2f}" width="{max(bw - 1, 0.5):.2f}" '
            f'height="{h:.2f}" fill="{bar}"><title>{_fmt(counts[i])}</title></rect>'
        )
    lo = _fmt(edges[0]) if edges else ""
    hi = _fmt(edges[-1]) if edges else ""
    labels = (
        f'<text x="0" y="{height - 3}" font-size="9" fill="{axis}">{html.escape(lo)}</text>'
        f'<text x="{width}" y="{height - 3}" font-size="9" fill="{axis}" '
        f'text-anchor="end">{html.escape(hi)}</text>'
    )
    return _wrap(width, height, "".join(bars) + labels)


def hbar_svg(
    items: list[tuple[str, int]],
    *,
    width: int = 320,
    row_h: int = 18,
    bar: str = "#4f8cff",
    text: str = "#1f2933",
    track: str = "#e8edf5",
    max_label: int = 22,
) -> str:
    """Render a horizontal bar chart of (label, count) pairs."""
    if not items:
        return _empty_svg(width, 24, "no data")
    height = row_h * len(items) + 4
    cmax = max((c for _, c in items), default=1) or 1
    label_w = 110
    bar_x = label_w + 4
    bar_w = width - bar_x - 36
    rows = []
    for i, (label, count) in enumerate(items):
        y = i * row_h + 2
        disp = label if len(label) <= max_label else label[: max_label - 1] + "…"
        w = (count / cmax) * bar_w
        rows.append(
            f'<text x="0" y="{y + row_h - 6}" font-size="10" fill="{text}">'
            f"{html.escape(disp)}</text>"
            f'<rect x="{bar_x}" y="{y + 3}" width="{bar_w}" height="{row_h - 8}" '
            f'rx="2" fill="{track}"/>'
            f'<rect x="{bar_x}" y="{y + 3}" width="{w:.2f}" height="{row_h - 8}" '
            f'rx="2" fill="{bar}"><title>{html.escape(label)}: {count}</title></rect>'
            f'<text x="{width}" y="{y + row_h - 6}" font-size="10" fill="{text}" '
            f'text-anchor="end">{_fmt(count)}</text>'
        )
    return _wrap(width, height, "".join(rows))


def ratio_bar_svg(
    pct: float,
    *,
    width: int = 120,
    height: int = 10,
    fill: str = "#4f8cff",
    track: str = "#e8edf5",
) -> str:
    """A small filled progress bar representing a 0-100 percentage."""
    pct = max(0.0, min(100.0, pct))
    w = (pct / 100.0) * width
    body = (
        f'<rect x="0" y="0" width="{width}" height="{height}" rx="{height / 2}" fill="{track}"/>'
        f'<rect x="0" y="0" width="{w:.2f}" height="{height}" rx="{height / 2}" fill="{fill}"/>'
    )
    return _wrap(width, height, body)


def _empty_svg(width: int, height: int, msg: str) -> str:
    body = (
        f'<text x="{width / 2}" y="{height / 2 + 3}" font-size="10" fill="#9aa7bd" '
        f'text-anchor="middle">{html.escape(msg)}</text>'
    )
    return _wrap(width, height, body)


def _wrap(width: int, height: int, body: str) -> str:
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
        f'width="{width}" height="{height}" role="img">{body}</svg>'
    )
