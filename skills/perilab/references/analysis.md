# Interpreting results

## Tools

- `analyze tensile --force <col> --disp <col>`: start of loading (last zero displacement), break (force drops to
  zero), cut of non-physical spikes before the break, running median, moving mean over `--window` (use one wave
  transit in displacement), stiffness `k` from a linear fit in `--fit U0 U1` (default 10–40 % of the displacement
  at peak), `F_max_raw/median/smooth`, `u_break`, `oscillation` = rms(raw − fit)/mean(fit). A warning above
  `--osc-threshold` (10 %) means the loading is probably too fast for quasi-static: slow it down before reading
  strengths.
- `analyze field --var <name> [--node-set N | --box x0 x1 y0 y1 z0 z1] [--axis z --nbins 10] [--step -1]`:
  mean/min/max/std of an Exodus nodal field, optionally binned (e.g. means over height). Needs `pull --exodus`.
- `analyze convergence --h <spec> --quantity <spec>` over the cases of a resolution series: value per level,
  observed order from the three finest levels, Richardson extrapolation, warnings for oscillating or
  non-shrinking differences.
- `compare --metric <spec>`: columns are the deck parameters that differ, plus metrics.
- Specs: `analysis.<name>.<key>`, `runtime`, `deck:<path>`, `csv:<column>[@last|max|min|mean]`.

## Sanity checks

Before reading anything into a result:

- **Stiffness:** a uniaxial test of an elastic block should give E_eff ≈ E. Measure strain between two probe
  points away from the clamps, not from the clamp displacement.
- **Thermal diffusivity:** 1-D conduction against the analytic slab solution should give α_eff ≈ α.
- **Convergence first:** refine the mesh (or dt) in a series and check that the quantity of interest converges
  before interpreting differences between parameter variants.
- **Anisotropic grids and horizon scaling:** check E_eff and α_eff separately for each grid; scaling can bias
  stiffness and especially conduction strongly.
- **Damping biases strength:** numerical damping and loading rate change peak forces; check that the force
  oscillation around a smooth fit is small (quasi-static).
- **Fixed damage criteria scale strength with stiffness:** with a critical stretch, a stiffer material breaks at
  a proportionally higher force; do not read strength trends as independent results.
- **NaN or empty CSV:** never evaluate; `report` flags these.
- **Provenance:** compare only runs whose commit and deck hash (`report`) you know; invalidate runs from
  PeriLab versions with known bugs.
