# Running cases

## Configuration layers

- User config `~/.config/perilab-runner/backends.toml` (or `PERILAB_RUNNER_CONFIG`): backends with endpoints.
  Private, never committed. Missing config → every command stops with a pointer to the example.
- Project config `perilab-run.toml` (searched upwards from the working directory): `backend`, `cases`, `pull`
  patterns, `[studies.<name>]` overrides. `perilab-run.local.toml` overrides it locally.
- Job size: backend `ranks`/`threads`/`time_limit` < `[studies.<study>]` < `job` in the case's `.run.json`.

## Commands

| CLI | MCP | Notes |
|---|---|---|
| `submit <paths> [--backend B] [--force] [--preflight] [--wait]` | `submit` | Submits within capacity; others wait as `waiting`. |
| `status [<paths>]` | `status` | Polls active cases; no paths = all active cases of the project. |
| `wait <paths> [--timeout S]` | `wait_and_report` | Submits waiting cases, polls, pulls finished ones, reports. Restartable. |
| `pull <paths> [--exodus]` | `pull` | CSV, logs, mesh text files; Exodus only on request. |
| `report <paths>` | `report` | Commit, deck hash, invalid flag, diagnosis. |
| `preflight <paths>` | `preflight` | Dry run, 1 rank, in `<case>/.preflight/`. |
| `invalidate <paths> --before C --reason R` | – | Needs a PeriLab.jl checkout (`--repo`). |
| `estimate <paths>` | – | Runtime from dry run and earlier runs; sets the Slurm time limit (× `time_factor`). |
| `clean [<paths>] --dry-run` | – | Lists Exodus files, core dumps, old run folders. Deleting needs the user's confirmation: never pass `--yes` without being asked. |

`submit --backend auto` picks the first backend of the project's `backends` list with free capacity.
`analyze tensile|field --remote` evaluates on the cluster next to large Exodus files (needs `remote_python`).

Row fields: `case` (study/case), `status` (new, pending, waiting, queued, running, completed, failed; preflight:
ok/failed), `runtime` (s), `note`, and for problems `diagnosis` {`hints`, `errors`, `warnings`, `tail`, `csv`}.
Exit code / `failed` is true if any case failed or has a diagnosis.

## Diagnosis hints

| Pattern | Meaning |
|---|---|
| unknown key | the backend runs a PeriLab version without that key |
| field does not exist | a pre-calculation (e.g. Shape Tensor) is missing |
| SIGBUS | shared memory exhausted: fewer parallel ranks |
| NaN / Inf | numerical instability: reduce dt or the safety factor |
| input file not found | a file the deck references is not in the case folder |

Patterns live in `perilab_runner/diagnosis.toml`.

## Backends

- **api:** PeriLab HTTP server. Uploads `model.yaml` plus all other top-level files of the case. Resubmits
  automatically when the server reports `interrupted` (restart), up to `retries`; old results are kept in
  `results_interrupted_<job>`. `max_parallel` and `max_parallel_ranks` limit concurrent jobs and ranks.
- **slurm:** copies the case to `<workdir>/<project>/<study>/<case>` via scp and submits a generated job
  script. Modules are loaded inside the job (compute node), paths are exported with `$HOME` (Julia does not expand
  `~`). State via `sacct`, progress from the last `Time` row of the CSV.
- **local:** runs Julia in the case folder in the background; results are already local.

## PeriLab output locations

The log `<deck>_<timestamp>.log` and importer mesh `.txt` may sit next to the deck (older PeriLab) or in
`results/`; pull handles both. Multistep times continue across steps, so progress is the last `Time` relative to
the largest `Final Time`.
