import json

import pytest

pytest.importorskip("mcp.server.mcpserver")
import anyio  # noqa: E402  (comes with mcp)
from mcp.client import Client  # noqa: E402

from perilab_runner.mcp_server import server  # noqa: E402


def call(name, args):
    async def go():
        async with Client(server) as client:
            return await client.call_tool(name, args)
    return anyio.run(go)


def test_list_backends_and_status(tmp_path, monkeypatch):
    cfg = tmp_path / "backends.toml"
    cfg.write_text('[backends.c]\ntype = "slurm"\nhost = "<secret-host>"\n[backends.a]\ntype = "api"\n'
                   'url = "http://<host>:<port>"\n')
    monkeypatch.setenv("PERILAB_RUNNER_CONFIG", str(cfg))
    monkeypatch.chdir(tmp_path)
    r = call("list_backends", {})
    assert not r.is_error
    text = r.content[0].text
    assert '"c"' in text and '"slurm"' in text and "secret-host" not in text and "<host>" not in text

    (tmp_path / "S1" / "x").mkdir(parents=True)
    (tmp_path / "S1" / "x" / "model.yaml").write_text("a: 1\n")
    r = call("status", {"paths": ["S1"]})
    row = json.loads(r.content[0].text)["rows"][0]
    assert (row["case"], row["status"]) == ("S1/x", "new") and "path" not in row

    r = call("compare", {"paths": ["S1"], "metrics": ["runtime"]})
    assert r.content[0].text.splitlines()[0] == "| case | runtime | note |"

    r = call("status", {})  # no project file
    assert r.is_error and "perilab-run.toml" in r.content[0].text


def test_workflow_against_stub_api(tmp_path, monkeypatch):
    from stub_api import Stub
    from test_cli import BAD_LOG, DRY_LOG, OK_LOG

    stub = Stub([(["completed"], DRY_LOG), (["running", "completed"], OK_LOG), (["completed"], BAD_LOG)])
    try:
        (tmp_path / "backends.toml").write_text(f'[backends.s]\ntype = "api"\nurl = "{stub.url}"\npoll_interval = 0\n')
        monkeypatch.setenv("PERILAB_RUNNER_CONFIG", str(tmp_path / "backends.toml"))
        (tmp_path / "perilab-run.toml").write_text('backend = "s"\ncases = "cases"\n')
        for name in ("a", "b"):
            (tmp_path / "cases" / "S" / name).mkdir(parents=True)
            (tmp_path / "cases" / "S" / name / "model.yaml").write_text("PeriLab:\n  Solver: {Final Time: 1.0}\n")
        monkeypatch.chdir(tmp_path)

        def rows(name, args):
            r = call(name, args)
            assert not r.is_error, r.content[0].text
            return json.loads(r.content[0].text)

        out = rows("preflight", {"paths": ["cases/S/a"]})
        assert out["rows"][0]["status"] == "ok" and not out["failed"]
        assert len(rows("submit", {"paths": ["cases/S"]})["rows"]) == 2
        out = rows("wait_and_report", {"paths": ["cases/S"], "timeout": 30})
        status = {r["case"]: r for r in out["rows"]}
        assert status["S/a"]["status"] == "completed" and status["S/a"]["commit"] == "c0ffee1234"
        assert status["S/b"]["status"] == "failed" and "unknown key" in status["S/b"]["diagnosis"]["hints"][0]
        assert out["failed"]
        assert rows("pull", {"paths": ["cases/S/a"]})["rows"][0]["note"].endswith("files")
        assert rows("report", {"paths": ["cases/S/a"]})["rows"][0]["deck_hash"]

        r = call("analyze", {"paths": ["cases/S/a"], "analysis": "tensile", "options": {"force": "F"}})
        assert r.is_error and "disp" in r.content[0].text  # missing option -> readable error, not a crash
        r = call("analyze", {"paths": ["cases/S/a"], "analysis": "nope", "options": {}})
        assert r.is_error and "tensile, field or convergence" in r.content[0].text
    finally:
        stub.close()
