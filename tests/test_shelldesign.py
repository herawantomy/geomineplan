"""Pit design from a shell: benches nest, walls keep the inter-ramp angle, roads add waste, minimum width holds."""

import numpy as np

from geomineplan.evaluate import evaluate_surface
from geomineplan.grid import Grid
from geomineplan.optimize import nested_pits
from geomineplan.project import demo_project
from geomineplan.shelldesign import ShellDesignParams, design_from_shell, export_design


def _bowl(cell=5.0, n=121, depth=90.0, r=120.0):
    xs = np.arange(n) * cell
    gx, gy = np.meshgrid(xs, xs)
    topo = Grid(0.0, 0.0, cell, np.full((n, n), 500.0))
    rr = np.hypot(gx - xs.mean(), gy - xs.mean())
    shell = np.where(rr < r, 500.0 - depth * (1 - (rr / r) ** 2), 500.0)
    return topo, topo.like(shell)


def test_design_follows_shell_and_slopes():
    topo, shell = _bowl()
    d, info = design_from_shell(shell, topo, ShellDesignParams(15, 85, 6, 0, 12, 20))
    assert info["pits"] == 1 and info["benches"] >= 6
    z = d.z
    assert np.all(z <= topo.z + 1e-9)
    assert z.min() <= shell.z.min() + 15                       # reaches the shell bottom (within a bench)
    gy, gx = np.gradient(z, topo.cell)
    ira = np.degrees(np.arctan(15 / (15 / np.tan(np.radians(85)) + 6)))
    # overall wall angle (crest to toe) never steeper than the inter-ramp angle, checked along a radius
    prof = z[60, 60:]
    toe = np.argmax(prof > prof.min() + 0.5)
    crest = np.argmax(prof >= 499.99)
    overall = np.degrees(np.arctan((prof[crest] - prof[toe]) / ((crest - toe) * topo.cell)))
    assert overall <= ira + 1.0


def test_road_adds_waste_and_min_width_widens():
    topo, bowl = _bowl()
    rr = np.hypot(*(g - g.mean() for g in topo.mesh()))
    shell = topo.like(np.where(rr < 80, 410.0, 500.0))        # vertical-walled shell: no room for a road
    assert bowl is not None
    vol = lambda g: float(np.nansum(topo.z - g.z)) * topo.cell ** 2   # noqa: E731
    d0, _ = design_from_shell(shell, topo, ShellDesignParams(15, 85, 6, 0, 12, 20))
    d1, i1 = design_from_shell(shell, topo, ShellDesignParams(15, 85, 6, 12, 10, 20))
    assert vol(d1) > vol(d0) * 1.05 and i1["road_m"] > 0
    narrow = topo.like(np.where(np.abs(topo.mesh()[0] - 300) < 4, 470.0, 500.0))  # an 8 m wide slot
    w, _ = design_from_shell(narrow, topo, ShellDesignParams(15, 85, 6, 0, 12, 30))
    bottom = w.z <= 486
    assert bottom.any() and (bottom.any(axis=0).sum() * topo.cell) >= 25           # widened to about 30 m


def test_demo_design_from_optimiser_shell(tmp_path):
    p = demo_project()
    tab, shells, m = nested_pits(p.blocks, p.topo, p.config, [1.0], cell=(10, 10, 10), slope_deg=50)
    d, info = design_from_shell(shells[1.0], p.topo, ShellDesignParams(10, 70, 6, 15, 10, 30))
    sh = evaluate_surface(shells[1.0], p.topo, p.blocks, p.config, 10)
    de = evaluate_surface(d, p.topo, p.blocks, p.config, 10)
    assert de["waste_t"] > sh["waste_t"]                     # benches and road cost waste
    assert de["ore_t"] > 0.8 * sh["ore_t"]                   # but keep most of the ore
    files = export_design(d, p.topo, tmp_path, "demo")
    assert all(f.exists() for f in files) and len(files) == 4
