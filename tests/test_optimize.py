"""Tests for the pit optimiser: exact closure against brute force, slope pattern, nested pits."""

from __future__ import annotations

import numpy as np

from geomineplan.optimize import max_closure, nested_pits, precedence_arcs
from geomineplan.project import demo_project


def _section_arcs(nx: int, nz: int) -> tuple[np.ndarray, np.ndarray]:
    """2D section, 45 degree slope with square cells: each cell needs the 3 cells above it."""
    af, at = [], []
    for k in range(nz - 1):
        for i in range(nx):
            for di in (-1, 0, 1):
                if 0 <= i + di < nx:
                    af.append(k * nx + i)
                    at.append((k + 1) * nx + i + di)
    return np.array(af), np.array(at)


def _brute(values: np.ndarray, af: np.ndarray, at: np.ndarray) -> float:
    n = len(values)
    m = ((np.arange(2**n)[:, None] >> np.arange(n)) & 1).astype(bool)  # every subset
    ok = np.all(~m[:, af] | m[:, at], axis=1)
    return float(max(0.0, (m[ok] * values).sum(axis=1).max()))


def test_max_closure_matches_brute_force():
    rng = np.random.default_rng(7)
    nx, nz = 5, 3  # level 0 = bottom
    af, at = _section_arcs(nx, nz)
    for _ in range(25):
        v = np.round(rng.normal(-2, 4, nx * nz))
        mask = max_closure(v, af, at)
        assert np.all(~mask[af] | mask[at]), "result breaks the slope precedence"
        assert v[mask].sum() == _brute(v, af, at)


def test_precedence_pattern_follows_slope():
    arcs = precedence_arcs((10, 10, 10), 45, max_levels=4)
    assert (1, 0, 0) in arcs and (1, 1, 0) in arcs and (1, 1, 1) not in arcs  # level 1 radius 10 m
    # chained arcs must not reach beyond the 45 degree cone by more than one cell at 4 levels
    reach = {(0, 0)}
    for _ in range(4):
        reach = {(a + i, b + j) for a, b in reach for k, i, j in arcs if k == 1} | reach
    assert max(np.hypot(i, j) for i, j in reach) <= 4 + 1e-9
    steep = precedence_arcs((10, 10, 10), 70, max_levels=4)
    assert all(np.hypot(i, j) * 10 <= k * 10 / np.tan(np.radians(70)) + 1e-6 for k, i, j in steep)


def test_nested_pits_grow_with_price():
    p = demo_project()
    table, shells, m = nested_pits(p.blocks, p.topo, p.config, [0.6, 1.0, 1.6], cell=(10, 10, 10))
    assert list(table.ore_t) == sorted(table.ore_t)
    assert table.ore_t.iloc[-1] > 0
    s_lo, s_hi = shells[0.6].z, shells[1.6].z
    assert np.all(np.nan_to_num(s_hi, nan=0) <= np.nan_to_num(s_lo, nan=0) + 1e-6)  # larger pit is deeper everywhere
    # the base-price shell has the highest value at the base price among the three
    assert table.value_base_price.idxmax() == 1


def test_settings_round_trip_keeps_other_lines(tmp_path):
    from geomineplan.optimize import read_settings, settings_from_dict, write_settings

    cfg = demo_project().config
    f = tmp_path / "p.yaml"
    f.write_text("# my comment\nname: x\noptimize:\n  cell: [5, 5, 5]\ndesign:\n  bench_height: 10\n", encoding="utf-8")
    assert read_settings(f, cfg)["cell"] == [5.0, 5.0, 5.0]
    assert read_settings(f, cfg)["cap_iterations"] is False and read_settings(f, cfg)["max_iterations"] == 10000
    st = settings_from_dict({"cell": [10, 10, 15], "rf": [0.6, 1.4, 0.2], "slope": 50, "cap_iterations": True,
                             "max_iterations": 2500, "ground": "pit"}, cfg)
    write_settings(f, st)
    write_settings(f, st)  # twice: still one section
    text = f.read_text(encoding="utf-8")
    assert text.count("optimize:") == 1 and "# my comment" in text and "bench_height: 10" in text
    back = read_settings(f, cfg)
    assert back["cell"] == [10.0, 10.0, 15.0] and back["rf"] == [0.6, 1.4, 0.2] and back["slope"] == 50.0
    assert back["cap_iterations"] is True and back["max_iterations"] == 2500 and back["ground"] == "pit"


def test_floor_from_shell_gives_polygon_at_shell_bottom():
    from geomineplan.optimize import floor_from_shell

    p = demo_project()
    table, shells, _ = nested_pits(p.blocks, p.topo, p.config, [1.0], cell=(10, 10, 10))
    shell = shells[1.0]
    floor, rl = floor_from_shell(shell, p.topo)
    assert len(floor) >= 3
    assert abs(rl - np.nanmin(np.where(shell.z < p.topo.z - 0.5, shell.z, np.nan))) < 1e-6


def test_capped_solver_matches_exact_and_stops_at_cap():
    from geomineplan.optimize import max_closure_capped

    rng = np.random.default_rng(11)
    af, at = _section_arcs(6, 4)
    for _ in range(30):
        v = np.round(rng.normal(-2, 5, 24))
        exact = v[max_closure(v, af, at)].sum()
        m, info = max_closure_capped(v, af, at)  # no cap: exact
        assert info["finished"] and v[m].sum() == exact
        m1, i1 = max_closure_capped(v, af, at, 1)  # capped: still a valid pit, never better than exact
        assert i1["iterations"] <= 1 and np.all(~m1[af] | m1[at])
        assert v[m1].sum() <= exact + 1e-9 <= i1["upper_bound"] + 1e-6


def test_nested_pits_report_iterations_and_cap():
    p = demo_project()
    full, _, _ = nested_pits(p.blocks, p.topo, p.config, [1.0], cell=(10, 10, 10))
    capped, _, _ = nested_pits(p.blocks, p.topo, p.config, [1.0], cell=(10, 10, 10), max_iterations=5)
    assert bool(full.finished.iloc[0]) and full.iterations.iloc[0] > 5
    assert not bool(capped.finished.iloc[0]) and capped.iterations.iloc[0] == 5
    assert capped.value_at_rf.iloc[0] <= full.value_at_rf.iloc[0] + 1e-6


def test_ground_choice_uses_optimiser_topography_when_present():
    from types import SimpleNamespace

    from geomineplan.optimize import ground_options, ground_topography, settings_from_dict

    p = demo_project()
    coarse = p.topo.like(p.topo.z)
    both = SimpleNamespace(topo=p.topo, topo_opt=coarse)
    assert ground_topography(both, "optimise") == (coarse, "optimise")
    assert ground_topography(both, "pit") == (p.topo, "pit")
    only = SimpleNamespace(topo=p.topo, topo_opt=None)
    assert ground_topography(only, "optimise") == (p.topo, "pit")  # falls back to the main topography
    assert [g["available"] for g in ground_options(only)] == [False, True]
    assert settings_from_dict(None, p.config)["ground"] == "optimise"
    try:
        settings_from_dict({"ground": "moon"}, p.config)
        raise AssertionError("bad ground accepted")
    except ValueError:
        pass


def test_block_classes_and_shell_wireframe(tmp_path):
    from geomineplan.optimize import export_shell, shell_mesh

    p = demo_project()
    table, shells, m = nested_pits(p.blocks, p.topo, p.config, [1.0], cell=(10, 10, 10))
    r = export_shell(p.blocks, m, 1.0, p.topo, p.config, tmp_path, "demo")
    names = sorted(x.name for x in r["paths"])
    assert names == ["demo_rf1.00_blocks_pitclass.csv", "demo_rf1.00_shell.dxf", "demo_rf1.00_shell.obj",
                     "demo_rf1.00_shell.tridb", "demo_rf1.00_shell_grid.csv"]
    from geomineplan.io import read_tridb

    back = read_tridb(tmp_path / "demo_rf1.00_shell.tridb")  # our own reader reads it back
    (mesh,) = back.values()
    import pandas as pd

    b = pd.read_csv(tmp_path / "demo_rf1.00_blocks_pitclass.csv")
    assert set(b.pit_class) <= {"ORE", "WASTE", "OUT", "MINED"} and (b.pit_class == "ORE").any()
    # ore tonnes inside the shell = the optimiser's ore tonnes before dilution / mining recovery
    t = b.dx * b.dy * b.dz * b[p.config.density_column]
    ore_t = float(t[b.pit_class == "ORE"].sum()) * p.config.mining_recovery * (1 + p.config.dilution)
    assert abs(ore_t - table.ore_t.iloc[0]) / table.ore_t.iloc[0] < 0.02
    verts, tris = shell_mesh(shells[1.0], p.topo)
    assert len(tris) > 0 and tris.max() < len(verts)
    assert np.allclose(mesh.vertices, verts) and np.array_equal(mesh.triangles, tris)
    assert (tmp_path / "demo_rf1.00_shell.dxf").read_text().count("3DFACE") == len(tris)
