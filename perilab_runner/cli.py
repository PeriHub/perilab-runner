"""Command line entry point `perilab-run`: compact text (one line per case) or --json."""

import argparse
import json
import sys
from pathlib import Path

from . import __version__, config
from .runner import Runner, failed, fmt_seconds


def render(rows):
    w = min(max((len(r["case"]) for r in rows), default=4), 48)
    out = []
    for r in rows:
        out.append(f"{r['case']:<{w}}  {r['status']:<9}  {fmt_seconds(r.get('runtime')):>7}  {r['note']}".rstrip())
        d = r.get("diagnosis")
        if d:
            out += [f"    hint: {h}" for h in d["hints"]]
            if d["csv"]:
                out.append(f"    csv: {d['csv']}")
            out += [f"    log: {ln}" for ln in (d["errors"][:3] or d["tail"][-3:])]
    return "\n".join(out) or "no cases"


def parser():
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--json", action="store_true", help="machine-readable output")
    p = argparse.ArgumentParser(prog="perilab-run", description="Run and evaluate PeriLab simulations.")
    p.add_argument("--version", action="version", version=f"perilab-run {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)

    def cmd(name, help, nargs="+"):
        s = sub.add_parser(name, parents=[common], help=help)
        s.add_argument("paths", nargs=nargs, type=Path, help="cases or studies")
        return s

    s = cmd("submit", "upload and submit cases")
    s.add_argument("--backend", help="backend name, or auto (first allowed backend with free capacity)")
    s.add_argument("--wait", action="store_true", help="also wait, pull and report")
    s.add_argument("--preflight", action="store_true", help="dry run first, submit only cases that pass")
    s.add_argument("--force", action="store_true", help="resubmit already submitted cases")
    s.add_argument("--timeout", type=float, help="with --wait: give up waiting after this many seconds")
    cmd("status", "state per case (default: active cases of the project)", nargs="*")
    s = cmd("wait", "block until done, then pull and report")
    s.add_argument("--timeout", type=float)
    s = cmd("pull", "download results")
    s.add_argument("--exodus", action="store_true", help="also Exodus files")
    cmd("report", "status, diagnosis and provenance per case")
    s = cmd("preflight", "PeriLab dry run on the target backend")
    s.add_argument("--backend")
    s = cmd("invalidate", "mark results of older PeriLab commits as invalid")
    s.add_argument("--before", required=True, help="PeriLab commit; runs on strict ancestors are marked")
    s.add_argument("--reason", required=True)
    s.add_argument("--repo", help="PeriLab.jl git checkout (default: PERILAB_REPO or perilab_repo in backends.toml)")
    s = cmd("compare", "comparison table: differing deck parameters plus metrics")
    s.add_argument("--metric", action="append", default=[],
                   help='analysis.<name>.<key>, runtime, deck:<path>, csv:<column>[@last|max|min|mean]')
    s.add_argument("--format", choices=("md", "csv", "json"), default="md")

    an = sub.add_parser("analyze", help="generic analyses (needs the analysis extra)").add_subparsers(
        dest="analysis", required=True)
    s = an.add_parser("tensile", parents=[common], help="force-displacement: stiffness, F_max, break, oscillation")
    s.add_argument("paths", nargs="+", type=Path)
    s.add_argument("--force", required=True, help="CSV column of the force (e.g. a Node_Set_Data sum)")
    s.add_argument("--disp", required=True, help="CSV column of the displacement")
    s.add_argument("--csv", help="CSV file name in results/ (default: the one with both columns)")
    s.add_argument("--window", type=float, help="moving-mean width in displacement (e.g. one wave transit)")
    s.add_argument("--fit", type=float, nargs=2, metavar=("U0", "U1"), help="stiffness fit displacement window")
    s.add_argument("--median", type=int, default=5, help="running median points")
    s.add_argument("--osc-threshold", type=float, default=0.1)
    s.add_argument("--name", default="tensile", help="key under which the result is stored")
    s.add_argument("--remote", action="store_true", help="run next to the results on the backend (Slurm)")
    s = an.add_parser("field", parents=[common], help="statistics of an Exodus nodal field over a node group")
    s.add_argument("paths", nargs="+", type=Path)
    s.add_argument("--var", required=True)
    s.add_argument("--step", type=int, default=-1)
    s.add_argument("--box", type=float, nargs=6, metavar=("X0", "X1", "Y0", "Y1", "Z0", "Z1"))
    s.add_argument("--node-set")
    s.add_argument("--axis", choices=("x", "y", "z"), help="bin along this axis")
    s.add_argument("--nbins", type=int, default=10)
    s.add_argument("--name", help="key under which the result is stored (default field_<var>)")
    s.add_argument("--remote", action="store_true", help="run next to the results on the backend (Slurm)")
    s = an.add_parser("convergence", parents=[common], help="observed order over a resolution series")
    s.add_argument("paths", nargs="+", type=Path, help="the cases of the series (or their study)")
    s.add_argument("--h", required=True, help="resolution spec, e.g. deck:Blocks.Part.Horizon")
    s.add_argument("--quantity", required=True, help="quantity spec, e.g. csv:U25x@last or analysis.tensile.k")

    s = sub.add_parser("verify", parents=[common], help="verification suite against analytic references")
    s.add_argument("--backend")
    s.add_argument("--dir", type=Path, help="folder for the cases (default: new temp folder); reuse to resume")
    s.add_argument("--test", action="append", help="run only these tests (repeatable)")
    s.add_argument("--timeout", type=float, help="give up waiting after this many seconds")

    s = cmd("estimate", "runtime estimate from the dry run and earlier runs (sets the Slurm time limit)")
    s.add_argument("--backend")
    s = cmd("clean", "list (and delete) Exodus files, core dumps, old run folders, remote folders", nargs="*")
    s.add_argument("--older-than", type=float, metavar="DAYS")
    s.add_argument("--invalid", action="store_true", help="only runs marked invalid")
    s.add_argument("--dry-run", action="store_true", help="only list")
    s.add_argument("--yes", action="store_true", help="delete without asking (needs --older-than or --invalid)")

    sub.add_parser("mcp", help="start the MCP server (stdio)")
    return p


ANALYSIS_OPTS = {"tensile": ("force", "disp", "csv", "window", "fit", "median", "osc_threshold", "name"),
                 "field": ("var", "step", "box", "node_set", "axis", "nbins", "name"),
                 "convergence": ("h", "quantity")}


def run(a):
    r = Runner()
    if a.cmd == "submit":
        rows = r.submit(a.paths, a.backend, a.force, a.preflight)
        return r.wait(a.paths, a.timeout) if a.wait else rows
    if a.cmd == "status":
        return r.status(a.paths)
    if a.cmd == "wait":
        return r.wait(a.paths, a.timeout)
    if a.cmd == "pull":
        return r.pull(a.paths, a.exodus)
    if a.cmd == "report":
        return r.report(a.paths)
    if a.cmd == "preflight":
        return r.preflight(a.paths, a.backend)
    if a.cmd == "invalidate":
        return r.invalidate(a.paths, a.before, a.reason, a.repo)
    if a.cmd == "analyze":
        return r.analyze(a.paths, a.analysis, getattr(a, "remote", False),
                         **{k: getattr(a, k) for k in ANALYSIS_OPTS[a.analysis]})
    if a.cmd == "estimate":
        return r.estimate(a.paths, a.backend)
    if a.cmd == "verify":
        from .verify import TESTS, verify

        unknown = set(a.test or ()) - set(TESTS)
        if unknown:
            raise config.ConfigError(f"unknown test(s) {', '.join(sorted(unknown))}; known: {', '.join(TESTS)}")
        rows = verify(r, a.backend, a.dir, a.test, a.timeout)
        print(f"cases in {Path(rows[0]['path']).parent}", file=sys.stderr)
        return rows
    raise AssertionError(a.cmd)


def clean(a, ask=input):
    """List; delete only after confirmation, or with --yes plus a filter (SPEC feature 12)."""
    r = Runner()
    rows, plan = r.clean(a.paths, a.older_than, a.invalid)
    print(json.dumps(rows, indent=1) if a.json else render(rows))
    if a.dry_run or not plan:
        return 0
    total = f"{len(plan)} cases, {sum(p['size'] for p in plan) / 1e6:.1f} MB"
    if a.yes:
        if a.older_than is None and not a.invalid:
            print("error: --yes needs a filter (--older-than or --invalid)", file=sys.stderr)
            return 2
    else:
        interactive = ask is not input or sys.stdin.isatty()
        if not interactive or ask(f"delete the files above ({total})? [y/N] ").strip().lower() != "y":
            print("nothing deleted" + ("" if interactive else " (no terminal: use --yes with a filter)"),
                  file=sys.stderr)
            return 0
    r.clean_delete(plan)
    print(f"deleted ({total})", file=sys.stderr)
    return 0


def main(argv=None):
    a = parser().parse_args(argv)
    if a.cmd == "mcp":
        try:
            from .mcp_server import main as serve
        except ImportError:
            print('error: the MCP server needs the mcp extra: pip install "perilab-runner[mcp]"', file=sys.stderr)
            return 2
        serve()
        return 0
    try:
        if a.cmd == "compare":
            from .analysis.compare import render as render_table

            print(render_table(*Runner().compare(a.paths, a.metric), "json" if a.json else a.format))
            return 0
        if a.cmd == "clean":
            return clean(a)
        rows = run(a)
    except (config.ConfigError, FileNotFoundError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    print(json.dumps(rows, indent=1) if a.json else render(rows))
    return 1 if failed(rows) else 0


if __name__ == "__main__":
    raise SystemExit(main())
