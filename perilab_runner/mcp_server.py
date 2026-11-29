"""MCP server (stdio): the CLI commands as tools with the same rows, limited in size for agent context."""

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from . import config
from .runner import Runner, failed

MAX_ROWS = 50

server = MCPServer(
    "perilab-runner",
    instructions="Run PeriLab simulations. Workflow: preflight -> submit (or wait_and_report) -> report. "
                 "Paths are case folders (with model.yaml) or study folders, relative to the project root.",
)


def _rows(rows, limit=MAX_ROWS):
    """Rows without local absolute paths, at most `limit`; `failed` mirrors the CLI exit code."""
    out = {"rows": [{k: v for k, v in r.items() if k != "path"} for r in rows[:limit]], "failed": failed(rows)}
    if len(rows) > limit:
        out["truncated"] = len(rows) - limit
    return out


def _call(f, *errors):
    """f() with user errors (bad config, missing files, `errors`) passed to the agent as ToolError."""
    try:
        return f()
    except (config.ConfigError, FileNotFoundError, *errors) as e:
        raise ToolError(str(e)) from None


def _run(fn, *args):
    return _rows(_call(lambda: fn(Runner(), *args)))  # fresh Runner: config edits apply without a restart


@server.tool()
def submit(paths: list[str], backend: str | None = None, force: bool = False, preflight: bool = False) -> dict:
    """Submit cases/studies (within backend capacity). Skips submitted and PENDING cases unless force."""
    return _run(Runner.submit, paths, backend, force, preflight)


@server.tool()
def status(paths: list[str] | None = None) -> dict:
    """State and progress per case; without paths: all active cases of the project."""
    return _run(Runner.status, paths)


@server.tool()
def wait_and_report(paths: list[str], timeout: float = 600) -> dict:
    """Wait up to `timeout` seconds (submitting waiting cases, pulling finished ones), then report. Cases still
    running are reported as such; call again to keep waiting."""
    return _run(Runner.wait, paths, timeout)


@server.tool()
def pull(paths: list[str], exodus: bool = False) -> dict:
    """Download results (CSV, logs, mesh text files; Exodus only with exodus=True) into <case>/results/."""
    return _run(Runner.pull, paths, exodus)


@server.tool()
def report(paths: list[str]) -> dict:
    """Status, PeriLab commit, deck hash, invalid flag; for failures, empty CSVs or NaN: log lines and a hint."""
    return _run(Runner.report, paths)


@server.tool()
def preflight(paths: list[str], backend: str | None = None) -> dict:
    """PeriLab dry run on the backend (1 rank): deck validation, estimated runtime/output size, PeriLab version."""
    return _run(Runner.preflight, paths, backend)


@server.tool()
def analyze(paths: list[str], analysis: str, options: dict) -> dict:
    """Generic analysis, results stored in .run.json (analysis.<name>):
    - tensile: options force, disp (CSV columns), optional window, fit [u0, u1], median, osc_threshold, name;
    - field: options var (Exodus nodal variable), optional step, box [x0,x1,y0,y1,z0,z1], node_set, axis, nbins;
    - convergence: options h, quantity (specs as in compare metrics) over the cases of a resolution series."""
    if analysis not in ("tensile", "field", "convergence"):
        raise ToolError("analysis must be tensile, field or convergence")
    rows = _call(lambda: Runner().analyze(paths, analysis, **options), TypeError)  # TypeError: bad options
    for r in rows:  # keep agent context small: drop per-point curves and bins beyond a summary
        res = r.get("result", {})
        res.pop("curve", None)
        if len(res.get("bins", [])) > 20:
            res["bins"] = res["bins"][:20]
    return _rows(rows)


@server.tool()
def compare(paths: list[str], metrics: list[str] | None = None) -> str:
    """Markdown table: differing deck parameters plus metrics (analysis.<name>.<key>, runtime, deck:<path>,
    csv:<column>[@last|max|min|mean]); invalid and failed runs are marked."""
    from .analysis.compare import render

    columns, rows = _call(lambda: Runner().compare(paths, metrics or []))
    return render(columns, rows[:MAX_ROWS]) + (f"\n({len(rows) - MAX_ROWS} more rows)" if len(rows) > MAX_ROWS else "")


@server.tool()
def verify(backend: str | None = None, folder: str | None = None, tests: list[str] | None = None,
           timeout: float = 900) -> dict:
    """Verification suite (elastic box E_eff/E, thermal slab alpha_eff/alpha vs analytic solutions) on a backend.
    Status per test: pass, failed, xfail (known upstream bug), XPASS (known bug apparently fixed). Pass the same
    `folder` again to resume after a timeout."""
    from .verify import verify as run_verify

    return _run(run_verify, backend, folder, tests, timeout)


@server.tool()
def list_backends() -> list[dict]:
    """Configured backends: names and types only (never URLs or hosts)."""
    backends = _call(config.load_user).get("backends", {})
    return [{"name": n, "type": b.get("type")} for n, b in backends.items()]


def main():
    server.run()
