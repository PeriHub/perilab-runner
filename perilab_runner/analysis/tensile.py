"""Tensile analysis of force-displacement data from node-set compute classes (feature 10)."""

import numpy as np

from .. import case as _case
from .results import find_csv, read_csv


def running_median(x, n=5):
    """Centred running median over `n` points, truncated at the ends."""
    h = n // 2
    return np.array([np.median(x[max(0, i - h):i + h + 1]) for i in range(len(x))])


def moving_mean(u, F, width):
    """Mean of F over |u_j - u_i| <= width/2 (e.g. one wave transit period in displacement)."""
    order = np.argsort(u, kind="stable")
    us, Fs = u[order], F[order]
    lo = np.searchsorted(us, us - width / 2, "left")
    hi = np.searchsorted(us, us + width / 2, "right")
    c = np.concatenate([[0.0], np.cumsum(Fs)])
    out = np.empty_like(F)
    out[order] = (c[hi] - c[lo]) / (hi - lo)
    return out


def tensile(u, F, fit=None, window=None, median=5, spike_factor=2.0, osc_threshold=0.1, zero_tol=1e-9,
            curve=False):
    """Evaluate a tensile curve.

    - start of loading: last point with zero displacement;
    - break: first point where the force drops to zero after having been non-zero;
    - spikes: the first point in the second half before the break that is negative or more than `spike_factor`
      times the median of the 5 previous points cuts the curve there (non-physical spikes before the break);
    - running median over `median` points, moving mean over `window` in displacement (if given);
    - stiffness: linear fit of the raw force over the displacement window `fit` (default 10-40 % of the
      displacement at the median peak); oscillation = rms(raw - fit) / mean(fit) in that window.
    """
    u, F = np.asarray(u, float), np.asarray(F, float)
    zero = np.flatnonzero(u == 0)
    i0 = int(zero[-1]) if len(zero) else 0
    u, F = u[i0:], F[i0:]
    nz = np.abs(F) > zero_tol * (np.max(np.abs(F)) or 1.0)
    drops = np.flatnonzero(~nz[1:] & np.maximum.accumulate(nz)[:-1]) + 1
    broke = bool(len(drops))
    i_br = int(drops[0]) if broke else len(F)
    u_end = u[min(i_br, len(u) - 1)]
    i_sp = next((i for i in range(5, i_br) if u[i] > 0.5 * u_end
                 and (F[i] < 0 or F[i] > spike_factor * np.median(F[i - 5:i]))), i_br)
    u, Fr = u[:i_sp], F[:i_sp]
    Fm = running_median(Fr, median)
    Fs = moving_mean(u, Fr, window) if window else Fm
    i_pk = int(np.argmax(Fm))
    a, b = fit or (0.1 * u[i_pk], 0.4 * u[i_pk])
    m = (u >= a) & (u <= b)
    out = {"u_start_index": i0, "broke": broke, "u_break": float(u_end), "points_cut": int(i_br - i_sp),
           "F_max_raw": float(Fr.max()), "F_max_median": float(Fm[i_pk]), "F_max_smooth": float(Fs.max()),
           "u_at_F_max": float(u[i_pk]), "fit_window": [float(a), float(b)], "k": None, "oscillation": None,
           "warnings": []}
    if m.sum() >= 3:
        k, c = np.polyfit(u[m], Fr[m], 1)
        line = k * u[m] + c
        out["k"] = float(k)
        out["oscillation"] = float(np.sqrt(np.mean((Fr[m] - line) ** 2)) / np.mean(np.abs(line)))
        if out["oscillation"] > osc_threshold:
            out["warnings"].append(f"oscillation {out['oscillation']:.0%} > {osc_threshold:.0%}: "
                                   "loading probably too fast for quasi-static")
    else:
        out["warnings"].append(f"fewer than 3 points in the fit window {a:.4g}..{b:.4g}: no stiffness")
    if not broke:
        out["warnings"].append("no break: force never dropped to zero")
    if curve:
        out["curve"] = {"u": u.tolist(), "F": Fr.tolist(), "F_median": Fm.tolist(), "F_smooth": Fs.tolist()}
    return out


def analyze_case(case, force, disp, csv=None, name="tensile", **opts):
    """tensile() on the columns `force`/`disp` of the case's results CSV; stored as analysis.<name>."""
    data = read_csv(find_csv(case, (force, disp), csv))
    out = tensile(data[disp], data[force], **opts)
    s = _case.read_state(case)
    _case.update_state(case, analysis={**s.get("analysis", {}), name: {k: v for k, v in out.items() if k != "curve"}})
    return out
