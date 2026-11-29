---
name: perilab
description: Run, monitor and evaluate PeriLab peridynamics simulations with perilab-runner (HTTP API server, Slurm cluster or local Julia). Use when submitting PeriLab decks (model.yaml), building parameter sweeps, checking job status, diagnosing failed or NaN runs, or comparing results.
---

# PeriLab with perilab-runner

Use the MCP tools (`submit`, `status`, `wait_and_report`, `pull`, `report`, `preflight`, `analyze`, `compare`,
`verify`, `list_backends`) or the CLI `perilab-run <command> ... --json`. Both return one row per case with the same fields.

## Concepts

- **Case:** a folder with `model.yaml` plus every file the deck needs (mesh, node sets, G-code, tables, .so).
  Results go to `<case>/results/`, state to `<case>/.run.json`. A `PENDING` file (with a reason) blocks submission.
- **Study:** a folder of cases. Every command accepts cases or studies.
- **Backend:** where cases run, named in the user config; the project picks one in `perilab-run.toml`.
  `list_backends` shows names and types; never ask for or print URLs or hosts.

## Workflow

1. **Build cases** with a small script using `perilab_runner.deck` (`load`, `set`, `product`, `write_case`).
   `write_case(..., base=base)` records the parameter diff, `job={"ranks": 8}` sets the job size per case.
2. **Preflight** new or changed decks: `preflight` runs a PeriLab dry run on the target backend and reports
   validation errors, estimated runtime/output size and the PeriLab version there. Fix errors before submitting.
3. **Submit and wait:** `submit` then `wait_and_report` (MCP; call again while cases are still running), or
   `perilab-run submit <study> --wait`. Submitted cases are skipped; use `force` only to deliberately rerun.
   **Long runs** (cluster queues, runs over ~10 min, `preflight`/`estimate` tell): do not loop `wait_and_report`
   or `status`. Submit, then start `perilab-run wait <study> --json` once as a background command (it exits when
   all cases are done, then report) and do other work meanwhile. Without background commands, check `status`
   rarely, at intervals matched to the runtime estimate. `wait` is restartable: rerun it after an interruption.
4. **Report:** failed cases, empty CSVs and NaN come with the relevant log lines and a hint. Act on the hint
   before resubmitting.
5. **Evaluate** after the sanity checks (`references/analysis.md`): `analyze tensile` (force–displacement),
   `analyze field` (Exodus field statistics), `analyze convergence` (resolution series), then `compare` for a
   table with the varied parameters as columns. Prefer these over ad-hoc scripts; results land in `.run.json`.

Before trusting a backend (new PeriLab version, new cluster), run `verify` on it: E_eff/E and α_eff/α against
analytic solutions. `xfail` marks known upstream bugs; `XPASS` means one seems fixed.

## Pitfalls

- Results of different PeriLab versions are not comparable without checking: `report` shows the commit; mark
  outdated runs with `perilab-run invalidate --before <commit> --reason "..."`.
- Keys unknown on one backend usually mean different PeriLab versions (preflight shows the version).
- Several parallel multi-rank jobs in a container can die with SIGBUS (shared memory): lower ranks or the
  backend's `max_parallel_ranks`.
- Explicit runs with too large a fixed dt finish with NaN; `report` flags NaN in CSVs and logs.
- Never write endpoints, hosts or accounts into project files; they belong in the user config only.

## References

- `references/running.md`: backends, job sizes, diagnosis, Slurm/API specifics.
- `references/analysis.md`: interpreting results and sanity checks.
- `references/perilab_source.md`: where keys and models live in PeriLab.jl, parameter schema.
