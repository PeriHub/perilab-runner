# perilab-runner

Headless tool for running and evaluating [PeriLab](https://github.com/PeriHub/PeriLab.jl) simulations from
scripts and AI coding agents: a PeriLab HTTP server, Slurm clusters over ssh, or local runs.
Specification: [docs/SPEC.md](docs/SPEC.md), plan: [docs/PLAN.md](docs/PLAN.md).

Status: pre-release; all planned milestones (M0–M7) implemented, real runs so far only on a local backend.

## Install

The CLI, from a tagged git version (`<tag>`, e.g. `v0.1.0`):

```sh
uv tool install "perilab-runner[mcp] @ git+https://github.com/PeriHub/perilab-runner@<tag>"
# or without installing: uvx --from "perilab-runner[mcp] @ git+https://github.com/PeriHub/perilab-runner@<tag>" perilab-run --help
```

Then set up the configuration (below).

### Claude Code

As a plugin (skill plus MCP server; the repository is its own marketplace):

```sh
claude plugin marketplace add PeriHub/perilab-runner
claude plugin install perilab-runner@perihub
```

Or only the MCP server:

```sh
claude mcp add perilab-runner -- uvx --from "perilab-runner[mcp] @ git+https://github.com/PeriHub/perilab-runner@<tag>" perilab-run mcp
```

### opencode

In `opencode.json`:

```json
{
  "mcp": {
    "perilab-runner": {
      "type": "local",
      "command": ["uvx", "--from", "perilab-runner[mcp] @ git+https://github.com/PeriHub/perilab-runner@<tag>",
                  "perilab-run", "mcp"],
      "enabled": true
    }
  }
}
```

### pi and other agents without MCP

Install the CLI (above) and copy `skills/perilab/` into the agent's skills directory; the skill uses
`perilab-run ... --json`. Harnesses without skills read `AGENTS.md`.

### Development

```sh
pip install -e ".[dev,mcp]"
pytest && ruff check . && scripts/check_no_endpoints.sh
```

Inside this repository, Claude Code picks up `.mcp.json` and runs the server from the working tree.

## Configuration

1. Copy `examples/backends.example.toml` to `~/.config/perilab-runner/backends.toml` (or point
   `PERILAB_RUNNER_CONFIG` at another file) and fill in your backends. This file is never committed.
   An optional `forbidden.txt` next to it lists private names (hosts, accounts) that the commit check rejects.
2. Copy `examples/perilab-run.example.toml` to `perilab-run.toml` in your project root. Local overrides go to
   `perilab-run.local.toml` (git-ignored).

Job size per case: backend `ranks`/`threads`/`time_limit` < project `[studies.<study>]` < `job` in the case's
`.run.json` (set by `deck.write_case(..., job={"ranks": 8})`).

## Cases

A case is a folder with `model.yaml` plus every file the deck needs. A `PENDING` file (with a reason) marks a case
that cannot run yet. Run state, provenance and the parameter diff live in `<case>/.run.json`; results go to
`<case>/results/`.

```python
from perilab_runner import deck

base = deck.load("base/model.yaml")
sweep = {"Models.Thermal Models.Thermal.Thermal Conductivity": [0.12, 0.25, 0.4],
         "Blocks.Part.Horizon": [0.6, 1.2, 1.8]}
for name, d in deck.product(base, sweep):
    deck.write_case("cases/K_sweep", name, d, files=["base/box.txt"], base=base)
```

Keys containing a dot are escaped as `\.`, or pass the path as a list.

## Commands

All commands take cases or studies, print one line per case (`case  status  runtime  note`) or JSON with
`--json`, and exit non-zero if a case failed.

| Command | Does |
|---|---|
| `perilab-run submit <paths> [--backend B\|auto] [--wait] [--preflight] [--force]` | Submit (within backend capacity); skips submitted and `PENDING` cases. `--wait` also waits, pulls and reports. `auto` picks the first backend of the project's `backends` list with free capacity. |
| `perilab-run status [<paths>]` | State and progress; without paths all active cases of the project. |
| `perilab-run wait <paths> [--timeout S]` | Submits waiting cases as capacity frees, polls, pulls, reports. Safe to restart. |
| `perilab-run pull <paths> [--exodus]` | Results matching `pull` patterns into `<case>/results/` (logs and mesh files next to the deck too). |
| `perilab-run report <paths>` | Status, PeriLab commit, deck hash, invalid flag; for failures, empty CSVs or NaN: log lines and a hint. |
| `perilab-run preflight <paths>` | PeriLab dry run (1 rank): validation, estimated runtime and output size, PeriLab version. |
| `perilab-run invalidate <paths> --before <commit> --reason "..."` | Marks runs on older PeriLab commits (needs a PeriLab.jl checkout). |
| `perilab-run analyze tensile <paths> --force COL --disp COL [--window W] [--fit U0 U1]` | Stiffness, F_max (raw/median/smoothed), break, spike cut, oscillation warning. |
| `perilab-run analyze field <paths> --var V [--node-set N \| --box ...] [--axis z]` | Statistics of an Exodus nodal field over a node group, optional binning. |
| `perilab-run analyze convergence <paths> --h SPEC --quantity SPEC` | Value per level, observed order, extrapolation, non-convergence warning. |
| `perilab-run compare <paths> [--metric SPEC ...] [--format md\|csv\|json]` | Table: deck parameters that differ between cases plus metrics. |
| `perilab-run verify [--backend B] [--dir D] [--test NAME]` | Verification suite against analytic references (below). |
| `perilab-run estimate <paths> [--backend B]` | Runtime from the dry run and earlier runs of the study (runtime × ranks / (nodes × steps)); sets the Slurm time limit to estimate × `time_factor` (2). |
| `perilab-run clean [<paths>] [--older-than DAYS] [--invalid] [--dry-run] [--yes]` | Lists Exodus files, core dumps, interrupted results, preflight and remote run folders with sizes; deletes after confirmation, or with `--yes` plus a filter. Never touches CSVs, logs, active cases or folders without `.run.json`. |
| `perilab-run mcp` | MCP server (stdio) with the tools `submit`, `status`, `wait_and_report`, `pull`, `report`, `preflight`, `analyze`, `compare`, `verify`, `list_backends`. |

`analyze tensile|field --remote` runs the analysis next to the results on a Slurm backend (needs `remote_python`
with `perilab-runner[analysis]` installed there); only the result comes back.

Analyses need the extra: `pip install "perilab-runner[analysis]"`. Results are stored in `.run.json` under
`analysis.<name>`. Metric/value specs: `analysis.tensile.k`, `runtime`, `deck:Blocks.Part.Horizon`,
`csv:<column>[@last|max|min|mean]`. The functions are also usable from Python (`perilab_runner.analysis`).

Failure hints come from `perilab_runner/diagnosis.toml` (regex → hint); add patterns there.

## Verification suite

`perilab-run verify --backend <name>` generates small cases (1 rank each), runs them on the backend and compares
against analytic references:

| Test | Reference | Tolerance |
|---|---|---|
| `elastic_box_iso` | uniaxial bar, E_eff = E (Correspondence Elastic + ZEC) | 5 % |
| `elastic_box_scaled` | same with Horizon Mesh Scaling 2/2 | 15 % |
| `elastic_box_aniso_scaled` | same on an anisotropic grid with scaling | 15 %, xfail (NaN at step 1) |
| `thermal_slab_iso` | 1-D conduction in z vs the analytic slab series, fit of α_eff/α (bond based) | 10 %, xfail (0.77) |
| `thermal_slab_scaled_bond` | bond based with anisotropic scaling: PeriLab must reject the deck | rejection |
| `thermal_slab_scaled_corr` | same with anisotropic grid and scaling (Correspondence) | 10 % |

Statuses: `pass`, `failed`, `xfail` (known upstream bug), `XPASS` (known bug apparently fixed: update
`perilab_runner/verify.py`). The cases stay in `--dir` (default: a new temp folder, printed on stderr); pass the
same `--dir` again to resume after a timeout.

The test suite only checks the evaluation logic on synthetic data. **Manual check** after changes to the
generators or a PeriLab update: run `perilab-run verify --backend <local or cluster>` and compare the values with
the previous run (each case should finish in under 2 minutes on 1 rank).
