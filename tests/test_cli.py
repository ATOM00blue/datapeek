"""End-to-end CLI tests."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from datapeek.cli import main, run


def test_cli_basic_creates_report(csv_file, capsys):
    code = run([csv_file])
    assert code == 0
    report = Path(csv_file + ".datapeek.html")
    assert report.exists()
    assert "<svg" in report.read_text(encoding="utf-8")


def test_cli_custom_output(csv_file, tmp_path):
    out = tmp_path / "custom.html"
    code = run([csv_file, "-o", str(out)])
    assert code == 0
    assert out.exists()


def test_cli_no_html(csv_file, tmp_path):
    code = run([csv_file, "--no-html"])
    assert code == 0
    assert not Path(csv_file + ".datapeek.html").exists()


def test_cli_json_stdout(csv_file, capsys):
    code = run([csv_file, "--json", "--no-html"])
    assert code == 0
    out = capsys.readouterr().out
    data = json.loads(out)
    assert data["dataset"]["n_columns"] == 8
    assert "columns" in data
    assert "alerts" in data


def test_cli_json_to_file(csv_file, tmp_path):
    target = tmp_path / "p.json"
    code = run([csv_file, "--json", str(target), "--no-html"])
    assert code == 0
    data = json.loads(target.read_text(encoding="utf-8"))
    assert data["datapeek_version"]


def test_cli_sample(csv_file, tmp_path):
    out = tmp_path / "s.html"
    code = run([csv_file, "--sample", "20", "-o", str(out)])
    assert code == 0
    assert out.exists()


def test_cli_fail_on_issues(tmp_path):
    # Dataset with a guaranteed high-null column -> should exit 3.
    bad = tmp_path / "bad.csv"
    rows = ["a,b"]
    for i in range(100):
        a = "" if i < 80 else str(i)
        rows.append(f"{a},{i}")
    bad.write_text("\n".join(rows), encoding="utf-8")
    code = run([str(bad), "--no-html", "--fail-on-issues", "-q"])
    assert code == 3


def test_cli_fail_on_issues_clean(tmp_path):
    good = tmp_path / "good.csv"
    # Unique rows, no nulls, balanced categories, modest-cardinality numeric.
    rows = ["seq,cat,num"]
    for i in range(100):
        rows.append(f"{i},c{i % 5},{i % 11}")
    good.write_text("\n".join(rows), encoding="utf-8")
    code = run([str(good), "--no-html", "--fail-on-issues", "-q"])
    assert code == 0


def test_cli_missing_file_errors():
    code = run(["nope_does_not_exist.csv"])
    assert code == 1


def test_cli_no_args_shows_help(capsys):
    code = run([])
    assert code == 2
    out = capsys.readouterr().out
    assert "usage" in out.lower()


def test_cli_quiet(csv_file, tmp_path, capsys):
    out = tmp_path / "q.html"
    code = run([csv_file, "-q", "-o", str(out)])
    assert code == 0
    captured = capsys.readouterr()
    # No big table on stdout in quiet mode.
    assert "Columns" not in captured.out


def test_module_entrypoint(csv_file, tmp_path):
    out = tmp_path / "m.html"
    proc = subprocess.run(
        [sys.executable, "-m", "datapeek", csv_file, "-o", str(out), "-q"],
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stderr
    assert out.exists()


def test_version_flag(capsys):
    with pytest.raises(SystemExit) as exc:
        run(["--version"])
    assert exc.value.code == 0
    assert "datapeek" in capsys.readouterr().out


def test_main_wrapper(csv_file, tmp_path):
    out = tmp_path / "w.html"
    assert main([csv_file, "-o", str(out), "-q"]) == 0
