"""Topography from an ESRI ASCII grid (.asc) and from DXF triangles or contours."""

import numpy as np
import pytest

from geomineplan import importsurface
from geomineplan.grid import Grid
from geomineplan.importsurface import read_dxf, surface_from_file, topography_from_asc, topography_from_dxf
from geomineplan.io import read_asc
from geomineplan.newproject import create_project, replace_inputs, write_demo
from geomineplan.optimize import write_mesh_dxf
from geomineplan.project import demo_project, load_project


def _write_asc(path, g, corner=True):
    off, key = (g.cell / 2, "corner") if corner else (0.0, "center")
    ny, nx = g.shape
    rows = [" ".join("-9999" if np.isnan(v) else f"{v:.4f}" for v in r) for r in g.z[::-1]]
    path.write_text("\n".join([f"ncols {nx}", f"nrows {ny}", f"xll{key} {g.x0 - off}", f"yll{key} {g.y0 - off}",
                               f"cellsize {g.cell}", "NODATA_value -9999", *rows]) + "\n")
    return path


def _dxf(path, body):
    path.write_text("\n".join(["0", "SECTION", "2", "ENTITIES", *map(str, body), "0", "ENDSEC", "0", "EOF"]) + "\n")
    return path


def _line(pts, z):
    """Old-style 2D polyline: the elevation is on the POLYLINE, the vertices have none."""
    out = [0, "POLYLINE", 8, "CONTOUR", 66, 1, 10, 0, 20, 0, 30, z, 70, 0]
    for x, y in pts:
        out += [0, "VERTEX", 8, "CONTOUR", 10, x, 20, y]
    return [*out, 0, "SEQEND"]


@pytest.mark.parametrize("corner", [True, False])
def test_asc_position_order_and_nodata(tmp_path, corner):
    z = np.arange(12, dtype=float).reshape(3, 4)          # row 0 = south
    z[2, 1] = np.nan
    g = read_asc(_write_asc(tmp_path / "t.asc", Grid(1005.0, 2005.0, 10.0, z), corner))
    assert (g.x0, g.y0, g.cell) == (1005.0, 2005.0, 10.0)
    np.testing.assert_array_equal(g.z, z)


def test_asc_bad_files_are_explained(tmp_path):
    f = tmp_path / "bad.asc"
    head = "ncols 3\nnrows 2\nxllcorner 0\nyllcorner 0\ncellsize 5\n"
    for text, msg in [("1 2 3\n4 5 6\n", "not an ESRI"), (head + "1 2 3\n4 5\n", "5 values"),
                      (head + "1 2 x\n4 5 6\n", "not a number"), (head + "-9999 " * 6, "no-data"),
                      ("ncols 3\nnrows 2\nxllcorner 0\nyllcorner 0\ndx 5\ndy 6\n1 2 3\n4 5 6\n", "not square")]:
        f.write_text(text)
        with pytest.raises(ValueError, match=msg):
            read_asc(f)


def test_asc_large_grid_is_made_coarser(tmp_path, monkeypatch):
    gx, gy = np.meshgrid(np.arange(60.0), np.arange(40.0))
    f = _write_asc(tmp_path / "t.asc", Grid(0.0, 0.0, 1.0, gx + 2 * gy))
    assert topography_from_asc(f).cell == 1
    assert topography_from_asc(f, 5).cell == 5
    assert topography_from_asc(f, 0.2).cell == 1               # never finer than the file
    monkeypatch.setattr(importsurface, "MAX_TOPO_CELLS", 700)
    g = topography_from_asc(f)
    x, y = g.mesh()
    assert g.cell == 2 and g.z.size <= 700
    np.testing.assert_allclose(g.z, x + 2 * y)                 # points stay at their own place


def test_dxf_triangles_as_topography(tmp_path):
    v = np.array([[0, 0, 100], [100, 0, 110], [100, 100, 130], [0, 100, 120]], float)
    f = write_mesh_dxf(v, np.array([[0, 1, 2], [0, 2, 3]]), tmp_path / "t.dxf")
    g = topography_from_dxf(f, 10)
    x, y = g.mesh()
    np.testing.assert_allclose(g.z, 100 + 0.1 * x + 0.2 * y, atol=1e-3)


def test_dxf_contours_as_topography(tmp_path):
    body = []
    for x in range(0, 201, 20):                                # plane z = 300 + x / 2, long two-point contours
        body += _line([(x, 0), (x, 200)], 300 + x / 2)
    body += _line([(-500, -500), (900, -500), (900, 900)], 0)  # map frame at elevation 0
    f = _dxf(tmp_path / "c.dxf", body)
    assert read_dxf(f)[1][1][0, 2] == 310                      # elevation taken from the POLYLINE
    g = topography_from_dxf(f)
    x, _ = g.mesh()
    assert g.cell == 5 and g.shape == (41, 41)
    np.testing.assert_allclose(g.z, 300 + x / 2, atol=1e-6)


def test_dxf_flat_contours_are_refused(tmp_path):
    f = _dxf(tmp_path / "flat.dxf", _line([(0, 0), (50, 0), (50, 50)], 0) + _line([(0, 9), (9, 30)], 0))
    with pytest.raises(ValueError, match="one elevation"):
        topography_from_dxf(f)


def test_project_with_asc_and_dxf_topography(tmp_path):
    d = demo_project()
    d.blocks.to_csv(tmp_path / "bm.csv", index=False)
    asc = _write_asc(tmp_path / "topo.asc", d.topo)
    pf = create_project(tmp_path / "P", tmp_path / "bm.csv", asc, grade="au")
    p = load_project(pf)
    assert p.topo.cell == d.topo.cell and p.topo.shape == d.topo.shape
    np.testing.assert_allclose(p.topo.z, d.topo.z, atol=1e-3)

    demo = write_demo(tmp_path / "demo")
    x, y = d.topo.mesh()
    ny, nx = d.topo.shape
    n = np.arange(ny * nx).reshape(ny, nx)
    a, b, c, e = (q.ravel() for q in (n[:-1, :-1], n[:-1, 1:], n[1:, 1:], n[1:, :-1]))
    dxf = write_mesh_dxf(np.c_[x.ravel(), y.ravel(), d.topo.z.ravel()], np.r_[np.c_[a, b, c], np.c_[a, c, e]],
                         tmp_path / "topo.dxf")
    out = replace_inputs(demo, None, dxf)
    t = load_project(demo).topo
    assert out["topography"].endswith(".dxf")
    near = np.isfinite(t.z)
    gx, gy = t.mesh()
    np.testing.assert_allclose(t.z[near], d.topo.sample(gx[near], gy[near]), atol=1.0)


def test_existing_pit_from_asc(tmp_path):
    topo = Grid(1000.0, 2000.0, 5.0, np.full((41, 41), 500.0))
    z = topo.z.copy()
    z[10:30, 10:30] = 450.0
    surf, info = surface_from_file(_write_asc(tmp_path / "pit.asc", topo.like(z)), topo)
    np.testing.assert_allclose(surf.z, z)
    assert info["source"] == "ASCII grid" and info["floor_rl"] == 450
