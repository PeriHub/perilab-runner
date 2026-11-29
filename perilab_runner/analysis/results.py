"""Readers for PeriLab results: CSV (compute-class outputs) and Exodus (netCDF4)."""

import csv
from pathlib import Path

import numpy as np

from ..backends.base import EXODUS, RESULTS


def read_csv(path):
    """{column: float array}; empty cells become NaN."""
    with open(path, newline="") as f:
        rows = list(csv.reader(f))
    header, data = rows[0], [r for r in rows[1:] if r and not r[0].startswith("#")]
    out = {}
    for j, name in enumerate(header):
        out[name.strip()] = np.array([float(r[j]) if j < len(r) and r[j].strip() else np.nan for r in data])
    return out


def find_csv(case, columns=(), name=None):
    """The results CSV of a case that has all `columns` (or the one called `name`)."""
    files = sorted((Path(case) / RESULTS).glob(name or "*.csv"))
    for f in files:
        with open(f) as fh:
            header = [h.strip() for h in fh.readline().split(",")]
        if all(c in header for c in columns):
            return f
    raise FileNotFoundError(f"{case}: no results CSV with columns {', '.join(columns) or '(any)'}")


def find_exodus(case, name=None):
    files = sorted(p for pat in ([name] if name else EXODUS) for p in (Path(case) / RESULTS).glob(pat))
    if not files:
        raise FileNotFoundError(f"{case}: no Exodus file in results/ (pull with --exodus)")
    return files[0]


class Exodus:
    """Minimal Exodus II reader: times, coordinates, nodal variables, node sets (0-based node indices)."""

    def __init__(self, path):
        import netCDF4

        self._nc = netCDF4
        self.ds = netCDF4.Dataset(path)
        self.ds.set_auto_mask(False)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.ds.close()

    def _names(self, var):
        if var not in self.ds.variables:
            return []
        return [str(s).strip() for s in self._nc.chartostring(self.ds[var][:])]

    @property
    def times(self):
        return np.asarray(self.ds["time_whole"][:])

    def coords(self):
        """(n_nodes, dim) array."""
        v = self.ds.variables
        if "coordx" in v:
            return np.column_stack([v[c][:] for c in ("coordx", "coordy", "coordz") if c in v])
        return np.asarray(v["coord"][:]).T

    @property
    def nodal_names(self):
        return self._names("name_nod_var")

    def field(self, name, step=-1):
        """Nodal variable at a time step index (negative counts from the end)."""
        names = self.nodal_names
        if name not in names:
            raise KeyError(f"no nodal variable {name!r} (available: {', '.join(names)})")
        i = names.index(name)
        if f"vals_nod_var{i + 1}" in self.ds.variables:
            return np.asarray(self.ds[f"vals_nod_var{i + 1}"][step])
        return np.asarray(self.ds["vals_nod_var"][step, i])

    def node_sets(self):
        names = self._names("ns_names")
        return {n or f"node_set_{i + 1}": np.asarray(self.ds[f"node_ns{i + 1}"][:]) - 1 for i, n in enumerate(names)}
