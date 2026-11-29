"""Verification suite: small generated cases with analytic references (SPEC §7).

Each test writes one case (mesh, node sets, deck) and has an evaluation returning the measured value; the
references are the analytic solutions. Known upstream bugs are expected failures (xfail), so a fix shows up as
an unexpected pass (XPASS).
"""

import math
import tempfile
from pathlib import Path

from . import case as _case
from . import deck as _deck

E, NU, RHO = 3800.0, 0.33, 1240e-12  # MPa, -, t/mm^3
K_TH, CP = 0.25, 1800.0e6  # N/(s K), mm^2/(s^2 K)
ALPHA = K_TH / (RHO * CP)  # mm^2/s
T0, TB = 653.15, 298.15  # initial and bottom temperature, K
ISSUE = "https://github.com/PeriHub/PeriLab.jl/issues/<number>"  # placeholder until the issues are filed
CORR = "Correspondence Elastic"
ISO_E, ANISO_E = (20.0, 4.0, 2.0, 0.5, 0.5, 0.5), (20.0, 4.0, 2.0, 1.0, 0.5, 0.25)
# 1-D conduction needs a wide box: lateral surfaces lower alpha_eff (2.4 mm wide: 0.70 instead of 0.77)
ISO_T, ANISO_T = (10.0, 3.6, 2.0, 0.2, 0.2, 0.2), (10.0, 3.6, 2.0, 0.5, 0.45, 0.2)

# name: (kind, grid (L, W, H, dx, dy, dz), horizon, Horizon Mesh Scaling (Y, Z) or None, model/variant,
#        tolerance, xfail reason). Values from PeriLab 3.0.0 runs are noted per test.
TESTS = {
    # 1.002 (PD Solid Elastic gives 1.16 on this thin bar)
    "elastic_box_iso": ("elastic", ISO_E, 1.5, None, CORR, 0.05, None),
    # 1.002
    "elastic_box_scaled": ("elastic", ISO_E, 1.5, (2.0, 2.0), CORR, 0.15, None),
    "elastic_box_aniso_scaled": ("elastic", ANISO_E, 3.0, (2.0, 4.0), CORR, 0.15,
                                 f"NaN force densities at step 1 with an anisotropic grid and scaling ({ISSUE})"),
    "thermal_slab_iso": ("thermal", ISO_T, 0.6, None, "bond", 0.10,
                         f"bond-based Thermal Flow gives alpha_eff/alpha 0.77 on an isotropic grid ({ISSUE})"),
    # PeriLab rejects this combination (0.035 before 657749380), see REJECT
    "thermal_slab_scaled_bond": ("thermal", ANISO_T, 1.5, (round(0.5 / 0.45, 4), 2.5), "bond", 0.10, None),
    # 1.070 (0.85 before 657749380)
    "thermal_slab_scaled_corr": ("thermal", ANISO_T, 1.5, (round(0.5 / 0.45, 4), 2.5), "corr", 0.10, None),
}
# tests that pass when PeriLab refuses the deck with this message (accepting it would give wrong results)
REJECT = {"thermal_slab_scaled_bond": "does not support an anisotropic Horizon Mesh Scaling"}


def center(x, d):
    """Node centre (grid (i + 0.5) d) nearest to x, so probes never sit between two nodes."""
    return (math.floor(x / d) + 0.5) * d


def box_mesh(L, W, H, dx, dy, dz):
    """Text File mesh of a box with node-centred points; returns (text, coords) with 1-based global ids."""
    nx, ny, nz = round(L / dx), round(W / dy), round(H / dz)
    coords = [((i + 0.5) * dx, (j + 0.5) * dy, (k + 0.5) * dz)
              for i in range(nx) for j in range(ny) for k in range(nz)]
    vol = dx * dy * dz
    text = "header: x y z block_id volume\n" + "".join(f"{x:.4f} {y:.4f} {z:.4f} 1 {vol:.6e}\n"
                                                       for x, y, z in coords)
    return text, coords


def node_set(ids):
    return "header: global_id\n" + "".join(f"{i}\n" for i in ids)


def _disc(sets, scaling):
    d = {"Type": "Text File", "Input Mesh File": "box.txt", "Node Sets": sets}
    if scaling:
        d["Horizon Mesh Scaling Y"], d["Horizon Mesh Scaling Z"] = scaling
    return d


def elastic_case(grid, horizon, scaling, model):
    """Uniaxial bar: left clamp fixed, right clamp pulled to 0.1 % strain; probes U1/U2 away from the clamps."""
    L, W, H, dx, dy, dz = grid
    mesh, coords = box_mesh(*grid)
    clamp = 1.5
    left = [i + 1 for i, c in enumerate(coords) if c[0] < clamp]
    right = [i + 1 for i, c in enumerate(coords) if c[0] > L - clamp]
    x1, x2, y, z = center(0.375 * L, dx), center(0.625 * L, dx), center(W / 2, dy), center(H / 2, dz)
    t_end = 0.002

    def probe(x):
        return {"Compute Class": "Nearest_Point_Data", "X": x, "Y": y, "Z": z, "Variable": "Displacements"}

    deck = {"PeriLab": {
        "Discretization": _disc({"Node Set Left": "ns_left.txt", "Node Set Right": "ns_right.txt"}, scaling),
        "Models": {"Material Models": {"Mat": {"Material Model": model, "Symmetry": "isotropic",
                                               "Young's Modulus": E, "Poisson's Ratio": NU,
                                               "Zero Energy Control": "Global"}}},
        "Blocks": {"Part": {"Block ID": 1, "Material Model": "Mat", "Horizon": horizon, "Density": RHO}},
        "Boundary Conditions": {
            "Left_Fix": {"Variable": "Displacements", "Node Set": "Node Set Left", "Coordinate": "x", "Value": 0.0,
                         "Type": "Dirichlet"},
            "Right_Pull": {"Variable": "Displacements", "Node Set": "Node Set Right", "Coordinate": "x",
                           "Value": f"{0.001 * L / t_end} * t", "Type": "Dirichlet"}},
        "Solver": {"Material Models": True, "Initial Time": 0.0, "Final Time": t_end,
                   "Verlet": {"Safety Factor": 0.9, "Numerical Damping": 5.0e-5}},
        "Compute Class Parameters": {
            "Force_Right": {"Node Set": "Node Set Right", "Calculation Type": "Sum", "Compute Class": "Node_Set_Data",
                            "Variable": "Forces"},
            "U1": probe(x1), "U2": probe(x2)},
        "Outputs": {"csv": {"Output Filename": "box", "Output File Type": "CSV", "Number of Output Steps": 100,
                            "Output Variables": {"Force_Right": True, "U1": True, "U2": True}}},
    }}
    files = {"box.txt": mesh, "ns_left.txt": node_set(left), "ns_right.txt": node_set(right)}
    return deck, files, {"area": W * H, "x1": x1, "x2": x2}


def thermal_case(grid, horizon, scaling, variant):
    """1-D conduction in z: box at T0, bottom node layer held at TB, insulated elsewhere, no heat transfer."""
    L, W, H, dx, dy, dz = grid
    mesh, coords = box_mesh(*grid)
    bottom = [i + 1 for i, c in enumerate(coords) if c[2] < dz]
    zs = [center(z, dz) for z in (0.15 * H, 0.35 * H, 0.55 * H, 0.75 * H, H - dz / 2)]
    x, y = center(L / 2, dx), center(W / 2, dy)
    cc = {f"T{i}": {"Compute Class": "Nearest_Point_Data", "X": x, "Y": y, "Z": z, "Variable": "Temperature"}
          for i, z in enumerate(zs)}
    corr = variant == "corr"
    thermal = {"Thermal Model": "Thermal Flow", "Thermal Conductivity": K_TH,
               **({"Type": "Correspondence", "Zero Energy Control": "Global"} if corr else {"Type": "Bond based"})}
    models = {"Material Models": {"Mat": {"Material Model": "PD Solid Elastic", "Symmetry": "isotropic",
                                          "Young's Modulus": E, "Poisson's Ratio": NU,
                                          "Zero Energy Control": "Global"}},
              "Thermal Models": {"Thermal": thermal}}
    if corr:
        models["Pre Calculation Global"] = {"Shape Tensor": True, "Deformation Gradient": False,
                                            "Bond Associated Deformation Gradient": False,
                                            "Deformed Bond Geometry": False}
    t_end = 20.0  # H^2 / alpha = 36 s; fixed dt 0.002 << dz^2 / (6 alpha) = 0.06 s
    deck = {"PeriLab": {
        "Discretization": _disc({"Node Set Bottom": "ns_bottom.txt", "Node Set All": "ns_all.txt"}, scaling),
        "Models": models,
        "Blocks": {"Part": {"Block ID": 1, "Material Model": "Mat", "Thermal Model": "Thermal", "Horizon": horizon,
                            "Density": RHO, "Specific Heat Capacity": CP}},
        "Boundary Conditions": {
            "T_initial": {"Variable": "Temperature", "Node Set": "Node Set All", "Value": T0, "Type": "Initial"},
            "T_bottom": {"Variable": "Temperature", "Node Set": "Node Set Bottom", "Value": TB, "Type": "Dirichlet"}},
        "Solver": {"Material Models": False, "Thermal Models": True, "Initial Time": 0.0, "Final Time": t_end,
                   "Verlet": {"Safety Factor": 1.0, "Fixed dt": 0.002}},
        "Compute Class Parameters": cc,
        "Outputs": {"csv": {"Output Filename": "slab", "Output File Type": "CSV", "Number of Output Steps": 200,
                            "Output Variables": {c: True for c in cc}}},
    }}
    files = {"box.txt": mesh, "ns_bottom.txt": node_set(bottom), "ns_all.txt": node_set(range(1, len(coords) + 1))}
    return deck, files, {"zs": zs, "z0": dz / 2, "L": H - dz / 2, "t_range": [1.0, t_end]}


def write(study, names=None):
    """Write the test cases into `study`; returns their paths. Submitted cases are kept (resumable)."""
    paths = []
    for name in names or TESTS:
        kind, grid, horizon, scaling, variant, *_ = TESTS[name]
        deck, files, meta = (elastic_case if kind == "elastic" else thermal_case)(grid, horizon, scaling, variant)
        # explicit short limit: a fresh backend has no earlier runs to estimate from, and the backend's long default
        # blocks the queue (e.g. before maintenance). Runs take 1-2 min, plus precompilation after a PeriLab update.
        c = _deck.write_case(study, name, deck, extra=files, job={"ranks": 1, "threads": 1, "time_limit": "00:15:00"})
        if not _case.read_state(c).get("job_id"):
            _case.update_state(c, verify={"test": name, **meta})
        paths.append(c)
    return paths


# --- references and evaluation (numpy) -----------------------------------------------------------------------------
def elastic_ratio(data, area, x1, x2):
    """E_eff / E from the last output row: stress over strain between the probes."""
    strain = (data["U2x"][-1] - data["U1x"][-1]) / (x2 - x1)
    return float(abs(data["Force_Rightx"][-1]) / area / strain / E) if strain else float("nan")


def slab(z, t, alpha, z0, L, terms=200):
    """Analytic slab: T(z0) = TB, insulated at z0 + L, initially T0 (z, t arrays of equal shape)."""
    import numpy as np

    n = np.arange(terms)[:, None]
    lam = (2 * n + 1) * np.pi / (2 * L)
    s = (4 / ((2 * n + 1) * np.pi) * np.sin(lam * (z - z0)) * np.exp(-lam ** 2 * alpha * t)).sum(axis=0)
    return TB + (T0 - TB) * s


def thermal_factor(data, zs, z0, L, t_range, points=30):
    """alpha_eff / alpha by grid search 0.005..2 over all probes, and the rms error in K."""
    import numpy as np

    t = data["Time"]
    rows = np.flatnonzero((t >= t_range[0]) & (t <= t_range[1]))
    rows = rows[:: max(1, len(rows) // points)]
    tt = np.repeat(t[rows], len(zs))
    zz = np.tile(zs, len(rows))
    obs = np.column_stack([data[f"T{i}"][rows] for i in range(len(zs))]).ravel()
    best = min(((f, float(np.mean((slab(zz, tt, ALPHA * f, z0, L) - obs) ** 2))) for f in np.arange(1, 401) / 200),
               key=lambda b: b[1])
    return float(best[0]), math.sqrt(best[1])


def evaluate(c):
    """(measured value, note) for a verification case with results. Raises ValueError for an empty or NaN CSV."""
    from .analysis.results import find_csv, read_csv
    from .diagnosis import check_csv

    meta = _case.read_state(c)["verify"]
    kind = TESTS[meta["test"]][0]
    f = find_csv(c)
    if problem := check_csv([f]):
        raise ValueError(problem)
    data = read_csv(f)
    if kind == "elastic":
        r = elastic_ratio(data, meta["area"], meta["x1"], meta["x2"])
        return r, f"E_eff/E = {r:.3f}"
    f, rms = thermal_factor(data, meta["zs"], meta["z0"], meta["L"], meta["t_range"])
    return f, f"alpha_eff/alpha = {f:.3f} (rms {rms:.1f} K)"


def verify(runner, backend=None, study=None, names=None, timeout=None):
    """Generate, submit, wait, evaluate. Rows with status pass / failed / xfail / XPASS (or the run status)."""
    study = Path(study or tempfile.mkdtemp(prefix="perilab-verify-")) / "verify"
    cases = write(study, names)
    runner.submit(cases, backend)
    runner.wait(cases, timeout)
    rows = []
    for c in cases:
        *_, tol, xfail = TESTS[c.name]
        known = f"; known: {xfail}" if xfail else ""
        s = _case.read_state(c)
        if s.get("status") not in ("completed", "failed"):  # still queued/running after the timeout
            rows.append(runner.row(c, note=f"not finished (cases in {study}; rerun with --dir to resume)"))
            continue
        if c.name in REJECT:
            ok = s["status"] == "failed" and REJECT[c.name] in (s.get("error") or "")
            note = "rejected as expected" if ok else f"expected rejection ({REJECT[c.name]}), got {s['status']}"
            rows.append(runner.row(c, "pass" if ok else "failed", note, error=not ok))
            continue
        try:
            if s["status"] == "failed":
                raise ValueError(f"run failed: {s.get('error') or 'see log'}")
            value, note = evaluate(c)
        except Exception as e:  # crash, empty CSV, NaN: a known bug may show up this way too
            d = (runner.report([c])[0].get("diagnosis") or {})
            parts = [str(e), *d.get("errors", [])[:1], *d.get("hints", [])[:1]]
            detail = "; ".join(p for i, p in enumerate(parts) if not any(p in q for q in parts[:i]))
            rows.append(runner.row(c, "xfail" if xfail else "failed", detail + known, error=not xfail))
            continue
        ok = abs(value - 1.0) <= tol
        status = ("XPASS" if ok else "xfail") if xfail else ("pass" if ok else "failed")
        rows.append(runner.row(c, status, f"{note}, tolerance {tol:.0%}{known}", value=value, tolerance=tol))
    return rows
