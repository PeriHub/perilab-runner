# Changelog

## Unreleased

- M0: package skeleton, BSD-3-Clause, endpoint check (pre-commit + CI), example configs.
- M1: `config` (user/project config, `.local.toml` merge, `$VAR` expansion keeping `$HOME`), `case`
  (discovery, upload files, atomic `.run.json`), `deck` (get/set by path, sweeps, `write_case` with parameter diff
  and per-case job overrides).
- M2: backends `api` (resubmit on interruption, `max_parallel`/`max_parallel_ranks`), `slurm` (ssh/scp, job
  template with modules loaded on the compute node, sacct, CSV progress), `local` (detached Julia process);
  pull of results plus log/mesh files next to the deck.
- M3: CLI `submit/status/wait/pull/report/preflight/invalidate` with `--json`; failure diagnosis
  (`diagnosis.toml`, empty/NaN CSV); provenance (deck hash, commit from the log `[Summary]`/header or the backend);
  preflight via PeriLab dry run with runtime/filesize estimate.
- M4: MCP server (`perilab-run mcp`, tools mirror the CLI, row limit, backend names/types only); skill
  `skills/perilab` with references; Claude Code plugin and marketplace manifests, `.mcp.json`; install docs for
  Claude Code, opencode and pi.
- M5: analysis module (`analysis` extra): CSV and Exodus readers, field statistics and binning, tensile analysis
  (reproduces the reference peaks of the migrated evaluation within 0.02 %), convergence (observed order,
  extrapolation, warnings), `compare` tables; CLI `analyze tensile|field|convergence`, `compare`; MCP tools
  `analyze`, `compare`. Endpoint check no longer flags slices like `x[1::2]`.
- M6: verification suite (`perilab-run verify`, MCP `verify`): elastic box iso/scaled (E_eff/E) and thermal slab
  iso/scaled bond/corr (α_eff/α vs the analytic series), xfail for known upstream bugs, resumable via `--dir`.
  Checked on local PeriLab 3.0.0: elastic iso 1.000 and scaled 1.007 pass; the four known bugs show as xfail.
  Backends accept `max_parallel`.
- M7: `submit --backend auto` (project `backends` list, capacity incl. `squeue` for Slurm), `estimate` (dry run +
  earlier runs; Slurm time limit = estimate × `time_factor`), `analyze --remote` on Slurm (`remote_python`),
  `clean` (lists sizes; deletes only after confirmation or `--yes` plus a filter).
- Checked against real backends: runs whose log `[Summary]` says `aborted` are `failed` (PeriLab exits 0 on
  abort); API `/health` fields `perilab_commit`/`perilab_version`, rank limit counts the server's active ranks;
  endpoint check skips IP/URL patterns in lockfiles; skill: background `wait` for long runs.
- `submit` estimates Slurm time limits itself; PeriLab's dry run (timed on the first steps) is only a lower bound
  for AM/multistep decks, which keep the backend limit until a run of the study completes. `status` shows
  Slurm's pending reason. Verify cases ask for 15 min. Hints for Slurm timeouts and MPI library mismatches.
  Verify: `thermal_slab_scaled_bond` expects PeriLab's rejection, `thermal_slab_scaled_corr` is no longer xfail.
- Slurm job script sets `OPAL_PREFIX` to the system Open MPI (OpenMPI_jll otherwise points it at its artifact).
  Verify passes identically on local, API and Slurm (PeriLab 657749380).
