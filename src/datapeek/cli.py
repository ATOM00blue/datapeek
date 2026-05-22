"""Command-line interface and orchestration for datapeek."""

from __future__ import annotations

import argparse
import dataclasses
import json
import sys
import webbrowser
from collections.abc import Sequence
from pathlib import Path

from datapeek import __version__
from datapeek.io import LoadError, default_report_path, load
from datapeek.profiler import DatasetProfile, profile_dataframe
from datapeek.quality import detect_alerts
from datapeek.report import write_report


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="datapeek",
        description=(
            "Profile any CSV, Parquet, or JSON dataset: types, nulls, distributions, "
            "outliers, and a shareable HTML report."
        ),
        epilog="Examples:\n"
        "  datapeek data.csv\n"
        "  datapeek big.parquet --sample 50000 --open\n"
        "  datapeek events.jsonl --json profile.json --no-html\n"
        "  datapeek data.csv --fail-on-issues   # exit non-zero in CI if issues found",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("file", nargs="?", help="Path to a CSV, TSV, Parquet, JSON, or JSONL file.")
    parser.add_argument(
        "-o", "--output", metavar="PATH",
        help="HTML report output path (default: <file>.datapeek.html).",
    )
    parser.add_argument("--no-html", action="store_true", help="Skip the HTML report.")
    parser.add_argument(
        "--json", nargs="?", const="-", metavar="PATH",
        help="Write the profile as JSON to PATH (or stdout if no path given).",
    )
    parser.add_argument(
        "-s", "--sample", type=int, metavar="N",
        help="Profile a random sample of N rows for representative stats "
        "(reads the whole file; use --head to bound memory).",
    )
    parser.add_argument(
        "--head", type=int, metavar="N",
        help="Read only the first N rows (cheap; bounds memory on huge files).",
    )
    parser.add_argument("--delimiter", metavar="CHAR", help="Override the CSV/TSV delimiter.")
    parser.add_argument(
        "--top", type=int, default=10, metavar="N",
        help="Top values to show per categorical column (default: 10).",
    )
    parser.add_argument("--seed", type=int, default=0, help="Random seed for sampling (default: 0).")
    parser.add_argument("--no-color", action="store_true", help="Disable colored terminal output.")
    parser.add_argument("--open", action="store_true", help="Open the HTML report in a browser.")
    parser.add_argument(
        "--fail-on-issues", action="store_true",
        help="Exit with a non-zero status if data-quality alerts are found (for CI).",
    )
    parser.add_argument(
        "--fail-level", choices=["low", "medium", "high"], default="medium",
        help="Minimum severity that triggers --fail-on-issues (default: medium).",
    )
    parser.add_argument("-q", "--quiet", action="store_true", help="Suppress the terminal summary.")
    parser.add_argument(
        "-v", "--version", action="version", version=f"datapeek {__version__}"
    )
    return parser


def _profile_to_dict(profile: DatasetProfile) -> dict:
    cols = []
    for col in profile.columns:
        d = dataclasses.asdict(col)
        # top_values tuples -> lists; histogram tuple -> dict for clean JSON.
        d["top_values"] = [[v, c] for v, c in col.top_values]
        if col.histogram is not None:
            edges, counts = col.histogram
            d["histogram"] = {"edges": edges, "counts": counts}
        cols.append(d)
    return {
        "datapeek_version": __version__,
        "source": {
            "path": profile.source_path,
            "format": profile.fmt,
            "file_size": profile.file_size,
            "total_rows": profile.total_rows,
            "sampled": profile.sampled,
            "sample_size": profile.sample_size,
        },
        "dataset": {
            "n_rows": profile.n_rows,
            "n_columns": profile.n_columns,
            "n_duplicate_rows": profile.n_duplicate_rows,
            "pct_duplicate_rows": profile.pct_duplicate_rows,
            "memory_bytes": profile.memory_bytes,
            "dtype_breakdown": profile.dtype_breakdown(),
        },
        "alerts": [dataclasses.asdict(a) for a in profile.alerts],
        "columns": cols,
    }


def _write_json(profile: DatasetProfile, target: str, console_err) -> None:
    payload = json.dumps(_profile_to_dict(profile), indent=2, default=str)
    if target == "-":
        sys.stdout.write(payload + "\n")
    else:
        Path(target).write_text(payload, encoding="utf-8")
        console_err.print(f"[green]✓[/green] JSON profile written to [bold]{target}[/bold]")


def run(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    # Errors and progress go to stderr so stdout stays clean for --json piping.
    from datapeek.terminal import make_console

    err = make_console(no_color=args.no_color, stderr=True)

    if not args.file:
        parser.print_help()
        return 2

    # Validate numeric/option arguments before doing any work so users get a
    # clear message instead of a pandas/numpy traceback leaking internals.
    if args.sample is not None and args.sample <= 0:
        err.print("[bold red]error:[/bold red] --sample must be a positive integer")
        return 2
    if args.head is not None and args.head <= 0:
        err.print("[bold red]error:[/bold red] --head must be a positive integer")
        return 2
    if args.top <= 0:
        err.print("[bold red]error:[/bold red] --top must be a positive integer")
        return 2
    if args.delimiter is not None and len(args.delimiter) != 1:
        err.print("[bold red]error:[/bold red] --delimiter must be a single character")
        return 2

    try:
        result = load(
            args.file,
            sample=args.sample,
            head=args.head,
            delimiter=args.delimiter,
            seed=args.seed,
        )
    except LoadError as exc:
        err.print(f"[bold red]error:[/bold red] {exc}")
        return 1

    profile = profile_dataframe(result.df, top_n=args.top)
    profile.source_path = args.file
    profile.fmt = result.fmt
    profile.file_size = result.file_size
    profile.total_rows = result.total_rows
    profile.sampled = result.sampled
    profile.sample_size = result.sample_size
    profile.alerts = detect_alerts(profile, df=result.df)

    json_to_stdout = args.json == "-"

    if not args.quiet and not json_to_stdout:
        from datapeek.terminal import render_profile

        render_profile(profile, no_color=args.no_color, top=args.top)

    if args.json is not None:
        _write_json(profile, args.json, err)

    if not args.no_html:
        out_path = args.output or default_report_path(args.file)
        try:
            write_report(profile, out_path)
        except OSError as exc:
            err.print(f"[bold red]error writing report:[/bold red] {exc}")
            return 1
        if not json_to_stdout:
            err.print(f"[green]✓[/green] HTML report written to [bold]{out_path}[/bold]")
        if args.open:
            webbrowser.open(Path(out_path).resolve().as_uri())

    if args.fail_on_issues:
        from datapeek.quality import SEVERITY_HIGH, SEVERITY_LOW, SEVERITY_MEDIUM

        threshold = {SEVERITY_LOW: 2, SEVERITY_MEDIUM: 1, SEVERITY_HIGH: 0}
        min_level = threshold.get(args.fail_level, 1)
        blocking = [a for a in profile.alerts if threshold.get(a.severity, 99) <= min_level]
        if blocking:
            if not json_to_stdout:
                err.print(
                    f"[bold red]✗ {len(blocking)} data-quality issue(s) at or above "
                    f"'{args.fail_level}' severity (--fail-on-issues)[/bold red]"
                )
            return 3

    return 0


def main(argv: Sequence[str] | None = None) -> int:
    try:
        return run(argv)
    except KeyboardInterrupt:  # pragma: no cover
        print("\nInterrupted.", file=sys.stderr)
        return 130


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
