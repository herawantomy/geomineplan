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
