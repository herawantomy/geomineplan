"""Make a project folder from a block-model file and a topography file (or from the synthetic demo).

The folder gets copies of the files and a ``project_<name>.yaml`` with the column names, default planning
parameters and a starting pit over the ore, so it opens in the app (``geomineplan app <yaml>``) and every
setting can be edited and saved from there.

```python
from geomineplan.newproject import inspect_blocks, create_project
info = inspect_blocks("bm.csv")                 # columns, guessed mapping, extents
create_project("Input/PIT1", "bm.csv", "topo.csv", grade="AU", unit="g/t", price=2300)
```
"""

from __future__ import annotations

import re
import shutil
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import yaml

from .design import PitDesign
from .grid import Grid

BLOCK_SUFFIXES = (".csv", ".dat")
TOPO_SUFFIXES = (".csv", ".tridb")
STANDARD = ("x", "y", "z", "dx", "dy", "dz", "density", "domain")
_GUESS = {
    "x": ("x", "east", "easting", "xc", "xcentre", "xcenter", "x_centre", "mid_x", "xmid"),
    "y": ("y", "north", "northing", "yc", "ycentre", "ycenter", "y_centre", "mid_y", "ymid"),
    "z": ("z", "rl", "elev", "elevation", "zc", "zcentre", "zcenter", "z_centre", "mid_z", "zmid"),
    "dx": ("dx", "_east", "xinc", "x_size", "xsize", "size_x", "xdim", "_x"),
    "dy": ("dy", "_north", "yinc", "y_size", "ysize", "size_y", "ydim", "_y"),
    "dz": ("dz", "_rl", "zinc", "z_size", "zsize", "size_z", "zdim", "_z"),
    "density": ("density", "dens", "sg", "bd", "bulk_density", "density_t_m3"),
    "domain": ("domain", "geotech", "geotech_domain", "zone", "rocktype", "rock", "lith"),
}
_GRADE_HINT = re.compile(r"^(au|ag|cu|zn|pb|ni|co|mo|fe|sn|w|u3o8|li2o|cueq|aueq)([_ ]?(ppm|ppb|pct|gt|g_t|fin|ok|id|est|cut))*$", re.I)


def safe_name(name: str) -> str:
    """A project / file name made of letters, digits, ``-`` and ``_`` only."""
    s = re.sub(r"[^A-Za-z0-9_-]+", "_", str(name).strip()).strip("_")
    return s or "project"


def read_block_table(path: str | Path, nrows: int | None = None) -> pd.DataFrame:
    """Read a block model as a table (CSV, or a Micromine-style .DAT), with its own column names."""
    path = Path(path)
    if path.suffix.lower() == ".dat":
        from .io import read_micromine_dat

        df = read_micromine_dat(path)
        return df.rename(columns={"EAST": "x", "NORTH": "y", "RL": "z", "_EAST": "dx", "_NORTH": "dy", "_RL": "dz"})
    return pd.read_csv(path, nrows=nrows)


def inspect_blocks(path: str | Path) -> dict[str, Any]:
    """Columns of a block-model file with a guessed mapping to the standard names and the likely grade columns."""
    df = read_block_table(path)
    cols = [str(c) for c in df.columns]
    low = {c.lower().strip(): c for c in cols}
    guess = {}
    for std, names in _GUESS.items():
        guess[std] = next((low[n] for n in names if n in low), None)
    numeric = [c for c in cols if pd.api.types.is_numeric_dtype(df[c])]
    used = set(v for v in guess.values() if v)
    grades = [c for c in numeric if c not in used and _GRADE_HINT.match(c.strip())]
    grades += [c for c in numeric if c not in used and c not in grades]
    sizes = {}
    for k in ("dx", "dy", "dz"):
        c = guess[k]
        if c is None:
            axis = guess[k[1]]
            if axis is not None:
                u = np.unique(np.round(df[axis].to_numpy(float), 3))
                step = np.diff(u)
                sizes[k] = float(np.round(step[step > 1e-6].min(), 3)) if (step > 1e-6).any() else 10.0
        else:
            sizes[k] = float(np.nanmedian(df[c].to_numpy(float)))
    ext = {}
    for k in ("x", "y", "z"):
        c = guess[k]
        if c is not None:
            v = df[c].to_numpy(float)
            ext[k] = [float(np.nanmin(v)), float(np.nanmax(v))]
    unit = "%" if grades and re.match(r"^(cu|zn|pb|ni|fe|cueq)", grades[0], re.I) else "g/t"
    return {"rows": int(len(df)), "columns": cols, "numeric": numeric, "guess": guess, "grades": grades,
            "block_size": sizes, "extent": ext, "unit": unit}


def topo_from_blocks(blocks: pd.DataFrame, pad: float = 0.3) -> Grid:
    """A ground surface from the top of a *full* block model (every block, ore and waste), padded around it.

    Only a stand-in when no topography file is given: the top of an ore-only model is not the ground.
    """
    from scipy.ndimage import distance_transform_edt

    cell = float(np.nanmin(blocks["dx"]))
    top = blocks["z"].to_numpy(float) + blocks["dz"].to_numpy(float) / 2
    xr, yr = (blocks.x.min(), blocks.x.max()), (blocks.y.min(), blocks.y.max())
    px, py = (xr[1] - xr[0]) * pad + cell, (yr[1] - yr[0]) * pad + cell
    x0, y0 = xr[0] - px, yr[0] - py
    nx = int(np.ceil((xr[1] + px - x0) / cell)) + 1
    ny = int(np.ceil((yr[1] + py - y0) / cell)) + 1
    z = np.full((ny, nx), -np.inf)
    i = np.clip(np.round((blocks.x.to_numpy(float) - x0) / cell).astype(int), 0, nx - 1)
    j = np.clip(np.round((blocks.y.to_numpy(float) - y0) / cell).astype(int), 0, ny - 1)
    np.maximum.at(z, (j, i), top)
    miss = ~np.isfinite(z)
    if miss.all():
        raise ValueError("the block model has no blocks")
    _, (jj, ii) = distance_transform_edt(miss, return_indices=True)
    return Grid(float(x0), float(y0), cell, z[jj, ii])


def auto_design(blocks: pd.DataFrame, topo: Grid, cfg, name: str = "start") -> PitDesign:
    """A simple starting pit: an 8-sided floor around the paying blocks, some benches below the ground.

    Only a start for dragging or for the optimiser; it is not an optimised pit.
    """
    from .evaluate import revenue_per_tonne

    rev = pd.Series(np.asarray(revenue_per_tonne(blocks, cfg), float), index=blocks.index)
    ore = blocks[rev > cfg.ore_cost()]
    if len(ore) < 5:
        ore = blocks.loc[rev.nlargest(max(5, len(blocks) // 50)).index]
    w = (rev.loc[ore.index] - cfg.ore_cost()).clip(lower=0).to_numpy() + 1e-9
    cx, cy = np.average(ore.x, weights=w), np.average(ore.y, weights=w)
    ground = np.nanmedian(topo.sample(ore.x.to_numpy(float), ore.y.to_numpy(float)))
    if not np.isfinite(ground):
        ground = float(np.nanmax(topo.z))
    bench = 10.0
    z_hi = float(np.quantile(ore.z, 0.9))
    z_lo = float(np.quantile(ore.z, 0.3))
    floor_rl = max(z_lo, min(z_hi, ground - 6 * bench))
    floor_rl = float(np.round(floor_rl / 5) * 5)
    near = ore[np.abs(ore.z - floor_rl) < 3 * bench]
    near = near if len(near) >= 5 else ore
    xy = np.c_[near.x - cx, near.y - cy]
    cov = np.cov(xy.T) if len(xy) > 2 else np.eye(2) * 100
    val, vec = np.linalg.eigh(cov)
    half = np.maximum(1.6 * np.sqrt(np.maximum(val, 0)), max(cfg.min_mining_width, 20) / 2 + 5)
    ang = np.radians(np.arange(0, 360, 45) + 22.5)
    pts = (np.c_[np.cos(ang) * half[0], np.sin(ang) * half[1]] @ vec.T) + [cx, cy]
    floor = [(float(np.round(x, 1)), float(np.round(y, 1))) for x, y in pts]
    return PitDesign(floor=floor, floor_rl=floor_rl, bench_height=bench, batter=65.0, berm=6.0, ramp_width=20.0,
                     ramp_grade=10.0, name=name)


def _plan_dict(grade: str, unit: str, price: float, recovery: float, model_type: str) -> dict[str, Any]:
    return {
        "block_model_type": model_type,
        "commodities": [{"column": grade, "unit": unit, "price": float(price), "recovery": float(recovery),
                         "selling_cost": 0.02}],
        "geotech": {"default": {"batter_max": 75, "ira_max": 55, "overall_max": 50, "berm_min": 6}},
        "mining_cost_ore": 3.0, "mining_cost_waste": 2.5, "mining_cost_per_bench": 0.03,
        "processing_cost": 18.0, "ga_cost": 4.0, "royalty": 0.0, "other_cost_ore": 0.0, "fixed_cost": 0.0,
        "dilution": 0.05, "mining_recovery": 0.95,
        "truck_width": 6.0, "min_mining_width": 30.0, "ramp_grade_max": 10.0, "currency": "USD",
    }


def create_project(folder: str | Path, blocks_file: str | Path, topo_file: str | Path | None = None, *,
                   grade: str, unit: str = "g/t", price: float = 2300.0, recovery: float = 0.9,
                   columns: dict[str, str] | None = None, block_size: list[float] | None = None,
                   density: float | None = None, model_type: str = "full", name: str | None = None,
                   move: bool = False) -> Path:
    """Make a project folder and its YAML from a block model and (optionally) a topography.

    Args:
        folder: new project folder (created).
        blocks_file: block model, CSV (one row per block) or .DAT.
        topo_file: topography, CSV of grid points (x, y, z) or a .tridb wireframe; ``None`` builds the ground from
            the top of the block model (full models only).
        grade: block-model column with the paid grade.
        unit: ``"g/t"`` (price per troy ounce) or ``"%"`` (price per tonne of metal).
        price, recovery: of the paid element.
        columns: ``{standard: yours}`` for x, y, z, dx, dy, dz, density, domain where the names differ.
        block_size: ``[dx, dy, dz]`` when the model has no size columns.
        density: one density (t/m3) when the model has no density column.
        model_type: ``"full"`` or ``"ore_only"``.
        name: project name (default: the folder name).
        move: move the files into the folder instead of copying them.

    Returns:
        The project YAML.
    """
    from .config import config_from_dict
    from .project import _read_blocks, _read_topography, design_to_dict

    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    name = safe_name(name or folder.name)
    if unit not in ("g/t", "%"):
        raise ValueError("unit must be 'g/t' or '%'")
    if model_type not in ("full", "ore_only"):
        raise ValueError("model_type must be 'full' or 'ore_only'")
    if topo_file is None and model_type == "ore_only":
        raise ValueError("an ore-only block model needs a topography file")

    def place(src: str | Path, stem: str) -> str:
        src = Path(src)
        dst = folder / f"{stem}{src.suffix.lower()}"
        if src.resolve() != dst.resolve():
            (shutil.move if move else shutil.copyfile)(str(src), str(dst))
        return dst.name

    inputs: dict[str, Any] = {"blocks": place(blocks_file, "block_model")}
    cols = {k: v for k, v in (columns or {}).items() if v and k in STANDARD and k != v}
    if cols:
        inputs["columns"] = cols
    if block_size:
        inputs["block_size"] = [float(v) for v in block_size]
    if density:
        inputs["density"] = float(density)
    blocks = _read_blocks(folder / inputs["blocks"], inputs)
    missing = [c for c in ("x", "y", "z", "dx", "dy", "dz", "density", grade) if c not in blocks.columns]
    if missing:
        raise ValueError(f"block model: no column for {', '.join(missing)} - pick them in the column list")
    if topo_file is not None:
        inputs["topography"] = place(topo_file, "topography")
        topo = _read_topography(folder / inputs["topography"], inputs)
    else:
        topo = topo_from_blocks(blocks)
        pts = pd.DataFrame({"x": topo.mesh()[0].ravel(), "y": topo.mesh()[1].ravel(), "z": topo.z.ravel()})
        pts.round(3).to_csv(folder / "topography.csv", index=False)
        inputs["topography"] = "topography.csv"
    plan = _plan_dict(grade, unit, price, recovery, model_type)
    if "domain" not in blocks.columns:
        plan["domain_column"] = "domain"
    cfg = config_from_dict(plan)
    design = auto_design(blocks, topo, cfg, name)
    doc = {"name": name, "inputs": inputs, "plan": plan, "design": design_to_dict(design)}
    out = folder / f"project_{name}.yaml"
    head = (f"# GeoMinePlan project '{name}'. Costs, prices and slope limits are placeholders - set your own.\n"
            "# The design is a rough start over the ore: drag it in the app or run the optimiser.\n")
    out.write_text(head + yaml.safe_dump(doc, sort_keys=False, default_flow_style=None, width=120), encoding="utf-8")
    return out


def write_demo(folder: str | Path) -> Path:
    """Write the synthetic demo as a project folder (block model CSV, topography CSV, YAML); returns the YAML.

    An existing demo YAML is kept (it may hold saved designs); the data files are rewritten only if missing.
    """
    from .project import demo_project, design_to_dict

    folder = Path(folder)
    out = folder / "project_demo.yaml"
    if out.exists():
        return out
    folder.mkdir(parents=True, exist_ok=True)
    p = demo_project()
    if not (folder / "block_model.csv").exists():
        p.blocks.round(4).to_csv(folder / "block_model.csv", index=False)
    if not (folder / "topography.csv").exists():
        gx, gy = p.topo.mesh()
        pd.DataFrame({"x": gx.ravel(), "y": gy.ravel(), "z": p.topo.z.ravel()}).round(3).to_csv(
            folder / "topography.csv", index=False)
    cfg = p.config
    plan = {
        "geotech": {k: dict(vars(v)) for k, v in cfg.geotech.items()},
        "commodities": [dict(vars(c)) for c in cfg.commodities],
        **{k: getattr(cfg, k) for k in ("mining_cost_ore", "mining_cost_waste", "mining_cost_per_bench",
                                        "processing_cost", "ga_cost", "dilution", "mining_recovery", "truck_width",
                                        "min_mining_width", "ramp_grade_max", "currency")},
    }
    doc = {"name": "demo", "inputs": {"topography": "topography.csv", "blocks": "block_model.csv"},
           "plan": plan, "design": design_to_dict(p.design)}
    head = "# GeoMinePlan synthetic demo: a made-up hill with a dipping gold lens. All numbers are made up.\n"
    out.write_text(head + yaml.safe_dump(doc, sort_keys=False, default_flow_style=None, width=120), encoding="utf-8")
    return out


def list_projects(root: str | Path) -> list[dict[str, str]]:
    """Project YAMLs one level below ``root`` (``root/<folder>/project_*.yaml`` or any YAML with inputs+design)."""
    root = Path(root)
    out = []
    if not root.is_dir():
        return out
    for f in sorted(root.glob("*/*.yaml")):
        if f.parent.name == "saves":
            continue
        try:
            with open(f, encoding="utf-8") as fh:
                d = yaml.safe_load(fh) or {}
        except (OSError, yaml.YAMLError):
            continue
        if isinstance(d, dict) and "inputs" in d and "design" in d:
            out.append({"file": str(f.relative_to(root)).replace("\\", "/"), "name": str(d.get("name", f.stem))})
    return out
