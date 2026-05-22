# Changelog

All notable changes to this project are documented here.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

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
