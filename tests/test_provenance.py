import shutil
import subprocess
from pathlib import Path

import pytest

from perilab_runner import case, provenance
from perilab_runner.runner import Runner

LOGS = Path(__file__).parent / "data" / "logs"


def test_from_log():
    p = provenance.from_log((LOGS / "unknown_key.log").read_text())
    assert p["commit"] == "1a2b3c4d-dirty"
    assert p["summary"]["status"] == "aborted" and p["summary"]["ranks"] == "1"
    header = provenance.from_log(" PeriLab version: 3.0.0\n Commit: 0123abcd\n")
    assert (header["commit"], header["version"]) == ("0123abcd", "3.0.0")
    assert provenance.from_log("[Info] nothing\n")["commit"] is None


def test_estimate():
    log = "[Info] Estimated runtime: 1234.5 [s]\n[Info] Estimated filesize: 2.5e8 [b]\n"
    assert provenance.estimate(log) == {"runtime_s": 1234.5, "filesize_b": 2.5e8}


def test_deck_hash(tmp_path):
    (tmp_path / "model.yaml").write_text("a: 1\n")
    (tmp_path / "box.txt").write_text("mesh")
    h = provenance.deck_hash(tmp_path)
    case.update_state(tmp_path, status="x")  # state and results do not change the hash
    (tmp_path / "results").mkdir()
    assert provenance.deck_hash(tmp_path) == h
    (tmp_path / "box.txt").write_text("other mesh")
    assert provenance.deck_hash(tmp_path) != h


@pytest.mark.skipif(not shutil.which("git"), reason="git not installed")
def test_invalidate_marks_exactly_older(tmp_path):
    repo = tmp_path / "PeriLab.jl"
    repo.mkdir()
    git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t"]
    subprocess.run([*git, "init", "-q"], check=True)
    commits = []
    for i in range(3):
        subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", str(i)], check=True)
        commits.append(subprocess.run([*git, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip())
    study = tmp_path / "S"
    for name, commit in [("old", commits[0]), ("same", commits[1][:10]), ("new", commits[2]), ("none", None)]:
        (study / name).mkdir(parents=True)
        (study / name / "model.yaml").write_text("a: 1\n")
        case.write_state(study / name, {"status": "completed", "provenance": {"commit": commit} if commit else {}})

    rows = Runner(project={}, user={}).invalidate([study], commits[1], "bug in X", repo=repo)
    marked = sorted(r["case"] for r in rows if r["note"].startswith("marked invalid"))
    assert marked == ["S/old"]
    assert case.read_state(study / "old")["invalid"]["reason"] == "bug in X"
    assert "invalid" not in case.read_state(study / "same")
