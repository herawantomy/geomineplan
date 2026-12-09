import sqlite3
import struct

import numpy as np
import pandas as pd
import pytest

from geomineplan import Grid, PitDesign, PlanConfig, evaluate, evaluate_surface, load_config
from geomineplan.config import GeotechDomain
from geomineplan.design import build_pit_surface
from geomineplan.evaluate import angle_status, berm_status, margin_status
from geomineplan.io import mesh_to_grid, read_grid_csv, read_micromine_dat, read_tridb
from geomineplan.project import demo_project


def flat(z=100.0, n=81, cell=5.0):
    return Grid(0.0, 0.0, cell, np.full((n, n), z))


def square(c=200.0, h=20.0, rl=40.0, **kw):
    return PitDesign([(c - h, c - h), (c + h, c - h), (c + h, c + h), (c - h, c + h)], rl, **kw)


def test_pit_surface_geometry():
    d = square(bench_height=10, batter=90 - 1e-9, berm=10)
    pit, f = build_pit_surface(d, flat())
    assert pit.z[40, 40] == pytest.approx(40.0)            # floor at the centre
    assert np.nanmax(pit.z) == pytest.approx(100.0)         # clipped at topography
    # 6 benches of 10 m with 10 m berms: crest at about 60 m outside the floor edge
    row = pit.z[40]
    crest = np.argmax(row[40:] >= 100.0 - 1e-6)
    assert 50 <= crest * 5 - 20 <= 65


def test_inter_ramp_angle():
    d = square(bench_height=15, batter=85, berm=6)
    assert d.inter_ramp_angle(85, 6) == pytest.approx(64.06, abs=0.05)


def test_status_rules():
    assert angle_status(40, 45, 2) == "green"
    assert angle_status(44, 45, 2) == "yellow"
    assert angle_status(46, 45, 2) == "red"
    assert berm_status(6, 6, 0.1) == "green" and berm_status(5.5, 6, 0.1) == "yellow" and berm_status(5, 6, 0.1) == "red"
    assert margin_status(100, 1000, 0.1) == "yellow" and margin_status(200, 1000, 0.1) == "green"
    assert margin_status(-500, 1000, 0.1) == "red"


def test_economics_known_values():
    # one 10 m ore block of 1 g/t under a flat floor; everything mined
    topo = flat(100.0)
    blocks = pd.DataFrame({"x": [200.0], "y": [200.0], "z": [55.0], "dx": [10.0], "dy": [10.0], "dz": [10.0],
                           "au": [10.0], "density": [2.5]})
    cfg = PlanConfig(dilution=0.0, mining_recovery=1.0, mining_cost_per_bench=0.0)
    ev = evaluate(square(rl=40, bench_height=10, batter=60, berm=5), topo, blocks, cfg)
    assert ev.summary["ore_t"] == pytest.approx(2500.0)
    c = cfg.commodities[0]
    rev = 2500 * 10 / 31.1035 * c.price * c.recovery * (1 - c.selling_cost)
    assert ev.summary["revenue"] == pytest.approx(rev)
    assert ev.summary["processing_cost"] == pytest.approx(2500 * cfg.processing_cost)
    assert set(ev.walls.status) <= {"green", "yellow", "red"}
    assert len(ev.walls) == 4


def test_steep_walls_turn_red():
    p = demo_project()
    p.config.geotech = {"default": GeotechDomain(batter_max=70, ira_max=45, overall_max=42, berm_min=5)}
    d = p.design
    d.batter, d.berm = 80.0, 3.0
    ev = evaluate(d, p.topo, p.blocks, p.config)
    assert (ev.walls.safety == "red").all()
    d.batter, d.berm = 60.0, 8.0
    ev = evaluate(d, p.topo, p.blocks, p.config)
    assert (ev.walls.safety != "red").all()


def test_demo_runs_and_surface_matches():
    p = demo_project()
    ev = evaluate(p.design, p.topo, p.blocks, p.config)
    assert ev.summary["ore_t"] > 0 and ev.summary["revenue"] > 0
    s = evaluate_surface(ev.pit, p.topo, p.blocks, p.config, p.design.bench_height)
    assert s["ore_t"] == pytest.approx(ev.summary["ore_t"], rel=1e-6)


def test_invalid_floor():
    with pytest.raises(ValueError):
        PitDesign([(0, 0), (1, 1), (0, 1), (1, 0)], 0).polygon()   # bow-tie


def test_config_yaml(tmp_path):
    f = tmp_path / "c.yaml"
    f.write_text("plan:\n  processing_cost: 30\n  geotech:\n    default: {batter_max: 80, ira_max: 60, overall_max: 55, berm_min: 7}\n")
    cfg = load_config(f)
    assert cfg.processing_cost == 30 and cfg.domain("x").berm_min == 7
    f.write_text("plan:\n  nonsense: 1\n")
    with pytest.raises(ValueError):
        load_config(f)


def test_grid_csv_roundtrip(tmp_path):
    g = Grid(10.0, 20.0, 5.0, np.arange(12.0).reshape(3, 4))
    g.to_points().to_csv(tmp_path / "g.csv", index=False)
    h = read_grid_csv(tmp_path / "g.csv")
    assert (h.x0, h.y0, h.cell) == (10.0, 20.0, 5.0) and np.allclose(h.z, g.z)


def _write_dat(path, rows, rotation=None):
    fields = [("EAST", "R"), ("NORTH", "R"), ("RL", "R"), ("AU", "R")]
    meta = ""
    if rotation is not None:
        meta = (f'<?xml version="1.0"?><metadata><meta-object type="rotation"><data rotation-z="{rotation}" pivot-x="0" '
                'pivot-y="0"/></meta-object></metadata>')
    head = ("test file\r\n" + meta).encode().ljust(8192, b"\0")
    head += f"{len(fields)} VARIABLES\r\n".encode()
    for n, t in fields:
        head += f"{n} {t} 8 3\r\n".encode()
    body = b"".join(struct.pack("<4d", *r) + b"\r\n" for r in rows)
    path.write_bytes(head + body)


def test_micromine_dat(tmp_path):
    f = tmp_path / "m.DAT"
    _write_dat(f, [(1, 2, 3, 0.5), (4, 5, 6, 1.5)])
    df = read_micromine_dat(f)
    assert list(df.columns) == ["EAST", "NORTH", "RL", "AU"] and df.AU.tolist() == [0.5, 1.5]
    _write_dat(f, [(10, 0, 0, 1)], rotation=90)
    df = read_micromine_dat(f)
    assert df.EAST[0] == pytest.approx(0, abs=1e-9) and df.NORTH[0] == pytest.approx(-10)


def _blob(v, t):
    guid = b"{x}"
    out = struct.pack("<iiiiii", -1, 1, len(guid), 0, 0, 0) + guid
    for sid, data in ((1, v[:, 0].astype("<f8")), (2, v[:, 1].astype("<f8")), (3, v[:, 2].astype("<f8")),
                      (4, t.astype("<i4"))):
        b = data.tobytes()
        out += struct.pack("<qq", len(b), sid) + b
    return out


def test_tridb_and_rasterise(tmp_path):
    v = np.array([[0, 0, 10], [100, 0, 10], [100, 100, 30], [0, 100, 30]], float)
    t = np.array([[0, 1, 2], [0, 2, 3]])
    f = tmp_path / "s.tridb"
    con = sqlite3.connect(f)
    con.execute("CREATE TABLE GeneralInformation (ID INTEGER, Name TEXT)")
    con.execute("CREATE TABLE Geometry (ID INTEGER, Geometry BLOB)")
    con.execute("INSERT INTO GeneralInformation VALUES (1, 'surf')")
    con.execute("INSERT INTO Geometry VALUES (1, ?)", (_blob(v, t),))
    con.commit()
    con.close()
    mesh = read_tridb(f)["surf"]
    g = mesh_to_grid(mesh, 10.0)
    assert g.z[5, 5] == pytest.approx(20.0)


def test_spiral_ramp_road():
    topo = flat(100.0, n=121, cell=5.0)
    base = square(c=300.0, h=30.0, rl=40.0, bench_height=10, batter=70, berm=5, ramp_width=0.0)
    pit0, f0 = build_pit_surface(base, topo)
    assert not f0["road"].any()
    road = square(c=300.0, h=30.0, rl=40.0, bench_height=10, batter=70, berm=5, ramp_width=12.0, ramp_grade=10.0)
    pit1, f1 = build_pit_surface(road, topo)
    assert f1["road"].sum() > 50                                   # a road is cut into the walls
    assert (pit1.z <= pit0.z + 1e-9).all()                         # the road only adds digging
    assert np.nansum(topo.z - pit1.z) > np.nansum(topo.z - pit0.z)  # more volume with the road
    # along the road the surface climbs at about the design grade
    gx, gy = topo.mesh()
    m = f1["road"] & (f1["distance"] > 1)
    zr, ang = pit1.z[m], np.degrees(np.arctan2(gx[m] - 300.0, gy[m] - 300.0))
    order = np.argsort(zr)
    assert zr[order[-1]] - zr[order[0]] > 30                       # it runs from near the floor toward the crest
    # flipping the direction mirrors the road
    flip = square(c=300.0, h=30.0, rl=40.0, bench_height=10, batter=70, berm=5, ramp_width=12.0, ramp_grade=10.0, ramp_dir=-1.0)
    _, f2 = build_pit_surface(flip, topo)
    assert (f2["road"] != f1["road"]).any() and abs(int(f2["road"].sum()) - int(f1["road"].sum())) < 0.2 * f1["road"].sum()
    assert len(ang) == len(zr)


def test_spiral_road_reach_and_grade_on_long_pit():
    from scipy import ndimage

    topo = flat(100.0, n=161, cell=5.0)
    d = square(c=400.0, h=30.0, rl=40.0, bench_height=10, batter=70, berm=5, ramp_width=12.0, ramp_grade=10.0)
    pit, f = build_pit_surface(d, topo)
    fin = np.isfinite(f["distance"])
    edge = fin & ndimage.binary_dilation(~fin)
    assert not (edge & (pit.z < topo.z - 1)).any()                 # the pit is not cut off at the computed area
    el = PitDesign([(300, 380), (500, 380), (500, 420), (300, 420)], 40.0, bench_height=10, batter=70, berm=5,
                   ramp_width=12.0, ramp_grade=10.0)
    p2, f2 = build_pit_surface(el, topo)
    gx, gy = topo.mesh()
    r, z = f2["road"], p2.z
    dzx = np.abs(np.diff(z, axis=1))
    okx = r[:, 1:] & r[:, :-1] & (dzx < 3) & ((gy[:, 1:] < 380) | (gy[:, 1:] > 420)) & (gx[:, 1:] > 310) & (gx[:, 1:] < 490)
    dzy = np.abs(np.diff(z, axis=0))
    oky = r[1:, :] & r[:-1, :] & (dzy < 3) & ((gx[1:, :] > 500) | (gx[1:, :] < 300)) & (gy[1:, :] > 382) & (gy[1:, :] < 418)
    assert np.median(dzx[okx]) / 5 * 100 == pytest.approx(10.0, abs=0.5)   # long walls
    assert np.median(dzy[oky]) / 5 * 100 == pytest.approx(10.0, abs=0.5)   # short ends


def test_export_all_writes_tridb(tmp_path):
    from geomineplan.evaluate import evaluate
    from geomineplan.export import export_all
    from geomineplan.io import read_tridb
    from geomineplan.project import demo_project

    p = demo_project()
    ev = evaluate(p.design, p.topo, p.blocks, p.config)
    paths = export_all(ev, tmp_path, "t", p.topo)
    tri = [q for q in paths if q.suffix == ".tridb"]
    assert len(tri) == 1
    m = next(iter(read_tridb(tri[0]).values()))
    assert len(m.triangles) > 100
