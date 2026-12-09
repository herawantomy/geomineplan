import numpy as np
import pandas as pd
import pytest

from geomineplan import Grid, PlanConfig, Stope
from geomineplan.development import (
    DevConfig,
    Item,
    Profile,
    evaluate_development,
    ramp_path,
    seed_development,
    tube_mesh,
)

EMPTY = pd.DataFrame({c: [] for c in ("x", "y", "z", "dx", "dy", "dz", "au", "density")})


def test_profile_area_and_outline():
    semi = Profile(width=4.0, wall_height=3.0, arch_rise=2.0)          # semicircular back
    assert semi.area == pytest.approx(4 * 3 + np.pi * 4 / 2)
    assert Profile(4.0, 3.0, 0.0).area == pytest.approx(12.0)
    assert Profile(5.0, shape="round").area == pytest.approx(np.pi * 6.25)
    o = semi.outline()
    assert o[:, 0].min() == pytest.approx(-2) and o[:, 0].max() == pytest.approx(2)
    assert o[:, 1].max() == pytest.approx(5.0) and o[:, 1].min() == pytest.approx(0.0)


def test_ramp_path_grade_radius_bottom():
    it = Item("ramp", portal=[0.0, -100.0, 100.0], centre=[0.0, 0.0], radius=25, grade=12.5, bottom=0.0)
    p = ramp_path(it, 5.0)
    assert p[0].tolist() == [0.0, -100.0, 100.0]
    assert p[-1, 2] == pytest.approx(0.0)
    seg = np.diff(p, axis=0)
    g = -seg[:, 2] / np.hypot(seg[:, 0], seg[:, 1])
    assert np.allclose(g, 0.125, atol=1e-3)                            # last partial step within 0.1 %
    spiral = p[np.hypot(p[:, 0], p[:, 1]) < 25.01]
    assert np.allclose(np.hypot(spiral[:, 0], spiral[:, 1]), 25.0, atol=1e-6)
    # total plan length = drop / grade
    assert np.hypot(seg[:, 0], seg[:, 1]).sum() == pytest.approx(100 / 0.125, rel=2e-3)


def test_checks_grade_bend_clearance():
    cfg = PlanConfig()
    dev = DevConfig()
    steep = Item("drive", "steep", "drive", points=[[0, 0, 0], [100, 0, -10]])          # 10 % drive
    bend = Item("drive", "bend", "drive", points=[[0, 0, 0], [20, 0, 0], [20, 5, 0], [40, 5, 0]])
    narrow = Item("drive", "narrow", "crosscut", points=[[0, 0, 0], [50, 0, 0]])
    dev.profiles["crosscut"] = Profile(3.0, 3.0, 0.5)
    ev = evaluate_development([steep, bend, narrow], cfg, dev, EMPTY)
    st = ev.items.set_index("item").status
    assert st["steep"] == "red" and st["bend"] == "red" and st["narrow"] == "red"
    ok = evaluate_development([Item("ramp", "r", "decline", portal=[0, -80, 100], centre=[0, 0], radius=25, grade=14, bottom=0)],
                              cfg, DevConfig(), EMPTY)
    assert ok.items.iloc[0].status == "green"
    assert ok.items.iloc[0].cost == pytest.approx(ok.items.iloc[0].length_m * 5000.0)


def test_standoff_access_and_ore_credit():
    cfg = PlanConfig()
    st = Stope(0, 0, -50, dip=90, length=20, height=20, width=5, name="S1")
    near = Item("ramp", "close", "decline", portal=[0, -60, 50], centre=[0, -20], radius=15, grade=14, bottom=-60)
    far = Item("ramp", "far", "decline", portal=[0, -150, 50], centre=[0, -90], radius=25, grade=14, bottom=-60)
    ev = evaluate_development([near], cfg, DevConfig(), EMPTY, [st])
    assert "standoff" in ev.items.iloc[0].checks and ev.items.iloc[0].status == "red"
    ev2 = evaluate_development([far], cfg, DevConfig(), EMPTY, [st])
    assert ev2.access.iloc[0].status == "yellow"                       # no drive reaches the stope
    acc = Item("drive", "access", "drive", points=[[0, -40, -60], [0, -8, -60]])
    ev3 = evaluate_development([far, acc], cfg, DevConfig(), EMPTY, [st])
    assert ev3.access.iloc[0].status == "green"
    # a drive through ore gets an ore credit
    x = np.arange(0.5, 50, 1.0)
    blocks = pd.DataFrame({"x": x, "y": 0.0, "z": 2.0, "dx": 1.0, "dy": 6.0, "dz": 6.0, "au": 10.0, "density": 2.7})
    ore = evaluate_development([Item("drive", "d", "drive", points=[[0, 0, 0], [50, 0, 0]])], cfg, DevConfig(), blocks)
    assert ore.items.iloc[0].ore_t > 0 and ore.items.iloc[0].ore_credit > 0


def test_seed_and_mesh():
    stopes = [Stope(x, 0, z, strike=90, dip=80, length=20, height=20, width=5, name=f"S{k}")
              for k, (x, z) in enumerate([(-13, -60), (13, -60), (-13, -86), (13, -86)])]
    surf = Grid(-300, -300, 10, np.full((61, 61), 100.0))
    items = seed_development(stopes, surf, DevConfig())
    kinds = [i.kind for i in items]
    assert kinds.count("ramp") == 1 and kinds.count("shaft") == 1 and kinds.count("drive") == 4
    ev = evaluate_development(items, PlanConfig(), DevConfig(), EMPTY, stopes)
    assert ev.summary["stopes_without_access"] == []
    assert ev.items.set_index("kind").loc["ramp", "status"] == "green"
    V, T = tube_mesh(items[0].path(), DevConfig().profiles["decline"])
    assert len(T) == 2 * (len(items[0].path()) - 1) * len(DevConfig().profiles["decline"].outline())
    assert T.max() < len(V)
