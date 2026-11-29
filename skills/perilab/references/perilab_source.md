# Finding things in PeriLab.jl

Repository: https://github.com/PeriHub/PeriLab.jl

## Parameter schema

Prefer the schema over reading source code:

- `PeriLab --json_schema` (CLI) or `PeriLab.print_json_schema()` prints the JSON Schema of the input deck:
  keys, types, defaults, allowed values.
- The HTTP server serves the same schema at `GET /schema`.
- The parameter definitions themselves live in `src/Support/Parameters/` (`Spec/` builds the schema and input
  checks, `Input/` the deck sections).

## Source layout

| Path | Contents |
|---|---|
| `src/PeriLab.jl` | entry points: `PeriLab.run(file; output_dir, dry_run, silent, no_strict, ...)`, CLI flags |
| `src/Models/Material`, `Thermal`, `Damage`, `Additive`, `Contact`, `Degradation` | model implementations by type |
| `src/Models/Pre_calculation` | pre-calculations (shape tensor, deformation gradient, ...) |
| `src/Models/Model_Factory.jl` | model initialisation, critical time step |
| `src/Core/Solver` | solvers (Verlet, static, multistep) |
| `src/Compute` | compute classes (`Node_Set_Data`, `Nearest_Point_Data`, ...) |
| `src/IO` | input/output, logging (log file location) |
| `src/Core/BC_manager.jl` | boundary conditions |

## Useful run options

- `dry_run = true`: validates the deck and estimates runtime and output size (used by `preflight`).
- `no_strict = true`: unknown keys become warnings instead of errors (do not use to hide version differences).
- At the end of the log, `[Summary]` lines report status, first error, commit, ranks, steps, runtime and whether
  NaN was detected.
