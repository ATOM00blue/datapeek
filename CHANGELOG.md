# Changelog

All notable changes to this project are documented here.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Security
- Hardened SVG chart helpers: color arguments are now validated against an
  allowlist of well-formed color shapes before being interpolated into SVG
  attributes, so a (future) data-derived color can never break out of an
  attribute and inject markup. Defense-in-depth — the report's data sinks
  (column names, values, alerts, datetime bounds) were already HTML-escaped.
- Added a dedicated XSS regression suite (`tests/test_security.py`) that renders
  reports from datasets full of `<script>`, `</style>`/`</script>` breakout, and
  attribute-breakout payloads — at both the string and on-disk-file level — and
  asserts the output contains no live script or tags.

### Fixed
- A negative `--sample` value no longer crashes with an uncaught traceback; the
  CLI now validates `--sample`, `--head`, and `--top` (must be positive) and
  `--delimiter` (must be a single character), emitting a clear error and exit
  code 2. The `load()` library API also ignores a non-positive sample size.

### Changed
- Clarified `--sample` vs `--head` in the help text and README: `--head N`
  bounds peak memory (the rest of the file is never read), while `--sample N`
  draws a uniform random sample for representative statistics and still reads
  the full file.

## [0.1.0] - 2026-05-22

Initial release.

### Added
- CLI: `datapeek <file>` profiles CSV, TSV, Parquet, JSON, and JSON Lines datasets.
- Automatic format detection by extension and content sniffing.
- Per-column profiling: inferred semantic type, null %, unique count, min/max/mean/std/median,
  quartiles, zeros/negatives, top values, text-length stats, and a distribution.
- Numeric outlier detection via the IQR fence.
- Dataset-level stats: row/column counts, duplicate rows, memory, dtype breakdown.
- Data-quality alerts: constant columns, high-null columns, duplicates, outliers,
  high-cardinality/likely-ID columns, imbalanced categoricals, possible PII, and empty columns.
- Rich terminal summary with sparkline distributions and color-coded alerts.
- Self-contained, no-JavaScript HTML report with inline SVG charts.
- Large-file handling: `--sample N` (random sample) and `--head N`.
- `--json` output for automation and `--fail-on-issues` exit code for CI gating.
- Optional `parquet` extra for Parquet support.

[Unreleased]: https://github.com/ATOM00blue/datapeek/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/ATOM00blue/datapeek/releases/tag/v0.1.0
