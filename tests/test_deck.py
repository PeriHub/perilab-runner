import copy

import pytest

from perilab_runner import case, deck

BASE = {"PeriLab": {
    "Models": {"Thermal Models": {"Thermal": {"Thermal Conductivity": 0.12}}},
    "Blocks": {"Part": {"Horizon": 0.6, "Density": 1.24e-9}},
    "Outputs": {"a.b": {"Output Filename": "x"}},
}}


def test_get_set_paths():
    d = {"PeriLab": {}}
    deck.set(d, "Models.Thermal Models.Thermal.Thermal Conductivity", 0.25)
    assert d["PeriLab"]["Models"]["Thermal Models"]["Thermal"]["Thermal Conductivity"] == 0.25
    assert deck.get(BASE, "PeriLab.Blocks.Part.Horizon") == 0.6
    assert deck.get(BASE, r"Outputs.a\.b.Output Filename") == "x"
    assert deck.get(BASE, ["Outputs", "a.b", "Output Filename"]) == "x"
    assert deck.get(BASE, "Blocks.Nope", None) is None
    with pytest.raises(KeyError, match="Nope"):
        deck.get(BASE, "Blocks.Nope")


def test_sweep_3x3(tmp_path):
    base = deck.load(deck.write_case(tmp_path, "base", BASE))
    mesh = tmp_path / "box.txt"
    mesh.write_text("mesh")
    k, h = "Models.Thermal Models.Thermal.Thermal Conductivity", "Blocks.Part.Horizon"
    for name, d in deck.product(base, {k: [0.12, 0.25, 0.4], h: [0.6, 1.2, 1.8]}):
        deck.write_case(tmp_path / "S", name, d, files=[mesh], base=base)

    cases = case.discover([tmp_path / "S"])
    assert len(cases) == 9
    c = tmp_path / "S" / "Thermal_Conductivity=0.25-Horizon=1.8"
    assert (c / "box.txt").read_text() == "mesh"
    assert deck.get(deck.load(c), h) == 1.8
    assert case.read_state(c)["params"] == {k: 0.25, h: 1.8}
    assert case.read_state(tmp_path / "S" / "Thermal_Conductivity=0.12-Horizon=0.6")["params"] == {}


def test_diff_added_removed_escaped():
    d = {"PeriLab": {"Blocks": {"Part": {"Horizon": 0.6}}, "Outputs": {"a.b": {"Output Filename": "y"}},
                     "Solver": {"Fixed dt": 1e-3}}}
    assert deck.diff(BASE, d) == {
        "Models": None, "Blocks.Part.Density": None, r"Outputs.a\.b.Output Filename": "y", "Solver": {"Fixed dt": 1e-3},
    }


def test_write_case_pending_and_submitted(tmp_path):
    c = deck.write_case(tmp_path, "c", BASE, files=[tmp_path / "missing.txt"])
    assert case.pending(c) == "missing file(s): missing.txt"
    deck.write_case(tmp_path, "c", BASE)
    assert case.pending(c) is None
    case.update_state(c, job_id="42")
    deck.write_case(tmp_path, "c", deck.set(copy.deepcopy(BASE), "Blocks.Part.Horizon", 9.0))
    assert deck.get(deck.load(c), "Blocks.Part.Horizon") == 0.6  # submitted case kept
