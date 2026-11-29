import json
import math

import pytest

np = pytest.importorskip("numpy")

from perilab_runner import case, deck  # noqa: E402
from perilab_runner.analysis import compare, convergence, fields, tensile  # noqa: E402
from perilab_runner.analysis.results import Exodus, read_csv  # noqa: E402
from perilab_runner.cli import main  # noqa: E402

K, A, PERIOD, U_BREAK = 1000.0, 30.0, 0.25, 3.0


def synthetic_curve():
    """Rest (u = 0), linear ramp k*u plus a wave-transit oscillation, a non-physical spike just before the
    break, then zero force. Reference values follow analytically (see test)."""
    u = np.concatenate([np.zeros(50), np.linspace(0, 4, 2001)])
    F = K * u + A * np.sin(2 * np.pi * u / PERIOD)
    i_br = int(np.searchsorted(u, U_BREAK, "right"))
    F[i_br:] = 0.0
    F[i_br - 1] *= 5  # spike
    return u, F


def test_tensile_reference_numbers():
    u, F = synthetic_curve()
    r = tensile.tensile(u, F, fit=(0.5, 2.0), window=PERIOD)
    assert r["broke"] and r["points_cut"] == 1 and r["u_start_index"] == 50
    assert abs(r["u_break"] - U_BREAK) < 0.003
    # fit over 6 full periods: slope bias -12 A cos(w u0) / (w L^2) = -0.64 %
    assert abs(r["k"] / K - 1) < 0.01
    # moving mean over one period at the last point (u = 2.996): linear part K (u - W/4), half-period sine
    # mean -2 A / (w W/2) = -19.1 N
    ref = K * (2.996 - PERIOD / 4) - 2 * A / (2 * np.pi / PERIOD * PERIOD / 2)
    assert abs(r["F_max_smooth"] / ref - 1) < 0.01
    # oscillation: rms of the sine A / sqrt(2) over the mean fit force K * 1.25 = 1.7 %
    assert abs(r["oscillation"] / (A / math.sqrt(2) / (K * 1.25)) - 1) < 0.05
    assert r["warnings"] == []
    assert "too fast" in tensile.tensile(u, F, fit=(0.5, 2.0), osc_threshold=0.01)["warnings"][0]
    assert r["F_max_raw"] < 1.1 * K * U_BREAK  # spike removed


def test_filters():
    x = np.array([0.0, 0, 10, 0, 0])
    assert tensile.running_median(x, 3).tolist() == [0, 0, 0, 0, 0]
    u = np.array([0.0, 1, 2, 3, 4])
    assert tensile.moving_mean(u, u, 2.0).tolist() == [0.5, 1, 2, 3, 3.5]
    assert tensile.moving_mean(u[::-1], u[::-1], 2.0).tolist() == [3.5, 3, 2, 1, 0.5]  # order independent


def test_convergence():
    h = [1.0, 0.5, 0.25, 0.125]
    q = [2.0 + 0.3 * hh ** 2 for hh in h]  # second order towards 2.0
    r = convergence.observed_order(h, q)
    assert abs(r["order"] - 2) < 1e-6 and abs(r["extrapolated"] - 2.0) < 1e-9 and r["warnings"] == []
    r = convergence.observed_order([1.0, 0.6, 0.25], [2.0 + 0.3 * hh for hh in (1.0, 0.6, 0.25)])  # ratio varies
    assert abs(r["order"] - 1) < 1e-6
    r = convergence.observed_order(h, [1.0, 1.5, 2.5, 4.5])  # growing differences
    assert r["order"] is None and "not converging" in r["warnings"][0]
    assert "oscillating" in convergence.observed_order(h, [1.0, 2.0, 1.5, 1.8])["warnings"][0]


def chars(name):
    """Exodus name row as single characters (netCDF4 1.7.4 on Python 3.10 fails on stringtochar arrays)."""
    return np.array([list(name.ljust(33))], "S1")


def write_exodus(path):
    netCDF4 = pytest.importorskip("netCDF4")
    with netCDF4.Dataset(path, "w") as ds:
        ds.createDimension("num_nodes", 4)
        ds.createDimension("time_step", None)
        ds.createDimension("num_nod_var", 1)
        ds.createDimension("len_name", 33)
        ds.createDimension("num_node_sets", 1)
        ds.createDimension("num_nod_ns1", 2)
        ds.createVariable("time_whole", "f8", ("time_step",))[:] = [0.0, 1.0]
        for c, v in zip("xyz", ([0, 1, 0, 1], [0, 0, 1, 1], [0, 0, 1, 2]), strict=True):
            ds.createVariable(f"coord{c}", "f8", ("num_nodes",))[:] = v
        names = ds.createVariable("name_nod_var", "S1", ("num_nod_var", "len_name"))
        names[:] = chars("Temperature")
        var = ds.createVariable("vals_nod_var1", "f8", ("time_step", "num_nodes"))
        var[0, :] = [300, 300, 300, 300]
        var[1, :] = [300, 310, 320, 330]
        nsn = ds.createVariable("ns_names", "S1", ("num_node_sets", "len_name"))
        nsn[:] = chars("Top")
        ds.createVariable("node_ns1", "i4", ("num_nod_ns1",))[:] = [3, 4]


def test_exodus_and_fields(tmp_path):
    c = tmp_path / "S" / "c"
    (c / "results").mkdir(parents=True)
    (c / "model.yaml").write_text("a: 1\n")
    write_exodus(c / "results" / "out.e")
    with Exodus(c / "results" / "out.e") as ex:
        assert ex.nodal_names == ["Temperature"] and ex.times.tolist() == [0, 1]
        assert ex.coords().shape == (4, 3)
        assert ex.node_sets()["Top"].tolist() == [2, 3]
        assert ex.field("Temperature", 0).tolist() == [300] * 4
    r = fields.analyze_case(c, "Temperature", node_set="Top")
    assert (r["mean"], r["n"], r["time"]) == (325.0, 2, 1.0)
    r = fields.analyze_case(c, "Temperature", box=[None, None, None, None, 0.5, None], axis="z", nbins=2)
    assert r["n"] == 2 and [b["mean"] for b in r["bins"]] == [320.0, 330.0]
    assert case.read_state(c)["analysis"]["field_Temperature"]["n"] == 2


def make_sweep(tmp_path):
    base = {"PeriLab": {"Blocks": {"Part": {"Horizon": 1.0, "Density": 1.0}}, "Solver": {"Final Time": 1.0}}}
    for name, d in deck.product(base, {"Blocks.Part.Horizon": [1.0, 2.0, 3.0], "Blocks.Part.Density": [1, 2, 3]}):
        c = deck.write_case(tmp_path / "S", name, d, base=base)
        (c / "results").mkdir()
        h, rho = deck.get(d, "Blocks.Part.Horizon"), deck.get(d, "Blocks.Part.Density")
        (c / "results" / "out.csv").write_text(f"Time,Q\n0.5,{h}\n1.0,{h * rho}\n")
        case.update_state(c, status="completed", runtime=10.0 * h)
    return tmp_path / "S"


def test_compare_sweep(tmp_path):
    study = make_sweep(tmp_path)
    columns, rows = compare.table(case.discover([study]), ["csv:Q", "csv:Q@max", "runtime"])
    assert columns == ["case", "Horizon", "Density", "csv:Q", "csv:Q@max", "runtime", "note"]
    assert len(rows) == 9
    row = next(r for r in rows if r[0] == "S/Horizon=2.0-Density=3")
    assert row[1:6] == [2.0, 3, 6.0, 6.0, 20.0]
    case.update_state(study / "Horizon=1.0-Density=1", invalid={"reason": "bug"})
    md = compare.render(*compare.table(case.discover([study]), ["runtime"]))
    assert md.splitlines()[0] == "| case | Horizon | Density | runtime | note |"
    assert "INVALID: bug" in md


def test_cli_analyze_and_compare(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    c = tmp_path / "S" / "c1"
    (c / "results").mkdir(parents=True)
    (c / "model.yaml").write_text("PeriLab:\n  Blocks: {Part: {Horizon: 1.0}}\n")
    u, F = synthetic_curve()
    (c / "results" / "box.csv").write_text("Time,U,F\n" + "".join(f"{i},{a},{b}\n" for i, (a, b) in
                                                                   enumerate(zip(u, F, strict=True))))
    assert read_csv(c / "results" / "box.csv")["F"][0] == 0.0
    assert main(["analyze", "tensile", "S", "--force", "F", "--disp", "U", "--window", "0.25",
                 "--fit", "0.5", "2.0"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("S/c1") and " ok " in out and "k=99" in out
    assert main(["analyze", "tensile", "S", "--force", "nope", "--disp", "U"]) == 1
    assert "no results CSV with columns nope" in capsys.readouterr().out
    assert main(["compare", "S", "--metric", "analysis.tensile.k", "--format", "json"]) == 0
    assert abs(json.loads(capsys.readouterr().out)[0]["analysis.tensile.k"] / K - 1) < 0.01

    # convergence over three resolutions
    for i, h in enumerate([1.0, 0.5, 0.25]):
        d = tmp_path / "R" / f"h{i}"
        (d / "results").mkdir(parents=True)
        (d / "model.yaml").write_text(f"PeriLab:\n  Blocks: {{Part: {{Horizon: {h}}}}}\n")
        (d / "results" / "o.csv").write_text(f"Time,Q\n1.0,{2 + 0.3 * h * h}\n")
    assert main(["analyze", "convergence", "R", "--h", "deck:Blocks.Part.Horizon", "--quantity", "csv:Q"]) == 0
    assert "order 2.00, extrapolated 2" in capsys.readouterr().out
