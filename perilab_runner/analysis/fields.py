"""Field statistics over node groups (coordinate box or node set) and binning along an axis."""

import numpy as np

from .. import case as _case
from .results import Exodus, find_exodus

AXES = {"x": 0, "y": 1, "z": 2}


def select(coords, box=None, nodes=None):
    """Boolean mask: inside `box` ([xmin, xmax, ymin, ymax, zmin, zmax], None = open) and in `nodes`."""
    m = np.ones(len(coords), bool)
    for d, (lo, hi) in enumerate(zip((box or [])[::2], (box or [])[1::2], strict=True)):
        if lo is not None:
            m &= coords[:, d] >= lo
        if hi is not None:
            m &= coords[:, d] <= hi
    if nodes is not None:
        inset = np.zeros(len(coords), bool)
        inset[nodes] = True
        m &= inset
    return m


def stats(values, mask=None):
    v = values if mask is None else values[mask]
    finite = v[np.isfinite(v)]
    if not len(finite):
        return {"n": int(len(v)), "nonfinite": int(len(v))}
    return {"n": int(len(v)), "mean": float(finite.mean()), "min": float(finite.min()), "max": float(finite.max()),
            "std": float(finite.std()), "nonfinite": int(len(v) - len(finite))}


def bins(coord, values, n=10, mask=None):
    """Means of `values` in `n` equal bins of `coord` (e.g. means over height)."""
    if mask is not None:
        coord, values = coord[mask], values[mask]
    edges = np.linspace(coord.min(), coord.max(), n + 1)
    idx = np.clip(np.searchsorted(edges, coord, side="right") - 1, 0, n - 1)
    return [{"lo": float(edges[i]), "hi": float(edges[i + 1]), "n": int((idx == i).sum()),
             "mean": float(values[idx == i].mean()) if (idx == i).any() else None} for i in range(n)]


def analyze_case(case, var, step=-1, box=None, node_set=None, axis=None, nbins=10, exodus=None, name=None):
    """Statistics of nodal variable `var` at `step` over a box/node set; optional binning along `axis`."""
    with Exodus(find_exodus(case, exodus)) as ex:
        coords = ex.coords()
        nodes = None
        if node_set:
            sets = ex.node_sets()
            if node_set not in sets:
                raise KeyError(f"no node set {node_set!r} (available: {', '.join(sets)})")
            nodes = sets[node_set]
        values = ex.field(var, step)
        m = select(coords, box, nodes)
        out = {"var": var, "step": step, "time": float(ex.times[step]), **stats(values, m)}
        if axis:
            out["bins"] = bins(coords[:, AXES[axis]], values, nbins, m)
    s = _case.read_state(case)
    _case.update_state(case, analysis={**s.get("analysis", {}), name or f"field_{var}": out})
    return out
