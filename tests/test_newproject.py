"""New project from a block-model file (odd column names, no size / density / topography) and the demo files."""

import numpy as np

from geomineplan.evaluate import evaluate
from geomineplan.newproject import create_project, inspect_blocks, list_projects, write_demo
from geomineplan.project import demo_project, load_project


def _odd_model(path):
    b = demo_project().blocks.rename(columns={"x": "EAST", "y": "NORTH", "z": "RL", "au": "AU_PPM"})
    b.drop(columns=["dx", "dy", "dz", "density", "domain"]).to_csv(path, index=False)


def test_inspect_guesses_columns(tmp_path):
    _odd_model(tmp_path / "bm.csv")
    info = inspect_blocks(tmp_path / "bm.csv")
    assert info["guess"]["x"] == "EAST" and info["guess"]["y"] == "NORTH" and info["guess"]["z"] == "RL"
    assert info["grades"][0] == "AU_PPM" and info["unit"] == "g/t"
    assert info["block_size"] == {"dx": 10.0, "dy": 10.0, "dz": 10.0}


def test_create_project_without_topography(tmp_path):
    _odd_model(tmp_path / "bm.csv")
    f = create_project(tmp_path / "P1", tmp_path / "bm.csv", None, grade="AU_PPM",
                       columns={"x": "EAST", "y": "NORTH", "z": "RL"}, block_size=[10, 10, 10], density=2.6)
    p = load_project(f)
    assert {"dx", "density"} <= set(p.blocks.columns) and np.allclose(p.blocks.density, 2.6)
    top = (p.blocks.z + 5).max()
    assert abs(np.nanmax(p.topo.z) - top) < 1e-6           # ground = top of the model
    assert p.topo.z.shape[0] > 60                           # padded around the model
    ev = evaluate(p.design, p.topo, p.blocks, p.config)
    assert ev.summary["ore_t"] > 0
    assert [r["file"] for r in list_projects(tmp_path)] == ["P1/project_P1.yaml"]


def test_ore_only_needs_topography(tmp_path):
    _odd_model(tmp_path / "bm.csv")
    try:
        create_project(tmp_path / "P2", tmp_path / "bm.csv", None, grade="AU_PPM", model_type="ore_only",
                       columns={"x": "EAST", "y": "NORTH", "z": "RL"}, block_size=[10, 10, 10], density=2.6)
    except ValueError as e:
        assert "topography" in str(e)
    else:
        raise AssertionError("expected ValueError")


def test_demo_files_load_like_the_demo(tmp_path):
    f = write_demo(tmp_path / "demo")
    p, d = load_project(f), demo_project()
    assert len(p.blocks) == len(d.blocks)
    a = evaluate(p.design, p.topo, p.blocks, p.config).summary
    b = evaluate(d.design, d.topo, d.blocks, d.config).summary
    assert abs(a["margin"] - b["margin"]) / abs(b["margin"]) < 1e-3
    assert write_demo(tmp_path / "demo") == f                # kept, not rewritten


def test_topography_in_other_coordinates_is_refused(tmp_path):
    import pytest

    _odd_model(tmp_path / "bm.csv")
    t = demo_project().topo
    gx, gy = t.mesh()
    import pandas as pd
    pd.DataFrame({"x": gx.ravel() + 3e5, "y": gy.ravel() + 1.9e6, "z": t.z.ravel()}).to_csv(tmp_path / "topo.csv", index=False)
    with pytest.raises(ValueError, match="same coordinates"):
        create_project(tmp_path / "P2", tmp_path / "bm.csv", tmp_path / "topo.csv", grade="AU_PPM",
                       columns={"x": "EAST", "y": "NORTH", "z": "RL"}, block_size=[10, 10, 10], density=2.6, move=True)
    assert (tmp_path / "bm.csv").exists() and (tmp_path / "topo.csv").exists()   # uploads kept for the next try


def test_replace_block_model_and_topography_keeps_the_project(tmp_path):
    import pandas as pd
    import pytest
    import yaml

    from geomineplan.newproject import project_needs, replace_inputs

    pf = write_demo(tmp_path / "demo")
    before = yaml.safe_load(pf.read_text(encoding="utf-8"))
    names = [n["name"] for n in project_needs(pf)]
    assert {"x", "au", "density"} <= set(names)
    # new block model with other column names, no size or density columns, grade +10 %
    b = demo_project().blocks
    nb = b.rename(columns={"x": "EAST", "y": "NORTH", "z": "RL", "au": "Au_ppm"}).drop(columns=["dx", "dy", "dz", "density"])
    nb["Au_ppm"] *= 1.1
    nb.to_csv(tmp_path / "new_bm.csv", index=False)
    out = replace_inputs(pf, tmp_path / "new_bm.csv", None, columns={"x": "EAST", "y": "NORTH", "z": "RL", "au": "Au_ppm"},
                         block_size=[10, 10, 10], density=2.7)
    after = yaml.safe_load(pf.read_text(encoding="utf-8"))
    assert after["design"] == before["design"] and after["plan"] == before["plan"]   # design and costs stay
    assert after["inputs"]["blocks"] == out["blocks"] != before["inputs"]["blocks"]
    assert (pf.parent / before["inputs"]["blocks"]).exists()                        # old file kept
    p = load_project(pf)
    assert p.blocks.au.sum() == pytest.approx(b.au.sum() * 1.1, rel=1e-3)
    # topography in other coordinates: refused, project file unchanged
    t = p.topo
    gx, gy = t.mesh()
    pd.DataFrame({"x": gx.ravel() + 5e5, "y": gy.ravel(), "z": t.z.ravel()}).to_csv(tmp_path / "far.csv", index=False)
    text = pf.read_text(encoding="utf-8")
    with pytest.raises(ValueError, match="same coordinates"):
        replace_inputs(pf, None, tmp_path / "far.csv")
    assert pf.read_text(encoding="utf-8") == text
    # a good topography (the same ground 2 m lower) is taken
    pd.DataFrame({"x": gx.ravel(), "y": gy.ravel(), "z": t.z.ravel() - 2}).to_csv(tmp_path / "t2.csv", index=False)
    replace_inputs(pf, None, tmp_path / "t2.csv")
    assert np.nanmax(load_project(pf).topo.z) == pytest.approx(np.nanmax(t.z) - 2)


def test_demo_mine_project_loads(tmp_path):
    from geomineplan.newproject import write_demo_mine

    f = write_demo_mine(tmp_path / "demo_mine")
    p = load_project(f)
    assert f.name == "project_demo_mine.yaml" and len(p.blocks) > 100_000
    assert {"au", "ag", "density", "domain"} <= set(p.blocks.columns)
    s = evaluate(p.design, p.topo, p.blocks, p.config).summary
    assert s["ore_t"] > 0
    assert write_demo_mine(tmp_path / "demo_mine") == f               # kept, not rewritten
