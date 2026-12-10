from pathlib import Path

import numpy as np
import pytest

from geomineplan.grid import Grid
from geomineplan.landform import Landform, benches, build, export_landforms, fit_top_rl, landform_from_dict

FLAT = Grid(0, 0, 2, np.full((300, 300), 100.0))
SQUARE = [[100, 100], [400, 100], [400, 400], [100, 400]]


def test_single_face_cone_height_and_volume():
    # one continuous face (no berm, lift higher than the pile): a square pyramid of side 60 m at 37 degrees
    s = Landform([[100, 100], [160, 100], [160, 160], [100, 160]], kind="stockpile", berm=0, lift_height=100,
                 swell=1.0, density=2.0)
    i = build(s, FLAT).info
    h = 30 * np.tan(np.radians(37))
    assert i["height_m"] == pytest.approx(h, abs=1.0)
    assert i["volume_m3"] == pytest.approx(60 * 60 * h / 3, rel=0.05)
    assert i["capacity_t"] == pytest.approx(2.0 * i["volume_m3"])


def test_lifts_and_berms_and_flat_top():
    lf = Landform(SQUARE, lift_height=20, slope=37, berm=15)
    fb = 15 / (20 / np.tan(np.radians(37)) + 15)                                   # berm share of a lift width
    env = 100 + 20 * np.array([0.0, fb / 2, fb, 1.0, 1 + fb / 2])                  # smooth overall-slope heights
    assert benches(env, lf, 100) == pytest.approx([100, 100, 100, 120, 120])       # berms at 100 and 120 m RL
    assert lf.overall_slope < 37
    cut = build(Landform(SQUARE, top_rl=140), FLAT).info
    assert cut["crest_rl"] == pytest.approx(140) and cut["top_ha"] > 0
    assert cut["volume_m3"] < build(lf, FLAT).info["volume_m3"]


def test_follows_sloping_ground_and_fit():
    gx, gy = FLAT.mesh()
    slope = FLAT.like(100 + 0.1 * gx)                                             # ground rises 10 % to the east
    b = build(Landform(SQUARE, top_rl=180), slope)
    on = np.isfinite(b.z) & (b.z > b.ground + 0.05)
    assert np.all(b.z[on] >= b.ground[on])
    top, ok = fit_top_rl(Landform(SQUARE), FLAT, 3e6)
    assert ok and build(Landform(SQUARE, top_rl=top), FLAT).info["capacity_t"] == pytest.approx(3e6, rel=0.02)
    top2, ok2 = fit_top_rl(Landform(SQUARE), FLAT, 1e9)                           # too much: full
    assert not ok2 and top2 == pytest.approx(build(Landform(SQUARE), FLAT).info["crest_rl"], abs=0.2)


def test_bad_inputs_and_dict_round_trip(tmp_path: Path):
    with pytest.raises(ValueError):
        Landform([[0, 0], [1, 1]])
    with pytest.raises(ValueError):
        Landform(SQUARE, kind="pond")
    d = landform_from_dict({"kind": "stockpile", "footprint": SQUARE, "top_rl": 120})
    assert d.berm == 0 and d.swell == pytest.approx(1.2) and d.top_rl == 120
    paths = export_landforms([build(d, FLAT)], FLAT, tmp_path, "t")
    assert {p.suffix for p in paths} == {".dxf", ".tridb", ".csv"}
    assert "3DFACE" in next(p for p in paths if p.suffix == ".dxf").read_text()


def test_app_builds_saves_and_reloads_dumps(tmp_path: Path):
    from geomineplan.app.server import AppState
    from geomineplan.newproject import write_demo
    from geomineplan.project import design_to_dict, load_project

    pf = write_demo(tmp_path / "demo")
    p = load_project(pf)
    t = p.topo
    x1, y1 = t.x0 + t.cell * 5, t.y0 + t.cell * 5                                 # a corner away from the pit
    foot = [[x1, y1], [x1 + 200, y1], [x1 + 200, y1 + 200], [x1, y1 + 200]]
    st = AppState(p, tmp_path / "out", pf, tmp_path)
    assert st.init_payload()["lands"] == []
    d = design_to_dict(p.design)
    r = st.lands_eval_payload({"design": d, "pits": [d], "sel": 0,
                               "lands": [{"kind": "dump", "name": "west", "footprint": foot}], "fit": 0})
    it = r["items"][0]
    assert it["idx"] and len(it["idx"]) == len(it["z"]) and it["haul"][0]["straight_m"] > 0
    b = r["balance"]
    if r["msg"] and "full" not in r["msg"]:
        assert b["dump_t"] == pytest.approx(b["waste_t"], rel=0.03)
    assert r["lands"][0]["top_rl"] is not None
    st.state_save_payload({})
    q = load_project(pf)
    assert [x.name for x in q.landforms] == ["west"] and q.landforms[0].top_rl == r["lands"][0]["top_rl"]
    out = st.lands_export_payload({})
    assert any(s.endswith(".tridb") for s in out["saved"])
    st.state_save_payload({"lands": []})                                         # removing them drops the section
    assert "landforms" not in pf.read_text(encoding="utf-8")
