"""Tests for the IO/loader layer."""

from __future__ import annotations

import pytest

from datapeek.io import (
    LoadError,
    default_report_path,
    detect_format,
    human_size,
    load,
)


def test_detect_format_by_extension(tmp_path):
    assert detect_format(tmp_path / "a.csv") == "csv"
    assert detect_format(tmp_path / "a.tsv") == "tsv"
    assert detect_format(tmp_path / "a.parquet") == "parquet"
    assert detect_format(tmp_path / "a.jsonl") == "jsonl"
    assert detect_format(tmp_path / "a.ndjson") == "jsonl"


def test_load_csv(csv_file):
    res = load(csv_file)
    assert res.fmt == "csv"
    assert res.df.shape[1] == 8
    assert res.total_rows == len(res.df)
    assert not res.sampled


def test_load_tsv(tsv_file):
    res = load(tsv_file)
    assert res.fmt == "tsv"
    assert "city" in res.df.columns


def test_load_json_records(json_records_file):
    res = load(json_records_file)
    assert res.fmt == "json"
    assert "city" in res.df.columns


def test_load_jsonl(jsonl_file):
    res = load(jsonl_file)
    assert res.fmt == "jsonl"
    assert len(res.df) > 0


def test_load_parquet(parquet_file):
    res = load(parquet_file)
    assert res.fmt == "parquet"
    assert "score" in res.df.columns
    assert res.total_rows == len(res.df)


def test_sniff_json_vs_jsonl(tmp_path):
    j = tmp_path / "doc.json"
    j.write_text('[{"a":1}]', encoding="utf-8")
    assert detect_format(j) == "json"

    jl = tmp_path / "lines.json"
    jl.write_text('{"a":1}\n{"a":2}\n', encoding="utf-8")
    assert detect_format(jl) == "jsonl"


def test_sniff_unknown_extension_parquet(tmp_path, sample_df):
    p = tmp_path / "mystery.dat"
    sample_df.to_parquet(p, index=False)
    pytest.importorskip("pyarrow")
    assert detect_format(p) == "parquet"


def test_json_columnar(tmp_path):
    p = tmp_path / "cols.json"
    p.write_text('{"a":[1,2,3],"b":[4,5,6]}', encoding="utf-8")
    res = load(str(p))
    assert list(res.df.columns) == ["a", "b"]
    assert len(res.df) == 3


def test_sampling(csv_file):
    res = load(csv_file, sample=20)
    assert res.sampled
    assert len(res.df) == 20
    assert res.sample_size == 20


def test_sampling_smaller_than_data_is_noop(csv_file):
    res = load(csv_file, sample=100000)
    assert not res.sampled


def test_head(csv_file):
    res = load(csv_file, head=10)
    assert len(res.df) == 10


def test_sampling_deterministic(csv_file):
    a = load(csv_file, sample=15, seed=42)
    b = load(csv_file, sample=15, seed=42)
    assert a.df.equals(b.df)


def test_missing_file_raises():
    with pytest.raises(LoadError):
        load("does_not_exist_123.csv")


def test_directory_raises(tmp_path):
    with pytest.raises(LoadError):
        load(str(tmp_path))


def test_custom_delimiter(tmp_path):
    p = tmp_path / "semi.csv"
    p.write_text("a;b;c\n1;2;3\n4;5;6\n", encoding="utf-8")
    res = load(str(p), delimiter=";")
    assert list(res.df.columns) == ["a", "b", "c"]


def test_human_size():
    assert human_size(0) == "0 B"
    assert human_size(512) == "512 B"
    assert human_size(2048) == "2.0 KB"
    assert "MB" in human_size(5 * 1024 * 1024)


def test_default_report_path():
    out = default_report_path("/tmp/foo.csv")
    assert out.endswith("foo.csv.datapeek.html")
