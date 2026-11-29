"""Failure diagnosis: relevant log lines plus hints for known patterns (diagnosis.toml), empty/NaN CSV checks."""

import re
from functools import cache
from pathlib import Path

from .config import tomllib
from .provenance import summary

ERROR = re.compile(r"\[error\]|\berror\b|exception|\bfatal\b|signal \(\d+\)", re.I)
WARN = re.compile(r"\[warn\]|\bwarning\b", re.I)
WIDTH = 200


@cache
def patterns():
    with open(Path(__file__).with_name("diagnosis.toml"), "rb") as f:
        return [(p["name"], re.compile(p["regex"], re.I | re.M), p["hint"]) for p in tomllib.load(f)["pattern"]]


def check_csv(paths):
    """First problem in the CSV outputs: no data rows, or NaN/Inf (with column and time). None if fine."""
    for p in map(Path, paths):
        rows = p.read_text(errors="replace").splitlines()
        if len(rows) < 2:
            return f"{p.name}: no data rows"
        header = rows[0].split(",")
        for row in rows[1:]:
            for col, val in zip(header, row.split(","), strict=False):
                if val.strip().lstrip("+-").lower() in ("nan", "inf"):
                    return f"{p.name}: {val.strip()} in column {col} at {header[0]}={row.split(',')[0]}"
    return None


def diagnose(log, csv_files=(), n_errors=5, n_warnings=3, n_tail=8):
    lines = [ln.strip()[:WIDTH] for ln in log.splitlines() if ln.strip() and "[Summary]" not in ln]
    csv = check_csv(csv_files)
    text = log + "\n" + (csv or "")
    first = summary(log).get("error")  # PeriLab's own pick of the first error line
    relevant = [ln for ln in lines if ERROR.search(ln) or any(rx.search(ln) for _, rx, _ in patterns())]
    # dedupe: logs may be concatenated, and [Summary] repeats the first error with ' instead of "
    errors, seen = [], set()
    for ln in ([first[:WIDTH]] if first else []) + relevant:
        key = ln.removeprefix("[Error] ").replace('"', "'")[:150]
        if key not in seen:
            seen.add(key)
            errors.append(ln)
    return {
        "errors": errors[:n_errors],
        "warnings": [ln for ln in lines if WARN.search(ln) and not ERROR.search(ln)][:n_warnings],
        "tail": lines[-n_tail:],
        "hints": [f"{name}: {hint}" for name, rx, hint in patterns() if rx.search(text)],
        "csv": csv,
    }
