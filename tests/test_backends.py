import os
import time
from pathlib import Path

import pytest
from stub_api import Stub

from perilab_runner import backends, case
from perilab_runner.backends.base import csv_progress, final_time
from perilab_runner.backends.slurm import remote_path

FAKE = Path(__file__).parent / "fake_slurm"
PULL = ["*.csv", "*.log", "*.txt"]
DECK = "PeriLab:\n  Solver:\n    Final Time: 0.02\n"


@pytest.fixture
def c(tmp_path):
    d = tmp_path / "proj" / "S1" / "c1"
    d.mkdir(parents=True)
    (d / "model.yaml").write_text(DECK)
    (d / "box.txt").write_text("mesh input")
    return d


def results(d):
    return sorted(p.name for p in (d / "results").iterdir())


def test_progress_helpers():
    multistep = {"Multistep Solver": {"Step 1": {"Final Time": 1.0}, "Step 2": {"Final Time": 3.0}}}
    assert final_time({"PeriLab": multistep}) == 3.0
    assert csv_progress("Time,Fx", "1.5,2", 3.0) == 0.5
    assert csv_progress("Fx", "2", 3.0) is None


def test_api_interrupt_resubmit_complete(c):
    stub = Stub([["running", "interrupted"], ["running", "completed"]])
    try:
        b = backends.get({"name": "a", "type": "api", "url": stub.url, "max_parallel_ranks": 8}, {})
        case.update_state(c, job={"ranks": 4})
        assert b.submit(c) == "j0"
        assert b"num_procs" in stub.posts[0] and b"model.yaml" in stub.posts[0] and b"box.txt" in stub.posts[0]
        assert b.state(c)[0] == "running"
        (c / "results").mkdir()
        status, _, detail = b.state(c)
        assert (status, detail) == ("queued", "resubmitted after interruption (1/3)")
        assert (c / "results_interrupted_j0").is_dir()
        assert b.state(c)[0] == "running"
        assert b.state(c) == ("completed", 1.0, None)
        s = case.read_state(c)
        assert (s["job_id"], s["retries"], s["status"], s["runtime"], s["ranks"]) == ("j1", 1, "completed", 60.0, 4)
        assert b.pull(c, PULL) == ["perilab.log", "results/out.csv", "model_2026.log", "console.txt"]
        assert "# j1" in (c / "results" / "out.csv").read_text()
        assert "box.txt" not in results(c)  # input file, not fetched back
        b.pull(c, PULL, exodus=True)
        assert "out.e" in results(c)
        assert b.version() == "abc1234"
        assert b.capacity([4]) == (4, 4)
    finally:
        stub.close()


def test_api_retries_exhausted(c):
    stub = Stub([["interrupted"]])
    try:
        b = backends.get({"name": "a", "type": "api", "url": stub.url, "retries": 0}, {})
        b.submit(c)
        assert b.state(c)[0] == "failed"
    finally:
        stub.close()


SLURM = {"name": "cl", "type": "slurm", "host": "fakehost", "workdir": "$HOME/runs", "julia_project": "$HOME/env",
         "account": "<acc>", "partition": "<part>", "modules": ["<mod-a>", "<mod-b>"],
         "env": {"SOME_VAR": "$HOME/x"}, "ranks": 16, "time_limit": "24:00:00"}


def test_slurm_render(c):
    b = backends.get(SLURM, {"studies": {"S1": {"ranks": 2}}})
    text = b.render(c, b.job_params(c))
    for line in ("#SBATCH --ntasks=2", "#SBATCH --account=<acc>", "#SBATCH --partition=<part>",
                 "#SBATCH --time=24:00:00", "module load <mod-a> <mod-b>", 'export SOME_VAR="$HOME/x"',
                 'srun julia -t 1 --project="$HOME/env" -e \'using PeriLab;', "exit $rc"):
        assert line in text, line
    assert "{{" not in text
    assert [remote_path(p) for p in ("$HOME/runs", "${HOME}", "/scratch")] == ["runs", ".", "/scratch"]


@pytest.fixture
def fake_cluster(tmp_path, monkeypatch):
    remote = tmp_path / "remote"
    remote.mkdir()
    monkeypatch.setenv("FAKE_REMOTE", str(remote))
    monkeypatch.setenv("PATH", f"{FAKE}{os.pathsep}{os.environ['PATH']}")
    return remote


def test_slurm_submit_state_pull(c, fake_cluster, tmp_path):
    cfg = dict(SLURM, modules=[])
    b = backends.get(cfg, {"root": str(tmp_path / "proj")})
    assert b.submit(c) == "1001"
    rdir = fake_cluster / "runs" / "proj" / "S1" / "c1"
    assert (rdir / "job.sh").is_file() and (rdir / "box.txt").is_file()
    assert case.read_state(c)["remote_dir"] == "runs/proj/S1/c1"
    assert b.state(c) == ("completed", 1.0, None)
    assert case.read_state(c)["runtime"] == 5.0
    assert sorted(b.pull(c, PULL)) == ["model_2026_11_28_10_00_00.log", "model_mesh.txt", "out.csv", "run.log"]
    assert "box.txt" not in results(c)
    assert "Commit: abc1234" in b.log(c)


def test_slurm_failed_job(c, fake_cluster, tmp_path, monkeypatch):
    monkeypatch.setenv("FAKE_JULIA_FAIL", "1")
    b = backends.get(dict(SLURM, modules=[]), {"root": str(tmp_path / "proj")})
    b.submit(c)
    assert b.state(c) == ("failed", 0.5, "slurm state FAILED")  # progress shows how far it got
    # pending job: squeue's reason becomes the detail
    (fake_cluster / ".sacct_1001").write_text("PENDING|Unknown|Unknown\n")
    (fake_cluster / ".squeue").write_text("(ReqNodeNotAvail, Reserved for maintenance)\n")
    assert b.state(c) == ("queued", 0.5, "ReqNodeNotAvail, Reserved for maintenance")
    # cancelled while queued: never started, so no runtime
    case.update_state(c, started=None)
    (fake_cluster / ".sacct_1001").write_text("CANCELLED by 1|None|2026-11-28T10:00:05\n")
    assert b.state(c)[0] == "failed" and case.read_state(c)["runtime"] is None


def run_local(c, **cfg):
    b = backends.get({"name": "loc", "type": "local", "julia": str(FAKE / "julia"), "julia_project": "/x", **cfg})
    b.submit(c)
    for _ in range(100):
        status = b.state(c)
        if status[0] != "running":
            return b, status
        time.sleep(0.05)
    raise AssertionError("local run did not finish")


def test_local(c):
    b, status = run_local(c)
    assert status == ("completed", 1.0, None)
    assert sorted(b.pull(c, PULL)) == ["model_2026_11_28_10_00_00.log", "model_mesh.txt", "run.log"]
    assert {"out.csv", "model_mesh.txt"} <= set(results(c))
    assert "Commit" in b.log(c)


def test_local_failure(c, monkeypatch):
    monkeypatch.setenv("FAKE_JULIA_FAIL", "1")
    assert run_local(c)[1] == ("failed", None, "exit code 1")
