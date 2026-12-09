import numpy as np
import pandas as pd
import pytest

from geomineplan import Grid, PlanConfig, Stope, StopeConfig, evaluate_stopes, mathews, seed_stopes
from geomineplan.project import demo_project


def flat(z=100.0, n=61, cell=5.0, x0=-150.0):
    return Grid(x0, x0, cell, np.full((n, n), z))


def cube_blocks(lo=(-30, -30, -60), hi=(30, 30, 40), size=1.0, grade=5.0, density=2.7):
    g = [np.arange(a + size / 2, b, size) for a, b in zip(lo, hi, strict=True)]
    x, y, z = (v.ravel() for v in np.meshgrid(*g, indexing="ij"))
    n = len(x)
    return pd.DataFrame({"x": x, "y": y, "z": z, "dx": size, "dy": size, "dz": size,
                         "au": np.full(n, grade), "density": np.full(n, density)})


def cfg(**kw):
    c = PlanConfig(mining_recovery=1.0, processing_cost=20.0, ga_cost=5.0)
    for k, v in kw.items():
        setattr(c, k, v)
    return c


def test_frame_volume_and_hanging_wall_side():
    v = Stope(0, 0, 0, strike=0, dip=90, length=20, height=10, width=4)
    assert v.volume() == pytest.approx(800.0)
    d = Stope(0, 0, 0, strike=0, dip=60, length=20, height=10, width=4)
    assert d.volume() == pytest.approx(800.0 / np.sin(np.radians(60)))
    # strike north, dips east: east of the centre at the same level is the hanging wall (a > 0)
    _, _, a = d.local(np.array([1.0]), np.array([0.0]), np.array([0.0]))
    assert a[0] > 0
    # going down the stope moves east (down dip)
    assert d.contains(4.0 / np.tan(np.radians(60)), 0, -4.0)
    assert not v.contains(4.0, 0, -4.0)
    # corners are on the boundary
    assert d.contains(*d.corners().T, grow_hw=1e-6, grow_fw=1e-6).all()


def test_material_full_model():
    st = Stope(0, 0, 0, strike=30, dip=75, length=20, height=20, width=5)
    ug = StopeConfig(elos_hw=0.0, elos_fw=0.0)
    ev = evaluate_stopes([st], cube_blocks(), cfg(), ug, flat())
    r = ev.stopes.iloc[0]
    assert r.mined_t == pytest.approx(st.volume() * 2.7, rel=0.03)
    assert r.grade == pytest.approx(5.0, rel=0.01)          # 8 points per block: ~0.1 % volume sampling error
    assert r.dilution_pct == pytest.approx(0.0, abs=1.0)
    # overbreak adds tonnes
    ev2 = evaluate_stopes([st], cube_blocks(), cfg(), StopeConfig(elos_hw=1.0, elos_fw=1.0), flat())
    assert ev2.stopes.iloc[0].mined_t == pytest.approx(st.volume(1, 1) * 2.7, rel=0.03)


def test_ore_only_waste_and_money():
    st = Stope(0, 0, 0, dip=90, length=20, height=20, width=5)
    c = cfg(block_model_type="ore_only", waste_density=2.8)
    ug = StopeConfig(elos_hw=0.0, elos_fw=0.0, dev_cost_per_m=1000, drives_per_stope=2, access_m_per_stope=10)
    empty = cube_blocks().iloc[:0]
    r = evaluate_stopes([st], empty, c, ug, flat()).stopes.iloc[0]
    assert r.mined_t == pytest.approx(2000 * 2.8)
    assert r.grade == 0 and r.revenue == 0
    assert r.cost_development == pytest.approx(50 * 1000)
    assert r.economics == "red"


def test_mathews_values():
    st = Stope(0, 0, 0, dip=90, length=20, height=20, width=5)
    m = mathews(st, StopeConfig(q_prime=10)).set_index("surface")
    assert m.loc["hw", "hr"] == pytest.approx(5.0)
    assert m.loc["back", "hr"] == pytest.approx(2.0)
    assert m.loc["hw", "n_prime"] == pytest.approx(10 * 1.0 * 0.3 * 8.0)
    assert m.loc["back", "n_prime"] == pytest.approx(10 * 1.0 * 0.5 * 2.0)
    assert (m.status == "green").all()
    big = Stope(0, 0, 0, dip=90, length=100, height=80, width=5)
    assert mathews(big, StopeConfig(q_prime=1)).set_index("surface").loc["hw", "status"] == "red"


def test_pillars_and_crown():
    ug = StopeConfig(pillar_min=6, crown_pillar_min=20)
    a = Stope(0, 0, 0, dip=90, length=20, height=20, width=5)
    far = Stope(0, 26.5, 0, dip=90, length=20, height=20, width=5)          # 6.5 m rib pillar
    over = Stope(0, 15, 0, dip=90, length=20, height=20, width=5)
    blocks = cube_blocks()
    ok = evaluate_stopes([a, far], blocks, cfg(), ug, flat()).checks
    assert set(ok[ok.check == "rib pillar"].status) == {"green"}
    bad = evaluate_stopes([a, over], blocks, cfg(), ug, flat()).checks
    assert set(bad[bad.check == "rib pillar"].value) == {"overlap"}
    # stope back at 10 m, ground at 100 m -> 90 m crown; ground at 25 m -> 15 m crown = red
    assert evaluate_stopes([a], blocks, cfg(), ug, flat(25.0)).checks.set_index("check").loc["crown pillar", "status"] == "red"
    assert evaluate_stopes([a], blocks, cfg(), ug, flat()).checks.set_index("check").loc["crown pillar", "status"] == "green"


def test_seed_on_synthetic_lens():
    rng = np.random.default_rng(0)
    b = cube_blocks(lo=(-40, -10, -120), hi=(40, 10, 0), size=2.0, grade=0.2)
    lens = np.abs(b.x * 0.0 + b.y - (b.z + 60) * 0.2) < 3          # thin lens striking east-west, dipping ~79 deg
    b.loc[lens, "au"] = 8.0 + rng.random(lens.sum())
    st = seed_stopes(b, cfg(), StopeConfig(crown_pillar_min=20), flat(100.0), max_stopes=6)
    assert st
    assert all(s.dip > 70 for s in st)
    ev = evaluate_stopes(st, b, cfg(), StopeConfig(), flat(100.0))
    assert ev.summary["margin"] > 0
    assert ev.summary["grade"] > 4


def test_demo_stopes():
    p = demo_project()
    from geomineplan import evaluate

    pit = evaluate(p.design, p.topo, p.blocks, p.config).pit
    cx, cy = np.mean(p.design.floor, axis=0)
    st = seed_stopes(p.blocks, p.config, p.underground, p.topo, pit, focus_xy=(cx, cy))
    ev = evaluate_stopes(st, p.blocks, p.config, p.underground, p.topo, pit)
    assert len(ev.stopes) == len(st)
