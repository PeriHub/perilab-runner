"""Shared backend logic: job parameters, run state bookkeeping, pull selection, progress."""

import csv
import io
import time
from datetime import datetime
from fnmatch import fnmatch
from pathlib import Path

import yaml

from .. import case as _case
from ..provenance import deck_hash

ACTIVE = ("queued", "running")
EXODUS = ("*.e", "*.exo")
RESULTS = "results"


def run_code(dry_run=False):
    """Julia one-liner run in the case folder (no single quotes: it goes into '...' in shell scripts)."""
    dry = ", dry_run = true" if dry_run else ""
    return (f'using PeriLab; t = @elapsed PeriLab.run("model.yaml"; output_dir = "results", silent = true{dry}); '
            'println("perilab-runner: done in ", round(t; digits = 1), " s"); exit()')


def timestamp(v):
    """Epoch seconds from a number or an ISO string; None if unknown."""
    if v in (None, "", "Unknown", "None"):
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        pass
    try:
        return datetime.fromisoformat(str(v).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def final_time(deck):
    """Largest "Final Time" in the deck. Multistep times continue, so this is the end of the last step."""
    found = []

    def walk(node):
        if isinstance(node, dict):
            for k, v in node.items():
                if k == "Final Time" and isinstance(v, (int, float)):
                    found.append(float(v))
                walk(v)

    walk(deck)
    return max(found, default=None)


def csv_progress(header, last, t_end):
    """Progress 0..1 from the CSV header line and last row (Time column) relative to t_end."""
    try:
        cols = next(csv.reader(io.StringIO(header)))
        row = next(csv.reader(io.StringIO(last)))
        return round(min(1.0, float(row[cols.index("Time")]) / t_end), 3)
    except (StopIteration, ValueError, IndexError, ZeroDivisionError, TypeError):
        return None


class Backend:
    poll_interval = 60  # seconds, used by wait

    def __init__(self, cfg, project=None):
        self.cfg = cfg
        self.name = cfg["name"]
        self.project = project or {}

    # --- interface ---------------------------------------------------------------------------------------------
    def submit(self, case, dry_run=False):
        """Start the case (PeriLab dry run with dry_run=True); returns the job id and records it in .run.json."""
        raise NotImplementedError

    def state(self, case):
        """(status, progress 0..1 or None, detail or None); updates .run.json."""
        raise NotImplementedError

    def pull(self, case, patterns, exodus=False):
        """Copy matching result files into <case>/results/; returns the file names."""
        raise NotImplementedError

    def log(self, case):
        """Text of the PeriLab log (or the run log if there is none)."""
        raise NotImplementedError

    def capacity(self, active_ranks=()):
        """(free jobs, free ranks) given the ranks of this backend's active cases; None = unlimited/unknown."""
        limit = self.cfg.get("max_parallel")
        return (None if limit is None else max(0, limit - len(active_ranks))), None

    def version(self):
        """PeriLab commit on the backend, if it can tell."""
        return None

    # --- helpers -----------------------------------------------------------------------------------------------
    def job_params(self, case):
        """ranks/threads/time_limit: backend defaults < project [studies.<study>] < .run.json "job".
        Without an explicit study/case time limit, a stored estimate sets it (estimate x time_factor)."""
        from ..estimate import time_limit

        case = Path(case)
        state = _case.read_state(case)
        override = {**self.project.get("studies", {}).get(case.parent.name, {}), **state.get("job", {})}
        p = {"ranks": self.cfg.get("ranks", 1), "threads": self.cfg.get("threads", 1),
             "time_limit": self.cfg.get("time_limit"), **override}
        # planned_s comes from estimate() (run by submit), which ignores dry runs of decks that slow down
        est = state.get("estimate", {})
        runtime = None
        if est.get("backend") == self.name and est.get("planned_s"):
            runtime = est["planned_s"] * est.get("planned_ranks", p["ranks"]) / p["ranks"]
        if "time_limit" not in override and runtime:
            p["time_limit"] = time_limit(runtime, self.cfg.get("time_factor", 2.0), self.cfg.get("time_limit"))
        return p

    def deck(self, case):
        with open(Path(case) / _case.DECK) as f:
            return yaml.safe_load(f)

    def record_submit(self, case, job_id, status="queued", **extra):
        now = time.time()
        _case.update_state(case, backend=self.name, job_id=str(job_id), status=status, submitted=now,
                           started=now if status == "running" else None, finished=None, runtime=None, error=None,
                           inputs=[f.name for f in _case.upload_files(case)],
                           provenance={"deck_hash": deck_hash(case), "backend": self.name}, **extra)

    def record_status(self, case, status, started=None, finished=None, error=None):
        s = _case.read_state(case)
        s["status"] = status
        s["started"] = started or s.get("started") or (time.time() if status == "running" else None)
        if status not in ACTIVE:
            s["finished"] = finished or s.get("finished") or time.time()
            # never started (cancelled in the queue): no runtime
            s["runtime"] = round(s["finished"] - s["started"], 1) if s["started"] else None
            s["error"] = error
        _case.write_state(case, s)
        return s

    def select(self, case, names, patterns, exodus=False):
        """Result files to fetch: basename matches a pattern (Exodus only with exodus=True), not an input file."""
        inputs = set(_case.read_state(case).get("inputs") or [f.name for f in _case.upload_files(case)])
        pats = [*patterns, *(EXODUS if exodus else ())]
        return [n for n in names
                if (b := n.rsplit("/", 1)[-1]) not in inputs and any(fnmatch(b, p) for p in pats)]
