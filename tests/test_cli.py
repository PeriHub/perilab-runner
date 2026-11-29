"""End to end: perilab-run against the stub API server."""

import json

import pytest
from stub_api import Stub

from perilab_runner import case
from perilab_runner.cli import main

BAD_LOG = ("PeriLab version: 3.0.0\n[Error] Input errors (1):\n  Solver.Verlet.Safety: unknown key\n"
           '[Summary] status=aborted error="Input errors (1)"\n[Summary] commit=feedbeef01\n')
OK_LOG = "PeriLab version: 3.0.0\n[Info] Step: 10 / 10\n[Summary] status=completed\n[Summary] commit=c0ffee1234\n"
DRY_LOG = "[Info] Estimated runtime: 754.2 [s]\n[Info] Estimated filesize: 3.1e7 [b]\n[Summary] commit=c0ffee1234\n"


@pytest.fixture
def project(tmp_path, monkeypatch):
    def setup(scripts):
        stub = Stub(scripts)
        (tmp_path / "backends.toml").write_text(
            f'[backends.stub]\ntype = "api"\nurl = "{stub.url}"\npoll_interval = 0\n')
        monkeypatch.setenv("PERILAB_RUNNER_CONFIG", str(tmp_path / "backends.toml"))
        (tmp_path / "perilab-run.toml").write_text('backend = "stub"\ncases = "cases"\n')
        for name in ("a_ok", "b_bad", "c_pending"):
            d = tmp_path / "cases" / "S1" / name
            d.mkdir(parents=True)
            (d / "model.yaml").write_text("PeriLab:\n  Solver:\n    Final Time: 1.0\n")
        (tmp_path / "cases" / "S1" / "c_pending" / "PENDING").write_text("needs mesh\n")
        monkeypatch.chdir(tmp_path)
        return stub
    yield setup


def test_submit_wait_report(project, capsys):
    # b_bad: the server says completed (PeriLab exits 0 on abort), the log [Summary] says aborted
    stub = project([(["running", "completed"], OK_LOG), (["completed"], BAD_LOG)])
    try:
        assert main(["submit", "cases/S1", "--wait"]) == 1  # one case failed
        out = capsys.readouterr().out.splitlines()
        assert out[0].startswith("S1/a_ok") and "completed" in out[0] and "commit c0ffee1234" in out[0]
        assert out[1].startswith("S1/b_bad") and "failed" in out[1]
        assert any(ln.startswith("    hint: unknown key: version difference between backends") for ln in out)
        assert "    log: Solver.Verlet.Safety: unknown key" in out
        assert any(ln.startswith("S1/c_pending") and "pending" in ln for ln in out)

        assert main(["submit", "cases/S1"]) == 1  # nothing resubmitted, b_bad is still failed
        assert len(stub.posts) == 2
        assert "already submitted" in capsys.readouterr().out

        assert main(["report", "cases/S1/a_ok", "--json"]) == 0
        row = json.loads(capsys.readouterr().out)[0]
        assert row["commit"] == "c0ffee1234" and len(row["deck_hash"]) == 16 and row["runtime"] == 60.0
        assert sorted(p.name for p in (case.discover(["cases/S1"])[0] / "results").iterdir()) == [
            "box.txt", "console.txt", "model_2026.log", "out.csv", "perilab.log"]  # box.txt is no input here
    finally:
        stub.close()


def test_preflight(project, capsys):
    stub = project([(["completed"], DRY_LOG), (["failed"], BAD_LOG)])
    try:
        assert main(["preflight", "cases/S1"]) == 1
        out = capsys.readouterr().out
        assert "S1/a_ok" in out and "ok" in out and "est. 12m34s, 31 MB output, PeriLab c0ffee1234 on stub" in out
        assert b"--dry_run" in stub.posts[0]
        assert case.read_state(case.discover(["cases/S1"])[0])["estimate"]["runtime_s"] == 754.2
        assert "hint: unknown key" in out
    finally:
        stub.close()


def test_status_without_project(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PERILAB_RUNNER_CONFIG", str(tmp_path / "none.toml"))
    assert main(["status"]) == 2
    assert "no perilab-run.toml" in capsys.readouterr().err
