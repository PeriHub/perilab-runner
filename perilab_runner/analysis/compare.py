"""Comparison tables: parameters that differ between the decks plus metrics (feature 11). No numpy needed."""

import csv
import io
import json
from pathlib import Path

from .. import case as _case
from .. import deck as _deck
from ..backends.base import RESULTS


def value(case, spec):
    """Value of a case by spec:
    - "deck:<path>"                      value in model.yaml
    - "csv:<column>[@last|max|min|mean]" from the results CSV that has the column (default: last)
    - anything else                      dotted path into .run.json, e.g. "analysis.tensile.k", "runtime"
    Returns None if absent."""
    case = Path(case)
    if spec.startswith("deck:"):
        return _deck.get(_deck.load(case), spec[5:], None)
    if spec.startswith("csv:"):
        col, _, how = spec[4:].partition("@")
        for f in sorted((case / RESULTS).glob("*.csv")):
            with open(f, newline="") as fh:
                rows = list(csv.reader(fh))
            if rows and col in [h.strip() for h in rows[0]]:
                j = [h.strip() for h in rows[0]].index(col)
                vals = [float(r[j]) for r in rows[1:] if len(r) > j and r[j].strip() and not r[0].startswith("#")]
                if not vals:
                    return None
                return {"": vals[-1], "last": vals[-1], "max": max(vals), "min": min(vals),
                        "mean": sum(vals) / len(vals)}[how]
        return None
    return _deck.get(_case.read_state(case), spec, None)


def _leaves(node, prefix=()):
    for k, v in node.items():
        if isinstance(v, dict):
            yield from _leaves(v, (*prefix, k))
        else:
            yield _deck.join((*prefix, k)[1:] if prefix[:1] == ("PeriLab",) else (*prefix, k))


def varying(cases):
    """Deck paths whose values differ between the cases (column labels for a sweep), in deck order."""
    decks = [_deck.load(c) for c in cases]
    paths = {p for d in decks[1:] for p in _deck.diff(decks[0], d)}
    order = {p: i for i, p in enumerate(_leaves(decks[0]))}
    return sorted(paths, key=lambda p: (order.get(p, len(order)), p))


def table(cases, metrics=()):
    """(columns, rows): case, differing parameters, metrics, status note (invalid/failed)."""
    cases = [Path(c) for c in cases]
    params = varying(cases) if len(cases) > 1 else []
    columns = ["case", *(_deck.keys(p)[-1] for p in params), *metrics, "note"]
    rows = []
    for c in cases:
        s = _case.read_state(c)
        d = _deck.load(c)
        note = f"INVALID: {s['invalid']['reason']}" if s.get("invalid") else (
            "" if s.get("status") in (None, "completed") else s["status"])
        rows.append([f"{c.parent.name}/{c.name}", *(_deck.get(d, p, None) for p in params),
                     *(value(c, m) for m in metrics), note])
    return columns, rows


def _fmt(v):
    if isinstance(v, float):
        return f"{v:.6g}"
    return "" if v is None else str(v)


def render(columns, rows, fmt="md"):
    if fmt == "json":
        return json.dumps([dict(zip(columns, r, strict=True)) for r in rows], indent=1)
    if fmt == "csv":
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(columns)
        w.writerows([[_fmt(v) for v in r] for r in rows])
        return buf.getvalue().rstrip("\n")
    lines = ["| " + " | ".join(columns) + " |", "|" + "---|" * len(columns)]
    lines += ["| " + " | ".join(_fmt(v) for v in r) + " |" for r in rows]
    return "\n".join(lines)
