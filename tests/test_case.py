import json

from perilab_runner import case


def make(d, *files):
    d.mkdir(parents=True)
    for f in ("model.yaml", *files):
        (d / f).write_text("x")
    return d


def test_discover(tmp_path):
    study = tmp_path / "S1"
    a = make(study / "a", "mesh.txt")
    b = make(study / "b", "PENDING")
    make(study / "a" / "results" / "nested")  # inside a case: not a separate case
    make(study / "results_old" / "c")
    assert case.discover([study]) == [a.resolve()]
    assert case.discover([study], include_pending=True) == [a.resolve(), b.resolve()]
    assert case.discover([a / "model.yaml", a]) == [a.resolve()]
    assert case.pending(b) == "x"


def test_upload_files(tmp_path):
    c = make(tmp_path / "c", "mesh.txt", "lib.so", "PENDING", ".run.json", "model_2026.log")
    (c / "results").mkdir()
    assert [p.name for p in case.upload_files(c)] == ["model.yaml", "lib.so", "mesh.txt"]


def test_state_roundtrip(tmp_path):
    c = make(tmp_path / "c")
    assert case.read_state(c) == {}
    case.update_state(c, backend="b", job_id="7")
    case.update_state(c, status="completed")
    assert json.loads((c / ".run.json").read_text()) == {"backend": "b", "job_id": "7", "status": "completed"}
    assert not (c / ".run.json.tmp").exists()
