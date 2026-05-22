# datapeek

> One command to profile any CSV, Parquet, or JSON dataset — types, nulls, distributions, outliers, and a shareable HTML report.

[![CI](https://github.com/ATOM00blue/datapeek/actions/workflows/ci.yml/badge.svg)](https://github.com/ATOM00blue/datapeek/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/datapeek.svg)](https://pypi.org/project/datapeek/)
[![Python](https://img.shields.io/badge/python-3.9%2B-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![Code style: ruff](https://img.shields.io/badge/lint-ruff-orange.svg)](https://github.com/astral-sh/ruff)

**datapeek** is a fast, lean data profiler. Point it at a file and instantly get a rich
terminal summary *and* a single, self-contained HTML report you can share — no Jupyter,
no heavyweight dependencies, no JavaScript bundles.

```console
$ datapeek customers.csv
```

It tells you, per column: data type, % null, unique count, min/max/mean, top values,
a tiny distribution chart, and outlier flags — plus dataset-level **data-quality alerts**
(constant columns, high-null columns, duplicate rows, likely-ID columns, possible PII, …).

---

## Why datapeek?

The popular profilers (`ydata-profiling`, `sweetviz`) are powerful but **heavy**: lots of
dependencies, slow on large data, and reports bloated with megabytes of embedded JavaScript.
The lightweight terminal tools (`skimpy`) don't produce something you can share.

**datapeek aims for the sweet spot:**

| | datapeek | ydata-profiling | skimpy |
|---|:---:|:---:|:---:|
| Terminal summary | ✅ rich | ⚠️ basic | ✅ |
| Shareable HTML report | ✅ tiny, no-JS | ✅ large (MB) | ❌ |
| CSV / Parquet / JSON / JSONL | ✅ | ✅ | ⚠️ |
| Data-quality alerts | ✅ | ✅ | ❌ |
| Large-file sampling | ✅ `--sample` | ⚠️ | ❌ |
| JSON output for CI | ✅ `--json` | ⚠️ | ❌ |
| CI gate (`--fail-on-issues`) | ✅ | ❌ | ❌ |
| Schema + distribution drift diff | ✅ `datapeek diff` | ❌ | ❌ |
| Core dependencies | 2 (`pandas`, `rich`) | 20+ | few |

The HTML report is **a single file with inline SVG charts** — typically tens of KB. It opens
offline, emails cleanly, and drops straight into a PR or a static site.

---

## Install

```bash
# pipx (recommended for a CLI)
pipx install datapeek

# or uv
uv tool install datapeek

# or plain pip
pip install datapeek

# Parquet support is an optional extra:
pipx install "datapeek[parquet]"
```

> Requires Python 3.9+. Works on Linux, macOS, and Windows.

---

## Usage

```bash
datapeek <file> [options]
datapeek diff <a> <b> [options]
```

```console
$ datapeek data.csv
$ datapeek big.parquet --sample 50000 --open
$ datapeek events.jsonl --json profile.json --no-html
$ datapeek data.csv --fail-on-issues        # non-zero exit if issues found (great for CI)
$ datapeek diff old.csv new.csv             # schema + distribution drift between two files
$ datapeek diff old.csv new.csv --fail-on-drift   # CI gate on data drift
```

### Options

| Option | Description |
|---|---|
| `-o, --output PATH` | HTML report path (default: `<file>.datapeek.html`) |
| `--no-html` | Skip the HTML report (terminal only) |
| `--json [PATH]` | Write the profile as JSON to `PATH`, or stdout if omitted |
| `-s, --sample N` | Profile a random sample of `N` rows (for very large files) |
| `--head N` | Read only the first `N` rows |
| `--delimiter CHAR` | Override the CSV/TSV delimiter |
| `--top N` | Top values to show per categorical column (default 10) |
| `--seed N` | Random seed for sampling (default 0) |
| `--no-color` | Disable colored terminal output |
| `--open` | Open the HTML report in your browser when done |
| `--fail-on-issues` | Exit non-zero if data-quality alerts are found |
| `-q, --quiet` | Suppress the terminal summary |
| `-v, --version` | Print version |

---

## Example output

### Terminal

```text
╭─ datapeek  customers.csv ─────────────────────────────╮
│ 10,000 rows  ×  8 columns                             │
│ format: csv   size: 612.4 KB   memory: 2.1 MB         │
│ duplicate rows: 12 (0.1%)                             │
╰───────────────────────────────────────────────────────╯

Data-quality alerts (3)
 SEVERITY  CATEGORY      DETAIL
 HIGH      high-null     'middle_name' is 78.0% null
 MEDIUM    pii           'email' may contain email addresses (possible PII)
 MEDIUM    duplicates    12 duplicate rows (0.1% of dataset)

Columns
 column      type        null%   unique   min    mean    max    distribution / top
 id          integer       0.0   10,000     1   5,000  10,000   ▁▂▃▄▅▆▇█
 age         numeric       2.1       63    18    41.2      99   ▂▅█▇▅▃▂▁  ⚑7 outliers
 city        categorical   0.0        5     —       —       —   Paris(2104)  Tokyo(2011) …
 email       text          0.0   10,000     —       —       —   user0@example.com …
```

### HTML report

A self-contained file with an overview, a color-coded alerts panel, and a card per column
(distribution chart, null/unique bars, and stats):

<!-- Replace with a real screenshot once published: -->
![datapeek HTML report](docs/sample_report.png)

> Generate one yourself: `datapeek your.csv --open`

---

## Comparing two datasets — `datapeek diff`

Run `datapeek diff old.csv new.csv` to compare a baseline dataset to a candidate
and surface what changed: added/removed columns, dtype changes, row-count
delta, and **per-column distribution drift** measured by Population Stability
Index (PSI). The output is the same triad as the profile command: a rich
terminal summary, an optional self-contained HTML report, and JSON for
automation.

```console
$ datapeek diff baseline.parquet candidate.parquet

╭─ datapeek diff ─────────────────────────────────╮
│ A  baseline.parquet                             │
│ B  candidate.parquet                            │
│                                                 │
│ rows:    100,000  ->  120,000   (+20,000 (+20%))│
│ columns: 12  ->  13                             │
│ schema:  +1 added, -0 removed, 1 dtype change   │
│ drift:   major 1  moderate 2  minor 1  stable 8 │
╰─────────────────────────────────────────────────╯
```

PSI thresholds follow the data-monitoring convention: `< 0.10` stable, `0.10–0.25`
moderate drift, `>= 0.25` major drift. Use `--fail-on-drift` (with optional
`--fail-level minor|moderate|major`) to gate a CI pipeline on data drift —
schema changes always block.

```bash
# Compare a PR's data update to the merged baseline; fail CI on drift.
datapeek diff main/data.csv pr/data.csv --no-html --fail-on-drift
```

### Diff options

| Option | Description |
|---|---|
| `-o, --output PATH` | HTML diff report path (default: `<b>.datapeek.diff.html`) |
| `--no-html` | Skip the HTML report |
| `--json [PATH]` | Write the diff as JSON to `PATH`, or stdout if omitted |
| `--bins N` | Number of buckets for numeric PSI (default: 10) |
| `--fail-on-drift` | Exit non-zero if drift or schema changes are detected |
| `--fail-level` | Minimum drift severity that blocks: `minor`, `moderate`, `major` (default: `moderate`) |
| `-s, --sample N` / `--head N` | Sample/head both inputs (for very large files) |

---

## JSON output (for automation / CI)

```bash
datapeek data.csv --json --no-html | jq '.alerts'
```

```json
[
  {
    "severity": "high",
    "category": "high-null",
    "column": "middle_name",
    "message": "'middle_name' is 78.0% null"
  }
]
```

Gate a pipeline on data quality:

```bash
datapeek incoming.parquet --no-html --fail-on-issues || exit 1
```

---

## Data-quality checks

datapeek flags common problems automatically:

- **Constant columns** (a single distinct value)
- **High-null columns** (≥ 50% missing) and partially-missing columns (≥ 5%)
- **Duplicate rows**
- **Outliers** (IQR fence) on numeric columns
- **High-cardinality / likely-ID** columns
- **Imbalanced categoricals** (one value dominates)
- **Possible PII** (emails, phone numbers, card-like numbers — by content and column name)
- **Empty / all-null** columns

---

## As a library

```python
from datapeek.io import load
from datapeek.profiler import profile_dataframe
from datapeek.quality import detect_alerts
from datapeek.report import write_report

res = load("data.csv", sample=50_000)
profile = profile_dataframe(res.df)
profile.alerts = detect_alerts(profile, df=res.df)

for col in profile.columns:
    print(col.name, col.semantic_type, col.pct_missing, col.n_outliers)

write_report(profile, "report.html")
```

---

## FAQ

**How is it different from ydata-profiling?**
datapeek is intentionally minimal and fast: two core dependencies, instant output, and a
tiny no-JS HTML file. ydata-profiling is far more exhaustive (correlations, interactions,
text analysis) at the cost of size and speed. Use datapeek when you want a quick, shareable
snapshot or a CI gate; reach for ydata-profiling for deep one-off EDA.

**Does the HTML report need an internet connection?**
No. Everything (CSS + SVG charts) is inlined in the single `.html` file. It works offline.

**My file has millions of rows.**
Use `--head N` to read only the first N rows — this bounds peak memory because the rest of
the file is never loaded. Use `--sample N` for a representative random sample: it draws a
uniform sample for trustworthy statistics, but (by nature of random sampling) still reads
the full file, so reach for `--head` when memory is the constraint. The report clearly
marks when statistics are based on a sample.

**Parquet says it needs pyarrow.**
Install the extra: `pip install "datapeek[parquet]"`.

**Is my data sent anywhere?**
No. datapeek runs fully locally and makes no network calls.

---

## Contributing

Contributions are welcome! See [CONTRIBUTING.md](CONTRIBUTING.md) for setup and guidelines.

```bash
git clone https://github.com/ATOM00blue/datapeek
cd datapeek
python -m venv .venv && . .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
pytest
```

## License

[MIT](LICENSE) © 2026 ATOM00blue
