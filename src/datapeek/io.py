"""Dataset loading: format detection, sampling, and reading.

Supports CSV/TSV, Parquet, JSON (records or columns), and JSON Lines.
Parquet requires the optional ``pyarrow`` dependency.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

CSV_SUFFIXES = {".csv", ".tsv", ".txt"}
PARQUET_SUFFIXES = {".parquet", ".pq", ".parq"}
JSON_SUFFIXES = {".json"}
JSONL_SUFFIXES = {".jsonl", ".ndjson"}


class LoadError(Exception):
    """Raised when a dataset cannot be loaded."""


@dataclass
class LoadResult:
    """Outcome of loading a dataset."""

    df: pd.DataFrame
    fmt: str
    file_size: int
    total_rows: int | None  # rows in source file if known, else None
    sampled: bool
    sample_size: int | None


def detect_format(path: Path) -> str:
    """Return one of: csv, tsv, parquet, json, jsonl.

    Uses the file extension first, then sniffs content for ambiguous cases.
    """
    suffix = path.suffix.lower()
    if suffix == ".tsv":
        return "tsv"
    if suffix in CSV_SUFFIXES:
        return "csv"
    if suffix in PARQUET_SUFFIXES:
        return "parquet"
    if suffix in JSONL_SUFFIXES:
        return "jsonl"
    if suffix in JSON_SUFFIXES:
        return _sniff_json(path)
    # Unknown extension: sniff.
    return _sniff_unknown(path)


def _sniff_json(path: Path) -> str:
    """Distinguish a JSON document from JSON Lines."""
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            head = fh.read(4096).lstrip()
    except OSError as exc:  # pragma: no cover - defensive
        raise LoadError(f"Could not read {path}: {exc}") from exc
    if not head:
        return "json"
    # A bare array/object => standard JSON. Multiple objects per line => JSONL.
    first = head[0]
    if first == "[":
        return "json"
    if first == "{":
        # Could be a single object or JSONL. If there is a newline followed by
        # another '{', treat as JSON Lines.
        newline = head.find("\n")
        if newline != -1 and head[newline:].lstrip().startswith("{"):
            return "jsonl"
        return "json"
    return "json"


def _sniff_unknown(path: Path) -> str:
    """Best-effort detection for files without a known extension."""
    try:
        with open(path, "rb") as fh:
            magic = fh.read(4)
    except OSError as exc:  # pragma: no cover - defensive
        raise LoadError(f"Could not read {path}: {exc}") from exc
    if magic == b"PAR1":
        return "parquet"
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            head = fh.read(4096).lstrip()
    except OSError as exc:  # pragma: no cover - defensive
        raise LoadError(f"Could not read {path}: {exc}") from exc
    if head[:1] in ("[", "{"):
        return _sniff_json(path)
    return "csv"


def load(
    path_str: str,
    *,
    sample: int | None = None,
    head: int | None = None,
    delimiter: str | None = None,
    seed: int = 0,
) -> LoadResult:
    """Load a dataset into a DataFrame.

    Parameters
    ----------
    sample:
        If set, randomly sample this many rows from the full dataset.
    head:
        If set, read only the first this-many rows (cheap, streaming for CSV).
    delimiter:
        Override the CSV/TSV field delimiter.
    seed:
        Random seed for reproducible sampling.
    """
    path = Path(path_str)
    if not path.exists():
        raise LoadError(f"File not found: {path}")
    if path.is_dir():
        raise LoadError(f"Expected a file but got a directory: {path}")

    fmt = detect_format(path)
    file_size = path.stat().st_size

    if fmt in ("csv", "tsv"):
        df, total_rows = _load_csv(path, fmt, head=head, delimiter=delimiter)
    elif fmt == "parquet":
        df, total_rows = _load_parquet(path, head=head)
    elif fmt == "jsonl":
        df, total_rows = _load_jsonl(path, head=head)
    elif fmt == "json":
        df, total_rows = _load_json(path, head=head)
    else:  # pragma: no cover - detect_format never returns other values
        raise LoadError(f"Unsupported format: {fmt}")

    sampled = False
    sample_size = None
    # A non-positive sample size is meaningless; ignore it rather than letting
    # pandas raise a bare ValueError. The CLI validates this up front, but the
    # library API must be safe too.
    if sample is not None and sample > 0 and len(df) > sample:
        df = df.sample(n=sample, random_state=seed).reset_index(drop=True)
        sampled = True
        sample_size = sample

    return LoadResult(
        df=df,
        fmt=fmt,
        file_size=file_size,
        total_rows=total_rows if total_rows is not None else len(df),
        sampled=sampled,
        sample_size=sample_size,
    )


def _load_csv(path: Path, fmt: str, *, head: int | None, delimiter: str | None):
    sep = delimiter if delimiter is not None else ("\t" if fmt == "tsv" else ",")
    read_kwargs = {"sep": sep}
    if delimiter is None and fmt == "csv":
        # Let pandas/python sniff the delimiter for plain CSV when not given.
        read_kwargs = {"sep": None, "engine": "python"}
    try:
        if head is not None:
            df = pd.read_csv(path, nrows=head, **read_kwargs)
            return df, None
        df = pd.read_csv(path, **read_kwargs)
    except Exception as exc:
        raise LoadError(f"Failed to parse CSV {path.name}: {exc}") from exc
    return df, len(df)


def _load_parquet(path: Path, *, head: int | None):
    try:
        import pyarrow.parquet as pq  # noqa: F401
    except ImportError as exc:
        raise LoadError(
            "Reading Parquet requires the 'pyarrow' extra. "
            "Install it with:  pip install 'datapeek[parquet]'"
        ) from exc
    try:
        import pyarrow.parquet as pq

        pf = pq.ParquetFile(path)
        total_rows = pf.metadata.num_rows
        if head is not None:
            batch = next(pf.iter_batches(batch_size=head))
            df = batch.to_pandas()
            return df, total_rows
        df = pf.read().to_pandas()
    except Exception as exc:
        raise LoadError(f"Failed to read Parquet {path.name}: {exc}") from exc
    return df, total_rows


def _load_jsonl(path: Path, *, head: int | None):
    records = []
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            for _i, line in enumerate(fh):
                line = line.strip()
                if not line:
                    continue
                if head is not None and len(records) >= head:
                    break
                records.append(json.loads(line))
    except (OSError, json.JSONDecodeError) as exc:
        raise LoadError(f"Failed to read JSON Lines {path.name}: {exc}") from exc
    df = pd.json_normalize(records)
    total = None if head is not None else len(df)
    return df, total


def _load_json(path: Path, *, head: int | None):
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            data = json.load(fh)
    except (OSError, json.JSONDecodeError) as exc:
        raise LoadError(f"Failed to read JSON {path.name}: {exc}") from exc

    if isinstance(data, list):
        records = data
    elif isinstance(data, dict):
        # Heuristic: a dict of equal-length lists is column-oriented; otherwise
        # treat the dict as a single record.
        values = list(data.values())
        if values and all(isinstance(v, list) for v in values):
            lengths = {len(v) for v in values}
            if len(lengths) == 1:
                df = pd.DataFrame(data)
                if head is not None:
                    df = df.head(head)
                    return df, None
                return df, len(df)
        records = [data]
    else:
        raise LoadError(f"Unsupported JSON top-level type in {path.name}: {type(data).__name__}")

    df = pd.json_normalize(records)
    if head is not None:
        df = df.head(head)
        return df, None
    return df, len(df)


def human_size(num_bytes: int) -> str:
    """Human-readable byte size, e.g. '1.4 MB'."""
    size = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024 or unit == "TB":
            if unit == "B":
                return f"{int(size)} {unit}"
            return f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} TB"  # pragma: no cover


def default_report_path(input_path: str) -> str:
    """Compute the default HTML report path next to the input file."""
    p = Path(input_path)
    return os.fspath(p.with_name(p.name + ".datapeek.html"))
