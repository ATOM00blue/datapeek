"""Shared fixtures: small synthetic datasets written to a temp dir."""

from __future__ import annotations

import json
import random

import pandas as pd
import pytest


def _make_dataframe(n: int = 200, seed: int = 7) -> pd.DataFrame:
    rng = random.Random(seed)
    rows = []
    cities = ["Paris", "Tokyo", "Lagos", "Lima", "Oslo"]
    for i in range(n):
        rows.append(
            {
                "id": i,
                "age": rng.randint(18, 70) if i % 25 else None,  # some nulls
                "score": round(rng.gauss(50, 12), 2),
                "city": rng.choice(cities),
                "active": rng.choice([True, False]),
                "constant": "same",
                "email": f"user{i}@example.com",
                "notes": "x" * rng.randint(0, 5),
            }
        )
    # Inject a couple of clear outliers and a duplicate row.
    rows[0]["score"] = 100000.0
    rows[1]["score"] = -99999.0
    rows.append(dict(rows[5]))  # duplicate
    return pd.DataFrame(rows)


@pytest.fixture
def sample_df() -> pd.DataFrame:
    return _make_dataframe()


@pytest.fixture
def csv_file(tmp_path, sample_df) -> str:
    p = tmp_path / "data.csv"
    sample_df.to_csv(p, index=False)
    return str(p)


@pytest.fixture
def tsv_file(tmp_path, sample_df) -> str:
    p = tmp_path / "data.tsv"
    sample_df.to_csv(p, index=False, sep="\t")
    return str(p)


@pytest.fixture
def json_records_file(tmp_path, sample_df) -> str:
    p = tmp_path / "data.json"
    p.write_text(sample_df.to_json(orient="records"), encoding="utf-8")
    return str(p)


@pytest.fixture
def jsonl_file(tmp_path, sample_df) -> str:
    p = tmp_path / "data.jsonl"
    with open(p, "w", encoding="utf-8") as fh:
        for rec in sample_df.to_dict(orient="records"):
            fh.write(json.dumps(rec, default=str) + "\n")
    return str(p)


@pytest.fixture
def parquet_file(tmp_path, sample_df) -> str:
    pytest.importorskip("pyarrow")
    p = tmp_path / "data.parquet"
    sample_df.to_parquet(p, index=False)
    return str(p)
