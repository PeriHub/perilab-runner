import subprocess
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "check_no_endpoints.sh"


def run(*files, env_dir):
    env = {"PATH": "/usr/bin:/bin", "HOME": str(env_dir), "PERILAB_RUNNER_CONFIG": str(env_dir / "backends.toml")}
    return subprocess.run(["bash", str(SCRIPT), *map(str, files)], capture_output=True, text=True, env=env)


def test_rejects_endpoints(tmp_path):
    # assembled at runtime so this file itself passes the check
    bad = {"ip.txt": "server at 10.20.30" + ".40 port 8000",
           "v6.txt": "addr fe80:" + ":1a2b",
           "url.txt": "url = 'https:" + "//cluster.example.org/x'"}
    for name, text in bad.items():
        (tmp_path / name).write_text(text + "\n")
        r = run(tmp_path / name, env_dir=tmp_path)
        assert r.returncode == 1, name
        assert name in r.stderr


def test_accepts_placeholders(tmp_path):
    f = tmp_path / "ok.toml"
    f.write_text('url = "http://<host>:<port>"\nlocal = "http://localhost:8000"\nsee https://github.com/PeriHub\n'
                 'time_limit = "24:00:00"\nversion 1.10.2\nip 127.0.0.1\nuvx --from git+https://.../x@<tag>\n'
                 "pairs = box[1::2]\n")
    r = run(f, env_dir=tmp_path)
    assert r.returncode == 0, r.stderr


def test_forbidden_names(tmp_path):
    (tmp_path / "forbidden.txt").write_text("# private\nsecret-cluster\n\n")
    f = tmp_path / "a.md"
    f.write_text("ssh Secret-Cluster\n")
    assert run(f, env_dir=tmp_path).returncode == 1
    f.write_text("ssh <ssh-alias>\n")
    assert run(f, env_dir=tmp_path).returncode == 0


def test_repo_is_clean(tmp_path):
    r = subprocess.run(["bash", str(SCRIPT)], capture_output=True, text=True, cwd=SCRIPT.parents[1])
    assert r.returncode == 0, r.stderr
