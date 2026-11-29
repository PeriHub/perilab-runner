"""Backend auto-selection, runtime estimate, remote analysis, cleanup."""

import argparse
import os
import sys
from pathlib import Path

import pytest

from perilab_runner import case, estimate
from perilab_runner.cli import clean
from perilab_runner.runner import Runner

FAKE = Path(__file__).parent / "fake_slurm"
ROOT = Path(__file__).resolve().parents[1]


def mkcase(d, deck="PeriLab:\n  Solver: {Final Time: 1.0}\n", **state):
    d.mkdir(parents=True)
    (d / "model.yaml").write_text(deck)
    if state:
        case.write_state(d, state)
    return d


def test_auto_picks_first_with_capacity(tmp_path, monkeypatch):
    user = {"backends": {"a": {"type": "local", "julia_project": "/x", "max_parallel": 1},
                         "down": {"type": "local", "julia_project": "/x"},
                         "b": {"type": "local", "julia_project": "/x", "max_parallel": 5}}}
    r = Runner(project={"backends": ["down", "a", "b"]}, user=user)
    down = r.backend("down")
    monkeypatch.setattr(down, "capacity", lambda active=(): (_ for _ in ()).throw(OSError("unreachable")))
    pick = r.auto()
    cases = [mkcase(tmp_path / "S" / f"c{i}") for i in range(3)]
    assert [pick(c).name for c in cases] == ["a", "b", "b"]
    full = Runner(project={"backends": ["a", "b"]},
                  user={"backends": {n: {"type": "local", "julia_project": "/x", "max_parallel": 0} for n in "ab"}})
    assert full.auto()(cases[0]).name == "a"  # nothing free: wait on the first


def test_time_helpers():
    assert estimate.parse_time("24:00:00") == 86400 and estimate.parse_time("1-02:00:00") == 93600
    assert estimate.parse_time("30") == 1800 and estimate.parse_time("10:30") == 630
    assert estimate.fmt_time(93600) == "1-02:00:00"
    assert estimate.time_limit(100) == "00:10:00"  # minimum
    assert estimate.time_limit(4000, 2.0) == "02:13:20"
    assert estimate.time_limit(1e6, 2.0, "24:00:00") == "1-00:00:00"  # capped


def test_estimate_from_history_and_dry_run(tmp_path):
    study = tmp_path / "S"
    for i, (runtime, ranks) in enumerate([(100.0, 4), (220.0, 4)]):
        c = mkcase(study / f"old{i}", status="completed", backend="cl", runtime=runtime, ranks=ranks)
        (c / "results").mkdir()
        (c / "results" / "model_1.log").write_text("Number of nodes  ..........  1000\n[Info] Step: 100 / 100\n")
    deck = ("PeriLab:\n  Discretization: {Type: Text File, Input Mesh File: m.txt}\n"
            "  Solver: {Initial Time: 0.0, Final Time: 2.0, Verlet: {Fixed dt: 0.01}}\n")
    new = mkcase(study / "new", deck, estimate={"runtime_s": 1600.0, "backend": "cl"})
    (new / "m.txt").write_text("header: x y z\n" + "0 0 0\n" * 2000)
    assert estimate.deck_size(new) == (2000, 200)
    e = estimate.estimate(new, 8, "cl", case.discover([study]))
    # rates 100*4/1e5 = 0.004, 220*4/1e5 = 0.0088 -> median 0.0064 s rank/(node step); x 2000*200/8 = 320 s
    assert e["sources"]["history"] == pytest.approx(320.0) and e["sources"]["history_runs"] == 2
    assert e["sources"]["dry_run"] == 200.0 and e["runtime_s"] == pytest.approx(320.0)

    user = {"backends": {"cl": {"type": "slurm", "host": "h", "julia_project": "/x", "ranks": 8,
                                "time_limit": "24:00:00"}}}
    r = Runner(project={}, user=user)
    rows = r.estimate([new], "cl")
    assert "5m20s on 8 ranks" in rows[0]["note"] and "time limit 00:10:40" in rows[0]["note"]
    assert r.backend("cl").job_params(new)["time_limit"] == "00:10:40"
    case.update_state(new, job={"time_limit": "01:00:00"})  # explicit wins
    assert r.backend("cl").job_params(new)["time_limit"] == "01:00:00"


def test_dry_run_is_only_a_lower_bound_for_am_and_multistep(tmp_path):
    assert estimate.slows_down({"PeriLab": {"Steps": {"a": {"Final Time": 1.0}, "b": {"Final Time": 2.0}}}})
    assert not estimate.slows_down({"PeriLab": {"Solver": {"Final Time": 1.0}}})
    am = mkcase(tmp_path / "S" / "am", "PeriLab:\n  Models: {Additive Models: {A: {}}}\n  Solver: {Final Time: 1.0}\n",
                estimate={"runtime_s": 100.0, "backend": "cl", "planned_s": 50.0, "planned_ranks": 1})  # stale plan
    e = estimate.estimate(am, 1, "cl", [am])
    assert e["runtime_s"] is None and e["sources"] == {"dry_run_lower_bound": 100.0}
    r = Runner(project={}, user={"backends": {"cl": {"type": "slurm", "host": "h", "julia_project": "/x",
                                                     "time_limit": "24:00:00"}}})
    assert "lower bound" in r.estimate([am], "cl")[0]["note"]
    assert r.backend("cl").job_params(am)["time_limit"] == "24:00:00"  # backend limit until a run completes


@pytest.fixture
def cluster(tmp_path, monkeypatch):
    remote = tmp_path / "remote"
    remote.mkdir()
    monkeypatch.setenv("FAKE_REMOTE", str(remote))
    monkeypatch.setenv("PATH", f"{FAKE}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("PYTHONPATH", str(ROOT))
    user = {"backends": {"cl": {"type": "slurm", "host": "h", "workdir": "$HOME/runs", "julia_project": "/x",
                                "remote_python": sys.executable, "max_parallel": 3}}}
    return remote, Runner(project={"root": str(tmp_path / "proj")}, user=user)


def test_slurm_capacity(cluster):
    remote, r = cluster
    (remote / ".squeue").write_text("11\n12\n")
    assert r.backend("cl").capacity() == (1, None)


def test_remote_analysis(cluster, tmp_path, monkeypatch):
    numpy = pytest.importorskip("numpy")
    # the fake ssh sets HOME to the fake remote, which hides user site-packages: pass numpy's location explicitly
    monkeypatch.setenv("PYTHONPATH", f"{ROOT}{os.pathsep}{Path(numpy.__file__).parents[1]}")
    remote, r = cluster
    c = mkcase(tmp_path / "proj" / "S" / "c1")
    r.backend("cl").submit(c)
    rres = remote / "runs" / "proj" / "S" / "c1" / "results"
    u = [i * 0.002 for i in range(2001)]
    (rres / "big.csv").write_text("Time,U,F\n" + "".join(f"{i},{x},{1000 * x if x < 3 else 0}\n"
                                                          for i, x in enumerate(u)))
    rows = r.analyze([c], "tensile", remote=True, force="F", disp="U", fit=[0.5, 2.0], name="tensile")
    assert rows[0]["status"] == "ok" and "(on cl)" in rows[0]["note"]
    assert case.read_state(c)["analysis"]["tensile"]["k"] == pytest.approx(1000.0)
    assert not (c / "results" / "big.csv").exists()  # data never moved
    rows = r.analyze([c], "tensile", remote=True, force="nope", disp="U")
    assert rows[0]["status"] == "failed" and "nope" in rows[0]["note"]


def args(**kw):
    return argparse.Namespace(**{"paths": [], "older_than": None, "invalid": False, "dry_run": False, "yes": False,
                                 "json": False, **kw})


def test_clean(cluster, tmp_path, monkeypatch, capsys):
    remote, r = cluster
    monkeypatch.chdir(tmp_path)
    (tmp_path / "backends.toml").write_text(
        f'[backends.cl]\ntype = "slurm"\nhost = "h"\njulia_project = "/x"\nremote_python = "{sys.executable}"\n')
    monkeypatch.setenv("PERILAB_RUNNER_CONFIG", str(tmp_path / "backends.toml"))
    study = tmp_path / "S"
    c1 = mkcase(study / "c1", status="completed", finished=1.0, backend="cl", remote_dir="runs/p/S/c1")
    (remote / "runs/p/S/c1").mkdir(parents=True)
    (remote / "runs/p/S/c1/out.e").write_text("x" * 5000)
    for f in ("results/out.e", "results/out.csv", "core", "core.txt", "results_interrupted_j0/a.csv",
              ".preflight/model.yaml"):
        (c1 / f).parent.mkdir(parents=True, exist_ok=True)
        (c1 / f).write_text("data")
    c2 = mkcase(study / "c2")  # no .run.json
    (c2 / "results").mkdir()
    (c2 / "results" / "out.e").write_text("x")
    c3 = mkcase(study / "c3", status="running")
    (c3 / "results").mkdir()
    (c3 / "results" / "out.e").write_text("x")
    c4 = mkcase(study / "c4", status="completed", invalid={"reason": "bug"}, finished=1.0)
    (c4 / "core.123").write_text("dump")

    assert clean(args(paths=[study], dry_run=True)) == 0
    out = capsys.readouterr().out
    assert "S/c1" in out and "S/c4" in out and "S/c2" not in out and "S/c3" not in out
    assert "remote runs/p/S/c1" in out and "INVALID" in out
    assert clean(args(paths=[study], yes=True)) == 2  # --yes needs a filter
    assert clean(args(paths=[study], yes=True, invalid=True)) == 0
    assert not (c4 / "core.123").exists() and (c1 / "core").exists()
    assert clean(args(paths=[study]), ask=lambda _: "n") == 0 and (c1 / "core").exists()
    assert clean(args(paths=[study]), ask=lambda _: "y") == 0
    assert not any((c1 / f).exists() for f in ("results/out.e", "core", "results_interrupted_j0", ".preflight"))
    assert (c1 / "results" / "out.csv").exists() and (c1 / "core.txt").exists()  # never results or other files
    assert not (remote / "runs/p/S/c1").exists() and case.read_state(c1)["remote_cleaned"]
    assert (c2 / "results" / "out.e").exists() and (c3 / "results" / "out.e").exists()
    with pytest.raises(RuntimeError, match="suspicious"):
        r.backend("cl").remove(["runs"])
