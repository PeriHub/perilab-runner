from pathlib import Path

import pytest

from perilab_runner.diagnosis import check_csv, diagnose

LOGS = Path(__file__).parent / "data" / "logs"


@pytest.mark.parametrize("log, hint", [
    ("unknown_key", "version difference between backends"),
    ("missing_field", "missing pre-calculation"),
    ("sigbus", "shared memory exhausted"),
    ("nan", "reduce dt or the safety factor"),
    ("file_not_found", "check case files"),
])
def test_patterns(log, hint):
    d = diagnose((LOGS / f"{log}.log").read_text())
    assert len(d["hints"]) == 1 and hint in d["hints"][0], d["hints"]


def test_lines_and_summary_error():
    d = diagnose((LOGS / "unknown_key.log").read_text())
    assert d["errors"][0].startswith("Input errors (1)")  # [Summary] error= first
    assert d["errors"][1] == "[Error] Input errors (1):"
    assert not any("[Summary]" in ln for ln in d["tail"])
    d = diagnose('[Error] Model "Bond based" fails\n[Summary] status=aborted error="Model \'Bond based\' fails"\n')
    assert d["errors"] == ["Model 'Bond based' fails"]  # same error, quotes swapped by [Summary]
    assert diagnose((LOGS / "nan.log").read_text())["warnings"] == [
        "[Warn] Temperature contains NaN or Inf values in block 1"]


def test_info_lines_are_not_inf():
    assert diagnose("[Info] Init Solver\n[Info] done\n")["hints"] == []


def test_csv(tmp_path):
    ok, empty, nan = tmp_path / "ok.csv", tmp_path / "empty.csv", tmp_path / "nan.csv"
    ok.write_text("Time,F\n0.1,1.0\n")
    empty.write_text("Time,F\n")
    nan.write_text("Time,F\n0.1,1.0\n0.2,NaN\n")
    assert check_csv([ok]) is None
    assert check_csv([ok, empty]) == "empty.csv: no data rows"
    assert check_csv([nan]) == "nan.csv: NaN in column F at Time=0.2"
    assert "reduce dt" in diagnose("", [nan])["hints"][0]
