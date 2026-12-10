from pathlib import Path

import yaml

from geomineplan.app.server import AppState
from geomineplan.project import demo_project, design_to_dict, save_state

YAML = """# my project
name: test
plan:
  commodities:
  - column: au
    unit: g/t
    price: 1300        # FS price
    recovery: 0.9
  processing_cost: 20  # USD/t
underground:
  q_prime: 10          # assumed
# design follows
design:
  floor: [[0, 0], [10, 0], [10, 10]]
  floor_rl: 100
optimize:
  cell: [10, 10, 15]
"""


def test_save_state_keeps_comments_and_order(tmp_path: Path):
    f = tmp_path / "p.yaml"
    f.write_bytes(YAML.replace("\n", "\r\n").encode())
    save_state(f, design={"floor": [[0, 0], [20, 0], [20, 20]], "floor_rl": 90.0},
               stopes=[{"x": 1.0, "y": 2.0, "z": 3.0, "name": "S1"}],
               plan={"processing_cost": 25.0, "price": 1500.0}, underground={"q_prime": 12.0})
    raw = f.read_bytes()
    assert b"\r\n" in raw and raw.replace(b"\r\n", b"").count(b"\n") == 0          # line endings kept
    text = raw.decode().replace("\r\n", "\n")
    assert "price: 1500        # FS price" in text and "processing_cost: 25  # USD/t" in text
    assert "q_prime: 12          # assumed" in text and "# design follows" in text
    assert text.index("design:") < text.index("optimize:")                          # replaced in place
    d = yaml.safe_load(text)
    assert d["design"]["floor_rl"] == 90.0 and d["stopes"][0]["name"] == "S1" and d["optimize"]["cell"] == [10, 10, 15]
    assert (tmp_path / "saves" / "p_original.yaml").read_bytes().decode().replace("\r\n", "\n") == YAML
    assert len(list((tmp_path / "saves").glob("p_*.yaml"))) == 2                      # original + this save


def test_save_adds_missing_keys_and_keeps_versions(tmp_path: Path):
    import time

    from geomineplan.project import list_saves, read_saved

    f = tmp_path / "q.yaml"
    f.write_text("name: q\nplan:\n  processing_cost: 20\ndesign:\n  floor: [[0, 0], [1, 0], [1, 1]]\n  floor_rl: 1\n",
                 encoding="utf-8")
    save_state(f, plan={"processing_cost": 21.0, "dilution": 0.07}, underground={"q_prime": 9.0},
               development_settings={"max_ramp_grade": 13.0, "profiles": {"decline": {
                   "width": 6, "wall_height": 4, "arch_rise": 1, "cost_per_m": 5000}}})
    d = yaml.safe_load(f.read_text(encoding="utf-8"))
    assert d["plan"]["dilution"] == 0.07 and d["plan"]["processing_cost"] == 21
    assert d["underground"]["q_prime"] == 9 and d["development_settings"]["max_ramp_grade"] == 13
    assert d["development_settings"]["profiles"]["decline"]["width"] == 6
    time.sleep(1.1)
    save_state(f, plan={"processing_cost": 25.0})
    vers = list_saves(f)
    assert len(vers) == 3 and vers[-1]["time"] == "original"
    assert read_saved(f, vers[0]["file"])["plan"]["processing_cost"] == 25
    assert read_saved(f, vers[1]["file"])["plan"]["processing_cost"] == 21


def test_pit_and_underground_share_state(tmp_path: Path):
    st = AppState(demo_project(), tmp_path)
    d = design_to_dict(st.project.design)
    pit0 = st.pit_now().z.copy()
    d["floor_rl"] = d["floor_rl"] - 20
    st.evaluate_payload({"design": d, "plan": {"commodity_price": 2500}})
    assert st.init_payload()["design"]["floor_rl"] == d["floor_rl"]                 # pit page reopens with the edit
    assert (st.pit_now().z <= pit0 + 1e-9).all() and (st.pit_now().z < pit0 - 1).any()   # underground sees it
    ug = st.ug_init_payload()
    assert ug["plan"]["commodity_price"] == 2500
    if ug["stopes"]:
        moved = [dict(s) for s in ug["stopes"]]
        moved[0]["z"] -= 7
        st.ug_evaluate_payload({"stopes": moved, "development": ug["development"], "plan": ug["plan"], "ug": ug["ug"],
                                "dev_settings": ug["dev_settings"]})
        u = st.underground_payload()
        assert abs(min(c[2] for c in u["stopes"][0]["corners"]) - (moved[0]["z"] - moved[0]["height"] / 2)) < 1e-6
    assert "error" in st.state_save_payload({})                                     # demo has no project file


def test_block_layer_has_waste_flag_and_code_columns(tmp_path: Path):
    p = demo_project()
    p.blocks["domain"] = (p.blocks.x > p.blocks.x.median()).astype(int) + 1     # a code column like a domain
    st = AppState(p, tmp_path)
    ore = st.init_payload()["ore"]
    n = len(ore["x"])
    assert len(ore["o"]) == n and set(ore["o"]) == {0, 1}                   # ore and waste blocks, flagged
    assert ore["cat"]["domain"]["labels"] == ["1", "2"] and len(ore["cat"]["domain"]["v"]) == n
    assert all(c not in ore["cat"] for c in ("x", "y", "z", ore["element"]))  # coordinates and grade are not codes


def _second_pit(d: dict, dx: float) -> dict:
    e = dict(d)
    e["floor"] = [[x + dx, y] for x, y in d["floor"]]
    e["name"] = "east"
    return e


def test_several_pits_evaluate_save_and_reload(tmp_path: Path):
    import numpy as np

    from geomineplan.evaluate import evaluate, evaluate_pits
    from geomineplan.newproject import write_demo
    from geomineplan.project import load_project

    pf = write_demo(tmp_path / "demo")
    p = load_project(pf)
    d1 = design_to_dict(p.design)
    xs = [x for x, _ in d1["floor"]]
    far = _second_pit(d1, 3 * (max(xs) - min(xs)) + 400)       # well away: no shared ground
    from geomineplan.project import design_from_dict
    pits = [p.design, design_from_dict(far)]
    comb, evs = evaluate_pits(pits, p.topo, p.blocks, p.config)
    one = evaluate(pits[1], p.topo, p.blocks, p.config).summary
    assert comb.summary["waste_t"] == __import__("pytest").approx(evs[0].summary["waste_t"] + one["waste_t"], rel=0.01)
    assert len(comb.summary["pits"]) == 2 and comb.summary["pits"][1]["name"] == "east"
    assert np.all(comb.pit.z <= np.fmin(evs[0].pit.z, evs[1].pit.z) + 1e-9)
    # two copies of the same pit: the shared ground counts once
    same, _ = evaluate_pits([p.design, p.design], p.topo, p.blocks, p.config)
    assert same.summary["ore_t"] == __import__("pytest").approx(evs[0].summary["ore_t"], rel=1e-6)
    # through the app: evaluate with two pits, Save, reload -> both pits back
    st = AppState(p, tmp_path / "out", pf, tmp_path)
    near = _second_pit(d1, max(xs) - min(xs) + 120)
    r = st.evaluate_payload({"design": near, "plan": None, "pits": [d1, near], "sel": 1})
    assert len(r["summary"]["pits"]) == 2 and r["summary"]["selected"] == 1
    st.state_save_payload({})
    q = load_project(pf)
    assert [d.name for d in q.pits] == [p.design.name, "east"]
    assert st.init_payload()["sel"] == 1 and len(st.init_payload()["pits"]) == 2
    # removing the second pit and saving drops the section
    st.evaluate_payload({"design": d1, "plan": None, "pits": [d1], "sel": 0})
    st.state_save_payload({})
    assert load_project(pf).more_pits == [] and "more_pits" not in pf.read_text(encoding="utf-8")


def test_pit_at_topography_edge_is_flagged():
    from geomineplan.evaluate import evaluate
    from geomineplan.project import design_from_dict

    p = demo_project()
    ok = evaluate(p.design, p.topo, p.blocks, p.config).floor_checks
    assert "topography edge" not in set(ok.check)
    d = design_to_dict(p.design)
    x0 = p.topo.x0 + 20                                                     # floor right at the west edge
    xs = [x for x, _ in d["floor"]]
    d["floor"] = [[x - min(xs) + x0, y] for x, y in d["floor"]]
    fc = evaluate(design_from_dict(d), p.topo, p.blocks, p.config).floor_checks
    row = fc[fc.check == "topography edge"]
    assert len(row) == 1 and row.status.iloc[0] == "yellow"
