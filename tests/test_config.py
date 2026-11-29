import pytest

from perilab_runner import config


@pytest.fixture
def user_cfg(tmp_path, monkeypatch):
    p = tmp_path / "backends.toml"
    p.write_text('[backends.c]\ntype = "slurm"\nworkdir = "$HOME/runs"\njulia_project = "${ENVDIR}/env"\n'
                 'env = { A = "$UNSET_VAR_X/a" }\n[backends.bad]\ntype = "cloud"\n')
    monkeypatch.setenv("PERILAB_RUNNER_CONFIG", str(p))
    monkeypatch.setenv("ENVDIR", "/opt")
    return p


def test_expansion_keeps_home(user_cfg):
    b = config.load_user()["backends"]["c"]
    assert b["workdir"] == "$HOME/runs"
    assert b["julia_project"] == "/opt/env"
    assert b["env"]["A"] == "$UNSET_VAR_X/a"


def test_project_merge_and_upward_search(tmp_path):
    (tmp_path / "perilab-run.toml").write_text('backend = "c"\ncases = "sim/cases"\n[studies.S1]\nranks = 4\n'
                                              'time_limit = "01:00:00"\n')
    (tmp_path / "perilab-run.local.toml").write_text('backend = "local"\n[studies.S1]\nranks = 8\n')
    sub = tmp_path / "sim" / "deep"
    sub.mkdir(parents=True)
    p = config.load_project(sub)
    assert p["root"] == str(tmp_path.resolve())
    assert p["backend"] == "local"
    assert p["studies"]["S1"] == {"ranks": 8, "time_limit": "01:00:00"}
    assert p["cases"] == str(tmp_path.resolve() / "sim/cases")
    assert p["pull"] == config.DEFAULT_PULL


def test_no_project(tmp_path):
    assert config.load_project(tmp_path) == {"pull": config.DEFAULT_PULL, "root": None}


def test_backend_selection(user_cfg):
    assert config.backend(project={"backend": "c"})["name"] == "c"
    with pytest.raises(config.ConfigError, match="no backend selected.*configured: c, bad"):
        config.backend(project={})
    with pytest.raises(config.ConfigError, match="unknown backend 'x'.*backends.example.toml"):
        config.backend("x", project={})
    with pytest.raises(config.ConfigError, match="type must be one of"):
        config.backend("bad", project={})


def test_missing_user_config(tmp_path, monkeypatch):
    monkeypatch.setenv("PERILAB_RUNNER_CONFIG", str(tmp_path / "nope.toml"))
    with pytest.raises(config.ConfigError, match="examples/backends.example.toml"):
        config.load_user()
