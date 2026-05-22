# datapeek — Security & Quality Review

Date: 2026-05-22
Reviewer: autonomous application-security review (Opus)
Scope: full source tree under `src/datapeek`, tests, packaging, CI.
Tooling: manual audit + adversarial XSS probes + `ruff` + `pytest` + `pip-audit` + `bandit`.

The headline risk for this tool is **stored/HTML XSS in the generated report**: a
malicious dataset (e.g. a cell or column name containing `<script>` or `</style>`)
must not be able to inject script or break out of the report markup.

---

## Summary of findings by severity

| # | Severity | Area | Status |
|---|----------|------|--------|
| 1 | Critical (headline) | HTML report XSS — data values in report | **Verified safe**; regression tests added |
| 2 | High | `--sample` with a negative value crashes with an uncaught `ValueError` traceback | **Fixed** |
| 3 | Medium | Invalid `--head` / `--top` / `--delimiter` leak raw pandas errors or misbehave silently | **Fixed** (input validation) |
| 4 | Medium (defense-in-depth) | SVG color args + `_HEAD` template are interpolated unescaped | **Hardened** (color validation) |
| 5 | Low | `--sample` documented as a memory aid for huge files, but it reads the whole file first | **Fixed** (docs/help clarified) |
| 6 | Low | `pip-audit`: `setuptools` (build-only, in the dev venv) had known CVEs | **Resolved** (upgraded; not a shipped dependency) |
| 7 | Info | Path handling for input/output | **No action** (intended behavior) |
| 8 | Info | Parsing safety (no eval/pickle/code-exec read options) | **Confirmed safe** |
| 9 | Info | ReDoS in PII/type heuristics | **Confirmed safe** |

---

## 1. HTML report XSS (headline) — Verified safe; tests added

**Files:** `src/datapeek/report.py`, `src/datapeek/svg.py`

Every value that originates from the dataset (column names, sample/top values,
datetime min/max display rows, dtype strings, `source_path`, `fmt`, alert
messages/categories) is HTML-escaped before interpolation:

- `report.py` routes all data through `_e()` → `html.escape(str(x))`. Python's
  `html.escape` defaults to `quote=True`, so `"` and `'` are escaped too — this
  matters because column names are also placed in an HTML **attribute**
  (`title="{_e(col.name)}"`).
- `svg.py` escapes every data-derived label inside `<text>` and `<title>`
  elements with `html.escape(...)`.
- No `|safe`, no Jinja, no template autoescape bypass; the report is built from
  Python f-strings + one `str.format` call whose only field (`title`) is escaped.
- `_HEAD.format(title=...)` is the only `str.format`; CSS braces are doubled
  (`{{`/`}}`) and `title` is escaped, so there is no format-string injection.

**Adversarial verification.** I generated datasets with payloads in every sink —
column names, categorical values, text values, nested JSON list/dict cells
(stringified), attribute-breakout payloads (`"><img onerror=...>`,
`" onmouseover="...`), and `</script>`/`</style>` breakouts — rendered the report,
and confirmed **zero** live payloads at both the string and on-disk-file level
(see end-to-end smoke below). Examples confirmed escaped:
`<script>` → `&lt;script&gt;`, `"` → `&quot;`.

**Conclusion:** No XSS vulnerability found. To prevent regressions, added
`tests/test_security.py` with an XSS-payload dataset asserting the output HTML
contains no live `<script>`/`<svg onload>`/`onerror`/attribute-breakout and that
the escaped forms are present, plus a full end-to-end CLI test that writes a
report from a CSV full of payloads and re-scans the file.

---

## 2. Negative `--sample` crashes with an uncaught traceback — Fixed (High)

**File:** `src/datapeek/io.py:143-146` (and CLI surface).

`load(..., sample=-5)` reaches `df.sample(n=sample, ...)`, which raises a bare
`ValueError: A negative number of rows requested`. The CLI only catches
`LoadError`, so the program crashes and dumps a stack trace to the user —
poor UX and unnecessary internal-detail disclosure.

**Fix:** Validate `--sample`, `--head`, and `--top` in the CLI before loading;
non-positive values now produce a clean `error:` message and exit code 2.
`load()` is also hardened to ignore a non-positive `sample` defensively.

---

## 3. Invalid `--head` / `--top` / `--delimiter` leak raw pandas errors — Fixed (Medium)

**File:** `src/datapeek/cli.py`, `src/datapeek/io.py`.

- Negative `--head` surfaced `'nrows' must be an integer >=0` from pandas.
- Empty `--delimiter` surfaced `only single character unicode strings can be
  converted to Py_UCS4, got length 0`.
- Negative `--top` was silently accepted and produced an oddly truncated value
  table.

**Fix:** CLI now validates these arguments up front (`--sample`, `--head`,
`--top` must be positive integers; `--delimiter` must be exactly one character),
emitting a clear message and exit code 2 instead of leaking parser internals.

---

## 4. Unescaped SVG color args + `_HEAD` template — Hardened (Medium, defense-in-depth)

**File:** `src/datapeek/svg.py`.

The chart helpers interpolate color arguments (`bar`, `axis`, `fill`, `track`,
`text`) directly into SVG attributes (`fill="{bar}"`). Today every caller passes
a hard-coded constant from `report.py`, so there is **no live vulnerability**.
But the functions are part of the public-ish module surface and a future change
that fed a data-derived string into a color arg would create an attribute-
injection sink.

**Fix (hardening):** Added `_safe_color()` validation in `svg.py` that accepts
only well-formed colors (`#rgb`/`#rrggbb`, a short allowlist of named colors,
`rgb(...)`) and falls back to a safe default otherwise. All color arguments are
now passed through it before interpolation. This is defense-in-depth; the data
sinks (labels) were already escaped.

---

## 5. `--sample` memory expectation — Fixed (Low, accuracy)

**Files:** `src/datapeek/cli.py` help text, `README.md`.

Random sampling requires reading the full file to draw a uniform sample, so
`--sample` does **not** reduce peak memory for the read step (CSV uses
`pd.read_csv(path)`, Parquet uses `pf.read()`); only `--head N` bounds memory.
The help/README implied `--sample` was the lever for "very large files."

**Fix:** Clarified the help text and README so users know `--head N` is the
memory-bounding option and `--sample` trades a full read for representative
statistics. (Behavior unchanged — this is the correct, expected behavior for a
uniform random sample.)

---

## 6. Dependency / supply-chain — Resolved

`pip-audit` reported 5 advisories, all in **`setuptools` 65.5.0**
(PYSEC-2022-43012, PYSEC-2025-49, CVE-2024-6345). `setuptools` is a build-time
tool present in the dev virtualenv; it is **not** a runtime/declared dependency
of datapeek (deps are `pandas` + `rich`, with optional `pyarrow`). Upgrading the
venv's `setuptools` to ≥ 78.1.1 clears the report. After upgrade:
`No known vulnerabilities found`. `bandit -r src` reports **no issues**.

No CVE pinning is required in `pyproject.toml` because the affected package is
not shipped. The declared runtime dependencies are clean.

---

## 7. Path handling — No action (Info)

`-o/--output` and the input file path are user-supplied; datapeek reading and
writing exactly where the invoking user points it is the intended behavior for a
local CLI (no privilege boundary is crossed, no untrusted caller). The default
report path is derived with `Path.with_name(...)`, which stays in the input
file's directory. `--open` resolves the output via `Path(...).resolve().as_uri()`
before handing it to `webbrowser`. No traversal beyond the user's own intent.

## 8. Parsing safety — Confirmed safe (Info)

- JSON is read with `json.load`/`json.loads` — never `eval`.
- No `pickle` anywhere in the codebase.
- `pd.read_csv` is called only with `sep`/`engine="python"`/`nrows` — none of the
  code-executing options (no `converters` with arbitrary callables fed from data,
  no `engine` plugins, no remote URLs implied).
- Parquet is read via `pyarrow.parquet` metadata + batches; no code execution.

## 9. ReDoS in PII / type heuristics — Confirmed safe (Info)

The regexes in `quality.py` (`_EMAIL_RE`, `_PHONE_RE`, `_CREDIT_RE`,
`_DATELIKE_RE`, `_PII_HINT_RE`) use bounded quantifiers and no nested unbounded
repetition that backtracks catastrophically. Adversarial inputs (long runs of
digits that fail at the anchor) matched in well under 1 ms. Additionally, the
content detectors only ever inspect the first 50 sampled values per column
(`_looks_like` / `_looks_like_phone`), bounding total work regardless of file
size.

---

## Intentionally not changed

- **`--sample` reads the whole file**: inherent to drawing a *uniform random*
  sample; `--head` is the memory-bounded alternative and is documented as such.
- **No `setuptools` pin in `pyproject.toml`**: it is not a shipped dependency;
  pinning a build tool would be noise.
- **Color args remain parameters** (not removed): callers still pass theme
  colors; they are now validated rather than restricted away.

---

## Verification performed

- `ruff check .` → clean.
- `pytest` → all tests pass (existing + new security/regression tests).
- `pip-audit` → clean after `setuptools` upgrade (runtime deps had none).
- `bandit -r src` → no issues.
- End-to-end: CSV containing `<script>`, `</style><script>`, `<img onerror>`,
  and attribute-breakout payloads → `datapeek` → report HTML on disk contains
  **no** live payloads; all rendered as escaped entities.
