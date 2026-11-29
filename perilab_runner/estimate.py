"""Runtime estimates (feature 7): PeriLab dry run and earlier runs (runtime x ranks / (nodes x steps))."""

import re
import statistics
from pathlib import Path

from . import case as _case
from . import deck as _deck
from .provenance import summary

NODES = re.compile(r"Number of nodes\s*\.+\s*(\d+)")
STEPS = re.compile(r"Step:\s*\d+\s*/\s*(\d+)")
MIN_LIMIT = 600  # s


def run_size(case):
    """(nodes, steps) of a finished run from the [Summary] block or the log; None if unknown."""
    from .runner import local_log

    text = local_log(case)
    s = summary(text)
    nodes = s.get("nodes") or (m.group(1) if (m := NODES.search(text)) else None)
    steps = s.get("steps") or (m[-1] if (m := STEPS.findall(text)) else None)
    try:
        return int(nodes), int(steps)
    except (TypeError, ValueError):
        return None


def deck_size(case):
    """(nodes, steps) predicted from the deck: Text File mesh lines, (Final - Initial Time) / Fixed dt.
    Either may be None (other mesh types, adaptive dt)."""
    d = _deck.load(case)
    nodes = steps = None
    mesh = _deck.get(d, "Discretization.Input Mesh File", None)
    if _deck.get(d, "Discretization.Type", None) == "Text File" and mesh and (Path(case) / mesh).is_file():
        with open(Path(case) / mesh) as f:
            nodes = sum(1 for ln in f if ln.strip() and not ln.startswith("header"))
    dt = _deck.get(d, "Solver.Verlet.Fixed dt", None)
    t0, t1 = _deck.get(d, "Solver.Initial Time", 0.0), _deck.get(d, "Solver.Final Time", None)
    if dt and t1 is not None:
        steps = round((t1 - t0) / dt)
    return nodes, steps


def slows_down(deck):
    """AM (nodes activated over time) or multistep deck: the cost per step grows, so PeriLab's dry run, which
    times the first steps, underestimates it."""
    s = repr(deck)
    return s.count("'Final Time'") > 1 or "Additive" in s


def estimate(case, ranks, backend, history):
    """Estimate for `case` on `backend` with `ranks`. `history`: cases (e.g. the same study) whose completed runs
    on that backend give a rate in s * rank / (node * step); they include any slowdown. The dry run only counts
    for decks that do not slow down (else it is reported as a lower bound). Returns {"runtime_s", "sources"}."""
    sources = {}
    dry = _case.read_state(case).get("estimate", {})
    if dry.get("runtime_s") and dry.get("backend") == backend:
        key = "dry_run_lower_bound" if slows_down(_deck.load(case)) else "dry_run"
        sources[key] = dry["runtime_s"] / ranks  # ponytail: ideal parallel scaling of the 1-rank dry run
    rates, sizes = [], []
    for c in history:
        s = _case.read_state(c)
        if s.get("status") != "completed" or s.get("backend") != backend or not s.get("runtime"):
            continue
        if size := run_size(c):
            rates.append(s["runtime"] * (s.get("ranks") or 1) / (size[0] * size[1]))
            sizes.append(size)
    if rates:
        nodes, steps = deck_size(case)
        nodes = nodes or statistics.median(n for n, _ in sizes)
        steps = steps or statistics.median(st for _, st in sizes)
        sources["history"] = statistics.median(rates) * nodes * steps / ranks
        sources["history_runs"] = len(rates)
    times = [sources[k] for k in ("dry_run", "history") if k in sources]
    return {"runtime_s": max(times) if times else None, "ranks": ranks, "backend": backend, "sources": sources}


def parse_time(s):
    """Slurm time string ([D-]HH:MM:SS, MM:SS, MM, D-HH[:MM]) -> seconds."""
    days, _, rest = str(s).rpartition("-")
    parts = [int(p) for p in rest.split(":")]
    if days:
        h, m, sec = (parts + [0, 0])[:3]
    elif len(parts) == 3:
        h, m, sec = parts
    elif len(parts) == 2:
        h, m, sec = 0, *parts
    else:
        h, m, sec = 0, parts[0], 0
    return int(days or 0) * 86400 + h * 3600 + m * 60 + sec


def fmt_time(seconds):
    s = int(seconds)
    d, s = divmod(s, 86400)
    return (f"{d}-" if d else "") + f"{s // 3600:02d}:{s % 3600 // 60:02d}:{s % 60:02d}"


def time_limit(runtime_s, factor=2.0, cap=None):
    """Slurm time limit: estimate x factor, at least MIN_LIMIT, at most `cap` (Slurm time string)."""
    secs = max(MIN_LIMIT, runtime_s * factor)
    if cap:
        secs = min(secs, parse_time(cap))
    return fmt_time(secs)
