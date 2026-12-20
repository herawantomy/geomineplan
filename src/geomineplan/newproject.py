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
TOPO_SUFFIXES = (".csv", ".asc", ".dxf", ".tridb")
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
        "processing_cost": 18.0, "ga_cost": 4.0, "dilution": 0.05, "mining_recovery": 0.95,
        "truck_width": 6.0, "min_mining_width": 30.0, "ramp_grade_max": 10.0, "currency": "USD",
    }


def check_overlap(blocks: pd.DataFrame, topo: Grid, min_share: float = 0.5) -> float:
    """Share of the block columns (x, y) that the topography covers; refuse when it is below ``min_share``.

    Raises:
        ValueError: the two files are in different coordinates or areas (both extents are given).
    """
    xy = blocks[["x", "y"]].drop_duplicates()
    share = float(np.isfinite(topo.sample(xy.x.to_numpy(float), xy.y.to_numpy(float))).mean()) if len(xy) else 0.0
    if share < min_share:
        ny, nx = topo.shape
        tz = topo.z[np.isfinite(topo.z)]
        raise ValueError(
            f"the topography covers only {100 * share:.0f} % of the block model - are both in the same coordinates? "
            f"Block model x {blocks.x.min():,.0f} to {blocks.x.max():,.0f}, y {blocks.y.min():,.0f} to {blocks.y.max():,.0f}, "
            f"RL {blocks.z.min():,.0f} to {blocks.z.max():,.0f}; topography x {topo.x0:,.0f} to {topo.x0 + (nx - 1) * topo.cell:,.0f}, "
            f"y {topo.y0:,.0f} to {topo.y0 + (ny - 1) * topo.cell:,.0f}, RL {tz.min():,.0f} to {tz.max():,.0f}. "
            "Use a topography in the block model's coordinates, or leave it empty to use the top of the block model.")
    return share


def create_project(folder: str | Path, blocks_file: str | Path, topo_file: str | Path | None = None, *,
                   grade: str, unit: str = "g/t", price: float = 2300.0, recovery: float = 0.9,
                   columns: dict[str, str] | None = None, block_size: list[float] | None = None,
                   density: float | None = None, model_type: str = "full", name: str | None = None,
                   move: bool = False) -> Path:
    """Make a project folder and its YAML from a block model and (optionally) a topography.

    Args:
        folder: new project folder (created).
        blocks_file: block model, CSV (one row per block) or .DAT.
        topo_file: topography: CSV of grid points (x, y, z), ESRI ASCII grid (.asc), DXF (triangles or contours) or
            a .tridb wireframe; ``None`` builds the ground from the top of the block model (full models only).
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

    inputs: dict[str, Any] = {}
    cols = {k: v for k, v in (columns or {}).items() if v and k in STANDARD and k != v}
    if cols:
        inputs["columns"] = cols
    if block_size:
        inputs["block_size"] = [float(v) for v in block_size]
    if density:
        inputs["density"] = float(density)
    # read and check everything from the source files first, so a refused project leaves the uploads in place
    blocks = _read_blocks(Path(blocks_file), inputs)
    missing = [c for c in ("x", "y", "z", "dx", "dy", "dz", "density", grade) if c not in blocks.columns]
    if missing:
        raise ValueError(f"block model: no column for {', '.join(missing)} - pick them in the column list")
    topo = _read_topography(Path(topo_file), inputs) if topo_file is not None else None
    if topo is not None:
        check_overlap(blocks, topo)
    inputs = {"blocks": place(blocks_file, "block_model"), **inputs}
    if topo_file is not None:
        inputs["topography"] = place(topo_file, "topography")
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


DEMO_MINE = Path(__file__).parent / "demo_mine"     # the shared Demo Mine project (MineGeo / GeoMinePlan / GeoOperate)


def write_demo_mine(folder: str | Path) -> Path:
    """Write the Demo Mine project (the synthetic mine shared with MineGeo and GeoOperate: the kriged resource model
    of a made-up gold-silver lens under the demo hill) to ``folder``; returns its YAML.

    An existing project YAML is kept (it may hold saved designs). Without the packaged Demo Mine files this writes
    the small synthetic demo instead (:func:`write_demo`).
    """
    import shutil

    folder = Path(folder)
    out = folder / "project_demo_mine.yaml"
    if out.exists():
        return out
    if not (DEMO_MINE / "project_demo_mine.yaml").exists():
        return write_demo(folder)
    folder.mkdir(parents=True, exist_ok=True)
    for f in DEMO_MINE.iterdir():
        if f.is_file() and not (folder / f.name).exists():
            shutil.copyfile(f, folder / f.name)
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


def project_needs(project_file: str | Path) -> list[dict[str, Any]]:
    """Block-model columns an existing project uses: ``[{name, label, required}]`` (standard names)."""
    from .config import config_from_dict

    with open(project_file, encoding="utf-8") as fh:
        d = yaml.safe_load(fh) or {}
    cfg = config_from_dict(d.get("plan", {}))
    out = [{"name": k, "label": k, "required": True} for k in ("x", "y", "z", "dx", "dy", "dz")]
    for c in cfg.commodities:
        out.append({"name": c.column, "label": f"grade {c.column} ({c.unit})", "required": True})
    out.append({"name": cfg.density_column, "label": f"density ({cfg.density_column})", "required": True})
    out.append({"name": cfg.domain_column, "label": f"geotech domain ({cfg.domain_column})", "required": False})
    out.append({"name": "mined", "label": "mined flag (mined)", "required": False})
    seen, uniq = set(), []
    for n in out:
        if n["name"] not in seen:
            seen.add(n["name"])
            uniq.append(n)
    return uniq


def replace_inputs(project_file: str | Path, blocks_file: str | Path | None = None, topo_file: str | Path | None = None,
                   *, columns: dict[str, str] | None = None, block_size: list[float] | None = None,
                   density: float | None = None, move: bool = False) -> dict[str, Any]:
    """Put a new block model and / or topography into an existing project; design, costs and saves stay.

    The new files are copied next to the project file with a time stamp (``block_model_<time>.csv``,
    ``topography_<time>.csv``); the old files stay where they are (nothing is deleted) and the project file
    points to the new ones. When the topography changes, a separate optimiser ground (``topography_optimise``)
    is dropped, so the optimiser uses the new topography.

    Args:
        project_file: the project YAML.
        blocks_file: new block model (CSV or .DAT), or ``None`` to keep the current one.
        topo_file: new topography (grid CSV, .asc, .dxf or .tridb), or ``None`` to keep the current one.
        columns: ``{standard name: your column}`` for the new block model (see :func:`project_needs`).
        block_size: ``[dx, dy, dz]`` when the new model has no size columns.
        density: one density when the new model has no density column.
        move: move the files instead of copying them.

    Returns:
        ``{"blocks": new file or None, "topography": new file or None, "overlap": share}``.

    Raises:
        ValueError: nothing given, missing columns, or the topography does not cover the block model.
    """
    from datetime import datetime

    from .project import _read_blocks, _read_topography, _replace_section

    if blocks_file is None and topo_file is None:
        raise ValueError("choose a block model or a topography (or both)")
    pf = Path(project_file)
    folder = pf.parent
    with open(pf, encoding="utf-8") as fh:
        d = yaml.safe_load(fh) or {}
    old = dict(d.get("inputs") or {})
    new = dict(old)
    if blocks_file is not None:
        for k in ("columns", "block_size", "density"):
            new.pop(k, None)
        cols = {k: v for k, v in (columns or {}).items() if v and k != v}
        if cols:
            new["columns"] = cols
        if block_size:
            new["block_size"] = [float(v) for v in block_size]
        if density:
            new["density"] = float(density)
        blocks = _read_blocks(Path(blocks_file), new)
    else:
        blocks = _read_blocks(folder / old["blocks"], old)
    need = [n["name"] for n in project_needs(pf) if n["required"]]
    missing = [c for c in need if c not in blocks.columns]
    if missing:
        raise ValueError(f"block model: no column for {', '.join(missing)} - pick them in the column list")
    if topo_file is not None:
        new.pop("topography_name", None)
        new.pop("topography_optimise", None)
        topo = _read_topography(Path(topo_file), new)
    else:
        topo = _read_topography(folder / old["topography"], old)
    share = check_overlap(blocks, topo)

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")

    def place(src: str | Path, stem: str) -> str:
        src = Path(src)
        dst = folder / f"{stem}_{stamp}{src.suffix.lower()}"
        (shutil.move if move else shutil.copyfile)(str(src), str(dst))
        return dst.name

    out: dict[str, Any] = {"blocks": None, "topography": None, "overlap": round(share, 3)}
    if blocks_file is not None:
        new["blocks"] = out["blocks"] = place(blocks_file, "block_model")
    if topo_file is not None:
        new["topography"] = out["topography"] = place(topo_file, "topography")
    note = f"  # replaced {datetime.now():%d/%m/%Y %H:%M}; earlier: " + ", ".join(
        f"{k} {old[k]}" for k in ("blocks", "topography") if k in old and old.get(k) != new.get(k))
    order = ["topography", "topography_name", "topography_optimise", "cell", "blocks", "columns", "block_size", "density"]
    keys = [k for k in order if k in new] + [k for k in new if k not in order]
    block = ["inputs:" + note]
    for k in keys:
        block.append("  " + yaml.safe_dump({k: new[k]}, default_flow_style=True, sort_keys=False, width=200).strip()[1:-1])
    lines = pf.read_text(encoding="utf-8").splitlines()
    pf.write_text("\n".join(_replace_section(lines, "inputs", block)) + "\n", encoding="utf-8")
    return out
