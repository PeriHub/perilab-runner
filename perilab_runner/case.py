"""Cases (folders with model.yaml) and their run state in .run.json.

.run.json keys (all optional): backend, job_id, status, submitted, started, finished, provenance (dict),
params (parameter diff to the base deck), invalid ({"reason", "before"}).
"""

import json
import os
from pathlib import Path

DECK = "model.yaml"
RUN_FILE = ".run.json"
PENDING = "PENDING"


def is_case(path):
    return (Path(path) / DECK).is_file()


def pending(case):
    """Reason from the PENDING file, or None if the case can run."""
    p = Path(case) / PENDING
    return (p.read_text().strip() or "pending") if p.is_file() else None


def discover(paths, include_pending=False):
    """Case folders below the given cases/studies, sorted. Does not descend into cases or results*/hidden dirs."""
    found = []
    for a in paths:
        a = Path(a)
        if a.name == DECK:
            a = a.parent
        if not a.is_dir():
            raise FileNotFoundError(f"no such case or study: {a}")
        for root, dirs, _ in os.walk(a):
            if is_case(root):
                found.append(Path(root).resolve())
                dirs.clear()
            else:
                dirs[:] = sorted(d for d in dirs if not d.startswith((".", "results")))
    found = sorted(set(found))
    return found if include_pending else [c for c in found if pending(c) is None]


def upload_files(case):
    """Files to send with the case: the deck first, then every other top-level file except hidden files,
    PENDING and logs."""
    # ponytail: top-level files only; walk subfolders when a deck references files in them
    case = Path(case)
    extra = sorted(p for p in case.iterdir() if p.is_file() and p.name != DECK and p.name != PENDING
                   and not p.name.startswith(".") and p.suffix != ".log")
    return [case / DECK, *extra]


def read_state(case):
    p = Path(case) / RUN_FILE
    return json.loads(p.read_text()) if p.is_file() else {}


def write_state(case, state):
    """Atomic write (tmp file + rename), so an interrupted run never leaves a broken .run.json."""
    p = Path(case) / RUN_FILE
    tmp = p.with_name(RUN_FILE + ".tmp")
    tmp.write_text(json.dumps(state, indent=1, sort_keys=True) + "\n")
    os.replace(tmp, p)


def update_state(case, **changes):
    state = read_state(case)
    state.update(changes)
    write_state(case, state)
    return state
