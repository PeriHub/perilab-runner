import pytest

np = pytest.importorskip("numpy")

from perilab_runner import case, deck, verify  # noqa: E402
from perilab_runner.runner import Runner  # noqa: E402


def test_slab_bc_ic():
    z = np.array([0.1, 1.9])
    assert abs(verify.slab(z[:1], np.array([1.0]), verify.ALPHA, 0.1, 1.9)[0] - verify.TB) < 1e-6  # held bottom
    assert abs(verify.slab(z[1:], np.array([0.0]), verify.ALPHA, 0.1, 1.9)[0] - verify.T0) < 1.0  # initial


def thermal_csv(meta, factor):
    t = np.linspace(0, 20, 201)
    cols = {f"T{i}": verify.slab(np.full_like(t, z), t, verify.ALPHA * factor, meta["z0"], meta["L"])
            for i, z in enumerate(meta["zs"])}
    return "Time," + ",".join(cols) + "\n" + "".join(
        f"{tt}," + ",".join(str(cols[c][j]) for c in cols) + "\n" for j, tt in enumerate(t))


def elastic_csv(meta, ratio):
    strain = 0.001
    u1, u2 = strain * meta["x1"], strain * meta["x2"]
    F = -ratio * verify.E * strain * meta["area"]
    return f"Time,Force_Rightx,U1x,U2x\n0.001,{F / 2},{u1 / 2},{u2 / 2}\n0.002,{F},{u1},{u2}\n"


def test_write_cases(tmp_path):
    cases = verify.write(tmp_path / "v")
    assert [c.name for c in cases] == list(verify.TESTS)
    iso = tmp_path / "v" / "elastic_box_iso"
    assert len((iso / "box.txt").read_text().splitlines()) == 1 + 40 * 8 * 4
    assert len((iso / "ns_left.txt").read_text().splitlines()) == 1 + 3 * 8 * 4  # x < 1.5 mm
    d = deck.load(iso)
    assert deck.get(d, "Compute Class Parameters.U1.X") == 7.75  # on a node centre, not between 7.25 and 7.75
    assert deck.get(d, "Models.Material Models.Mat.Material Model") == "Correspondence Elastic"
    assert "Horizon Mesh Scaling Y" not in deck.get(d, "Discretization")
    assert len((tmp_path / "v" / "thermal_slab_iso" / "box.txt").read_text().splitlines()) == 1 + 50 * 18 * 10
    sc = deck.load(tmp_path / "v" / "thermal_slab_scaled_corr")
    assert deck.get(sc, "Discretization.Horizon Mesh Scaling Z") == 2.5
    assert deck.get(sc, "Models.Thermal Models.Thermal.Type") == "Correspondence"
    meta = case.read_state(tmp_path / "v" / "thermal_slab_iso")["verify"]
    assert meta["zs"] == pytest.approx([0.3, 0.7, 1.1, 1.5, 1.9]) and meta["L"] == pytest.approx(1.9)
    assert case.read_state(iso)["job"] == {"ranks": 1, "threads": 1, "time_limit": "00:15:00"}


def test_thermal_factor_recovers_alpha(tmp_path):
    c = verify.write(tmp_path / "v", ["thermal_slab_iso"])[0]
    meta = case.read_state(c)["verify"]
    (c / "results").mkdir()
    (c / "results" / "slab.csv").write_text(thermal_csv(meta, 0.9))
    value, note = verify.evaluate(c)
    assert value == pytest.approx(0.9, abs=0.005) and "rms 0.0 K" in note


class FakeRunner(Runner):
    """Writes synthetic results instead of running PeriLab: values per test from `results`."""

    def __init__(self, results):
        super().__init__(project={}, user={})
        self.results = results

    def submit(self, cases, backend=None, force=False, preflight=False):
        return []

    def wait(self, cases, timeout=None):
        for c in cases:
            meta = case.read_state(c)["verify"]
            (c / "results").mkdir(exist_ok=True)
            value = self.results[c.name]
            if value is None or isinstance(value, str):
                case.update_state(c, status="failed", error=value or "boom")
                continue
            text = elastic_csv(meta, value) if c.name.startswith("elastic") else thermal_csv(meta, value)
            (c / "results" / "out.csv").write_text(text)
            case.update_state(c, status="completed")
        return []


def test_verify_statuses(tmp_path):
    results = {"elastic_box_iso": 1.02, "elastic_box_scaled": 1.3, "elastic_box_aniso_scaled": None,
               "thermal_slab_iso": 0.77, "thermal_slab_scaled_corr": 0.8,
               "thermal_slab_scaled_bond": "Block 1: ... does not support an anisotropic Horizon Mesh Scaling ..."}
    rows = verify.verify(FakeRunner(results), study=tmp_path)
    status = {r["case"].split("/")[1]: r["status"] for r in rows}
    assert status == {"elastic_box_iso": "pass", "elastic_box_scaled": "failed", "elastic_box_aniso_scaled": "xfail",
                      "thermal_slab_iso": "xfail", "thermal_slab_scaled_bond": "pass",
                      "thermal_slab_scaled_corr": "failed"}
    assert "E_eff/E = 1.020, tolerance 5%" in rows[0]["note"]
    assert rows[2]["note"].startswith("run failed: boom") and not rows[2].get("error")
    rows = verify.verify(FakeRunner({"elastic_box_iso": None}), study=tmp_path / "b", names=["elastic_box_iso"])
    assert rows[0]["status"] == "failed" and rows[0]["error"]
    rows = verify.verify(FakeRunner({"thermal_slab_scaled_bond": 0.05}), study=tmp_path / "c",
                         names=["thermal_slab_scaled_bond"])  # accepted again: a regression
    assert rows[0]["status"] == "failed" and "expected rejection" in rows[0]["note"]


def test_empty_csv_is_reported(tmp_path):
    c = verify.write(tmp_path / "v", ["elastic_box_iso"])[0]
    (c / "results").mkdir()
    (c / "results" / "box.csv").write_text("Time,Force_Rightx,U1x,U2x\n")
    with pytest.raises(ValueError, match="no data rows"):
        verify.evaluate(c)
