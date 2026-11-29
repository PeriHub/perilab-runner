"""Provenance: PeriLab [Summary] block / header from logs, deck hash, commit ordering for invalidate."""

import hashlib
import re
import shlex
import subprocess

from . import case as _case

SUMMARY = re.compile(r"^\W*\[Summary\]\s*(.*)$", re.M)
HEADER_COMMIT = re.compile(r"^\W*(?:\[\w+\]\s*)?commit:\s*([0-9a-f]{7,40}(?:-dirty)?)", re.I | re.M)
VERSION = re.compile(r"PeriLab version:\s*(\S+)")
ESTIMATE = {"runtime_s": re.compile(r"Estimated runtime:\s*([-+.\deE]+)"),
            "filesize_b": re.compile(r"Estimated filesize:\s*([-+.\deE]+)")}


def summary(text):
    """key=value pairs of the [Summary] lines at the end of a PeriLab log (values may be "quoted")."""
    out = {}
    for line in SUMMARY.findall(text):
        try:
            tokens = shlex.split(line)
        except ValueError:  # unbalanced quotes in an error message
            tokens = line.split()
        out.update(t.split("=", 1) for t in tokens if "=" in t)
    return out


def from_log(text):
    """{"commit", "version", "summary"}: commit from [Summary], else from a "Commit:" header line."""
    s = summary(text)
    commit = s.get("commit") or (m.group(1) if (m := HEADER_COMMIT.search(text)) else None)
    version = m.group(1) if (m := VERSION.search(text)) else None
    return {"commit": commit, "version": version, "summary": s}


def estimate(text):
    """Dry-run estimate from the log: {"runtime_s", "filesize_b"} (missing values left out)."""
    return {k: float(m.group(1)) for k, rx in ESTIMATE.items() if (m := rx.search(text))}


def deck_hash(case):
    """Hash over the deck and every upload file (names and contents)."""
    h = hashlib.sha256()
    for f in _case.upload_files(case):
        h.update(f.name.encode() + b"\0" + f.read_bytes() + b"\0")
    return h.hexdigest()[:16]


def is_older(repo, commit, before):
    """True if `commit` is a strict ancestor of `before` in the PeriLab git repository `repo`."""
    commit = commit.removesuffix("-dirty")
    if commit.startswith(before) or before.startswith(commit):
        return False
    r = subprocess.run(["git", "-C", str(repo), "merge-base", "--is-ancestor", commit, before],
                       capture_output=True, text=True)
    if r.returncode in (0, 1):
        return r.returncode == 0
    raise RuntimeError(f"git: cannot compare {commit} and {before} in {repo}: {r.stderr.strip()}")
