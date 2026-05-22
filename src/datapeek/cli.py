"""Command-line interface and orchestration for datapeek.

datapeek has two modes of operation:

* ``datapeek <file> [...]`` — profile a single dataset (the original UX).
* ``datapeek diff <a> <b> [...]`` — compare two datasets for schema changes
  and distribution drift.

The two share parsing infrastructure but live in their own ``run_*`` functions.
"""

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

# Subcommand discriminator — keeping this as a single literal makes it easy to
# detect whether the user invoked the diff subcommand without breaking the
# existing single-positional-argument UX.
DIFF_CMD = "diff"


def build_parser() -> argparse.ArgumentParser:
    """Parser for the default ``datapeek <file>`` profile mode."""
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
        "  datapeek data.csv --fail-on-issues       # exit non-zero in CI if issues found\n"
        "  datapeek diff old.csv new.csv            # schema + drift comparison",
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


def build_diff_parser() -> argparse.ArgumentParser:
    """Parser for the ``datapeek diff`` subcommand."""
    parser = argparse.ArgumentParser(
        prog="datapeek diff",
        description=(
            "Compare two datasets and report schema changes plus per-column "
            "distribution drift (PSI). Useful as a CI gate on data updates."
        ),
        epilog="Examples:\n"
        "  datapeek diff old.csv new.csv\n"
        "  datapeek diff baseline.parquet candidate.parquet -o drift.html\n"
        "  datapeek diff a.csv b.csv --json drift.json --no-html\n"
        "  datapeek diff a.csv b.csv --fail-on-drift --fail-level moderate",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("a", help="Baseline dataset (the 'before' file).")
    parser.add_argument("b", help="Candidate dataset (the 'after' file).")
    parser.add_argument(
        "-o", "--output", metavar="PATH",
        help="HTML diff report output path (default: <b>.datapeek.diff.html).",
    )
    parser.add_argument("--no-html", action="store_true", help="Skip the HTML report.")
    parser.add_argument(
        "--json", nargs="?", const="-", metavar="PATH",
        help="Write the diff as JSON to PATH (or stdout if no path given).",
    )
    parser.add_argument(
        "-s", "--sample", type=int, metavar="N",
        help="Sample N rows from each input before diffing (for very large files).",
    )
    parser.add_argument(
        "--head", type=int, metavar="N",
        help="Read only the first N rows from each input.",
    )
    parser.add_argument(
        "--bins", type=int, default=10, metavar="N",
        help="Number of buckets for numeric PSI computation (default: 10).",
    )
    parser.add_argument("--delimiter", metavar="CHAR", help="Override the CSV/TSV delimiter.")
    parser.add_argument("--seed", type=int, default=0, help="Random seed for sampling (default: 0).")
    parser.add_argument("--no-color", action="store_true", help="Disable colored terminal output.")
    parser.add_argument("--open", action="store_true", help="Open the HTML report in a browser.")
    parser.add_argument(
        "--fail-on-drift", action="store_true",
        help="Exit non-zero if schema changes or column drift are detected (for CI).",
    )
    parser.add_argument(
        "--fail-level", choices=["minor", "moderate", "major"], default="moderate",
        help="Minimum drift severity that triggers --fail-on-drift (default: moderate). "
        "Schema changes (added/removed/dtype) always trigger.",
    )
    parser.add_argument("-q", "--quiet", action="store_true", help="Suppress the terminal summary.")
    return parser


# --------------------------------------------------------------------------- #
# Profile-mode (default) implementation
# --------------------------------------------------------------------------- #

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
    """Top-level dispatch: route to the diff subcommand or default profile mode."""
    if argv is None:
        argv = sys.argv[1:]
    argv = list(argv)
    if argv and argv[0] == DIFF_CMD:
        return run_diff(argv[1:])
    return run_profile(argv)


def run_profile(argv: Sequence[str]) -> int:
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


# --------------------------------------------------------------------------- #
# Diff-mode implementation
# --------------------------------------------------------------------------- #

def _diff_default_report_path(b_path: str) -> str:
    p = Path(b_path)
    return str(p.with_name(p.name + ".datapeek.diff.html"))


def run_diff(argv: Sequence[str]) -> int:
    # Lazy imports keep `datapeek <file>` startup fast and decouple the diff
    # implementation from the default profile path.
    from datapeek.diff import (
        DRIFT_MAJOR,
        DRIFT_MINOR,
        DRIFT_MODERATE,
        diff_profiles,
        diff_to_dict,
    )
    from datapeek.diff_report import write_diff_report
    from datapeek.terminal import make_console

    parser = build_diff_parser()
    args = parser.parse_args(argv)
    err = make_console(no_color=args.no_color, stderr=True)

    if args.sample is not None and args.sample <= 0:
        err.print("[bold red]error:[/bold red] --sample must be a positive integer")
        return 2
    if args.head is not None and args.head <= 0:
        err.print("[bold red]error:[/bold red] --head must be a positive integer")
        return 2
    if args.bins <= 1:
        err.print("[bold red]error:[/bold red] --bins must be greater than 1")
        return 2
    if args.delimiter is not None and len(args.delimiter) != 1:
        err.print("[bold red]error:[/bold red] --delimiter must be a single character")
        return 2

    def _load(path: str, label: str):
        try:
            return load(
                path,
                sample=args.sample,
                head=args.head,
                delimiter=args.delimiter,
                seed=args.seed,
            )
        except LoadError as exc:
            err.print(f"[bold red]error loading {label}:[/bold red] {exc}")
            return None

    res_a = _load(args.a, "A")
    if res_a is None:
        return 1
    res_b = _load(args.b, "B")
    if res_b is None:
        return 1

    prof_a = profile_dataframe(res_a.df)
    prof_a.source_path = args.a
    prof_a.fmt = res_a.fmt
    prof_b = profile_dataframe(res_b.df)
    prof_b.source_path = args.b
    prof_b.fmt = res_b.fmt

    report = diff_profiles(prof_a, prof_b, df_a=res_a.df, df_b=res_b.df, bins=args.bins)

    json_to_stdout = args.json == "-"

    if not args.quiet and not json_to_stdout:
        from datapeek.diff_terminal import render_diff

        render_diff(report, no_color=args.no_color)

    if args.json is not None:
        payload = json.dumps(diff_to_dict(report), indent=2, default=str)
        if json_to_stdout:
            sys.stdout.write(payload + "\n")
        else:
            Path(args.json).write_text(payload, encoding="utf-8")
            err.print(f"[green]✓[/green] JSON diff written to [bold]{args.json}[/bold]")

    if not args.no_html:
        out_path = args.output or _diff_default_report_path(args.b)
        try:
            write_diff_report(report, out_path)
        except OSError as exc:
            err.print(f"[bold red]error writing report:[/bold red] {exc}")
            return 1
        if not json_to_stdout:
            err.print(f"[green]✓[/green] HTML diff report written to [bold]{out_path}[/bold]")
        if args.open:
            webbrowser.open(Path(out_path).resolve().as_uri())

    if args.fail_on_drift:
        # Schema changes always trip --fail-on-drift regardless of --fail-level.
        schema_blocking = (
            bool(report.added_columns)
            or bool(report.removed_columns)
            or bool(report.dtype_changes)
        )
        # Drift severity threshold (lower index == worse).
        drift_rank = {DRIFT_MAJOR: 0, DRIFT_MODERATE: 1, DRIFT_MINOR: 2}
        min_rank = drift_rank.get(args.fail_level, 1)
        drift_blocking = [
            c for c in report.columns if drift_rank.get(c.drift_severity, 99) <= min_rank
        ]
        if schema_blocking or drift_blocking:
            if not json_to_stdout:
                bits = []
                if report.added_columns:
                    bits.append(f"{len(report.added_columns)} added")
                if report.removed_columns:
                    bits.append(f"{len(report.removed_columns)} removed")
                if report.dtype_changes:
                    bits.append(f"{len(report.dtype_changes)} dtype change(s)")
                if drift_blocking:
                    bits.append(
                        f"{len(drift_blocking)} column(s) at or above "
                        f"'{args.fail_level}' drift"
                    )
                err.print(
                    "[bold red]✗ data drift detected: "
                    + ", ".join(bits)
                    + " (--fail-on-drift)[/bold red]"
                )
            return 4

    return 0


def main(argv: Sequence[str] | None = None) -> int:
    try:
        return run(argv)
    except KeyboardInterrupt:  # pragma: no cover
        print("\nInterrupted.", file=sys.stderr)
        return 130


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
