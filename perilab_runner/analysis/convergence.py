"""Convergence of a quantity over a resolution series (mesh spacing or dt): observed order, extrapolation."""

import math

from .compare import value


def observed_order(h, q):
    """Order p from the three finest levels (h descending = coarse to fine), Richardson extrapolation and
    warnings. Uses the fixed-point iteration for non-constant refinement ratios (Celik et al. 2008)."""
    levels = sorted(zip(h, q, strict=True), key=lambda x: -x[0])
    out = {"levels": [{"h": hh, "q": qq, "diff": None if i == 0 else qq - levels[i - 1][1]}
                      for i, (hh, qq) in enumerate(levels)],
           "order": None, "extrapolated": None, "warnings": []}
    if len(levels) < 3:
        out["warnings"].append("need at least 3 levels for an observed order")
        return out
    diffs = [lv["diff"] for lv in out["levels"][1:]]
    if any(d1 * d2 < 0 for d1, d2 in zip(diffs, diffs[1:], strict=False)):
        out["warnings"].append("oscillating: differences change sign, not converging monotonically")
    (h1, q1), (h2, q2), (h3, q3) = levels[-3:]  # coarse, medium, fine
    e21, e32 = q2 - q1, q3 - q2
    if e32 == 0:
        out["extrapolated"] = q3
        return out
    if e21 == 0 or abs(e32) >= abs(e21):
        out["warnings"].append("not converging: the difference does not shrink with refinement")
        return out
    r21, r32 = h1 / h2, h2 / h3
    s = math.copysign(1.0, e21 / e32)
    p = math.log(abs(e21 / e32)) / math.log(r32)
    for _ in range(100):
        qp = math.log((r32 ** p - s) / (r21 ** p - s)) if r21 != r32 else 0.0
        p_new = abs(math.log(abs(e21 / e32)) + qp) / math.log(r32)
        if abs(p_new - p) < 1e-10:
            break
        p = p_new
    out["order"] = p
    out["extrapolated"] = q3 + e32 / (r32 ** p - 1)
    if p < 0.5:
        out["warnings"].append(f"observed order {p:.2f} is very low: not in the asymptotic range")
    return out


def analyze(cases, h, quantity):
    """observed_order over cases; `h` and `quantity` are value specs (see compare.value)."""
    hs = [float(value(c, h)) for c in cases]
    qs = [float(value(c, quantity)) for c in cases]
    out = observed_order(hs, qs)
    names = {(hh, qq): c for hh, qq, c in zip(hs, qs, cases, strict=True)}
    for lv in out["levels"]:
        lv["case"] = f"{names[lv['h'], lv['q']].parent.name}/{names[lv['h'], lv['q']].name}"
    return out
