import numpy as np
import pytest

from geomineplan.evaluate import evaluate_surface
from geomineplan.grid import Grid
from geomineplan.importsurface import read_dxf, surface_from_file
from geomineplan.project import demo_project
from geomineplan.shelldesign import export_design


def _bowl(cell=5.0, n=81, depth=60.0, r=80.0):
    xs = np.arange(n) * cell
    gx, gy = np.meshgrid(xs, xs)
    topo = Grid(1000.0, 2000.0, cell, np.full((n, n), 500.0))
    rr = np.hypot(gx - xs.mean(), gy - xs.mean())
    return topo, topo.like(np.where(rr < r, 500.0 - depth * (1 - (rr / r) ** 2), 500.0))


def test_dxf_and_tridb_round_trip(tmp_path):
    topo, pit = _bowl()
    files = export_design(pit, topo, tmp_path, "bowl")
    for suffix in (".dxf", ".tridb", ".csv"):
        f = next(x for x in files if x.suffix == suffix)
        surf, info = surface_from_file(f, topo)
        inside = pit.z < 499
        assert np.nanmax(np.abs(surf.z[inside] - pit.z[inside])) < 1.0, suffix
        assert np.all(surf.z <= topo.z + 1e-9)                 # never above the ground
        assert info["floor_rl"] == pytest.approx(440, abs=1)


def _lwpoly(pts, z):
    out = ["0", "LWPOLYLINE", "8", "PIT", "90", str(len(pts)), "70", "1", "38", str(z)]
    for x, y in pts:
        out += ["10", f"{x}", "20", f"{y}"]
    return out


def test_dxf_strings_are_triangulated_and_clipped(tmp_path):
    topo, _ = _bowl()
    cx, cy = 1200.0, 2200.0
    body = []
    for r, z in [(80, 500), (55, 480), (30, 460), (8, 440)]:      # crest to floor contours
        a = np.linspace(0, 2 * np.pi, 40, endpoint=False)
        body += _lwpoly(list(zip(cx + r * np.cos(a), cy + r * np.sin(a), strict=False)), z)
    f = tmp_path / "strings.dxf"
    f.write_text("\n".join(["0", "SECTION", "2", "ENTITIES", *body, "0", "ENDSEC", "0", "EOF"]) + "\n")
    mesh, strings = read_dxf(f)
    assert mesh is None and len(strings) == 4
    surf, info = surface_from_file(f, topo)
    assert "strings" in info["source"]
    assert info["floor_rl"] == pytest.approx(440, abs=3)
    assert info["area_ha"] == pytest.approx(np.pi * 80 ** 2 / 1e4, rel=0.15)
    gx, gy = topo.mesh()
    assert np.all(surf.z[np.hypot(gx - cx, gy - cy) > 90] == 500)  # outside the crest stays ground


def test_wrong_coordinates_are_reported(tmp_path):
    topo, pit = _bowl()
    far = Grid(pit.x0 + 1e5, pit.y0, pit.cell, pit.z)
    f = next(x for x in export_design(far, far.like(np.full(far.shape, 500.0)), tmp_path, "far") if x.suffix == ".dxf")
    with pytest.raises(ValueError, match="nowhere below"):
        surface_from_file(f, topo)


def test_demo_import_evaluates(tmp_path):
    p = demo_project()
    ny, nx = p.topo.shape
    gx, gy = p.topo.mesh()
    cx, cy = gx.mean(), gy.mean()
    rr = np.hypot(gx - cx, gy - cy)
    pit = p.topo.like(np.where(rr < 120, p.topo.z - 60 * (1 - (rr / 120) ** 2), p.topo.z))
    f = next(x for x in export_design(pit, p.topo, tmp_path, "demo") if x.suffix == ".dxf")
    surf, _ = surface_from_file(f, p.topo)
    a = evaluate_surface(surf, p.topo, p.blocks, p.config, 10)
    b = evaluate_surface(pit, p.topo, p.blocks, p.config, 10)
    assert a["ore_t"] + a["waste_t"] == pytest.approx(b["ore_t"] + b["waste_t"], rel=0.02)
    assert "ebitda" in a
