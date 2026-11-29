# Agent notes

Using the tool (running PeriLab simulations): read `skills/perilab/SKILL.md` and its `references/`.
Short version: `perilab-run preflight <study>`, then `perilab-run submit <study> --wait --json`, then
`perilab-run report <study> --json`; act on the `diagnosis.hints` of failed cases.

Developing the tool:
- Spec: `docs/SPEC.md`; milestones: `docs/PLAN.md`.
- Never put endpoints, host names, accounts, partitions, module names or personal paths in repo files.
  Run `scripts/check_no_endpoints.sh` before proposing a commit.
- Checks: `pytest`, `ruff check .`. Tests use the stub API (`tests/stub_api.py`) and fake cluster commands
  (`tests/fake_slurm/`), never real servers.
