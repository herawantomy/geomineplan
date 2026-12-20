"""A project = topography + block model + planning parameters + a starting design, from one YAML file.

```yaml
inputs:
  topography: topography.csv        # x, y, z grid points, .asc, .dxf (or .tridb with topography_name)
  topography_optimise: topo_5m.csv  # optional coarser grid over the whole model for the pit optimiser
  blocks: block_model.csv           # or a Micromine .DAT
  columns: {au: AU_FIN}             # optional renames {standard: yours}
  block_size: [10, 10, 5]           # optional, when the model has no dx/dy/dz columns
  density: 2.7                      # optional, when the model has no density column
plan:   {...}                       # PlanConfig keys
design: {floor: [[x, y], ...], floor_rl: 300, bench_height: 10, ...}
more_pits: [{floor: ..., floor_rl: ..., name: north}]   # optional further pits, same keys as design
landforms: [{kind: dump | stockpile, footprint: [[x, y], ...], top_rl: , ...}]   # optional, see landform.py
underground: {...}                  # optional StopeConfig keys (stope editor)
stopes: [{x: , y: , z: , strike: , dip: , length: , height: , width: , name: }]   # optional
development_settings: {...}         # optional DevConfig keys (profiles, grades, truck, standoffs)
development: [{kind: ramp | drive | shaft, ...}]   # optional
```
Relative paths are relative to the YAML file.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import yaml

from .config import PlanConfig, config_from_dict
from .design import PitDesign, Sector
from .development import DevConfig, Item, dev_config_from_dict, item_from_dict
from .grid import Grid
from .stope import Stope, StopeConfig, stope_config_from_dict, stope_from_dict


@dataclass
class Project:
    """Everything one pit check needs."""

    topo: Grid
    blocks: pd.DataFrame
    config: PlanConfig
    design: PitDesign
    name: str = "project"
    folder: Path | None = None
    underground: StopeConfig = field(default_factory=StopeConfig)
    stopes: list[Stope] = field(default_factory=list)
    dev_config: DevConfig = field(default_factory=DevConfig)
    development: list[Item] = field(default_factory=list)
    topo_opt: Grid | None = None   # optional optimiser topography (larger area, coarser cells)
    more_pits: list[PitDesign] = field(default_factory=list)   # pits 2, 3, ... (``design`` is pit 1)
    landforms: list = field(default_factory=list)   # waste dumps and stockpiles (:class:`~geomineplan.landform.Landform`)

    @property
    def pits(self) -> list[PitDesign]:
        """All pit designs: ``design`` first, then ``more_pits``."""
        return [self.design, *self.more_pits]


def design_from_dict(d: dict[str, Any], default_name: str = "design") -> PitDesign:
    """Build a :class:`PitDesign` from a mapping (YAML or JSON from the app)."""
    d = dict(d)
    sectors = [Sector(**s) for s in d.pop("sectors", []) or []]
    floor = [tuple(map(float, p)) for p in d.pop("floor")]
    d.setdefault("name", default_name)
    return PitDesign(floor=floor, sectors=sectors, **{k: (v if k == "name" else float(v)) for k, v in d.items()})


def design_to_dict(design: PitDesign) -> dict[str, Any]:
    """Mapping for YAML/JSON (floor as lists)."""
    d = asdict(design)
    d["floor"] = [[round(float(x), 3), round(float(y), 3)] for x, y in design.floor]
    return d


def _read_topography(path: Path, inputs: dict[str, Any]) -> Grid:
    from .io import mesh_to_grid, read_grid_csv, read_tridb

    if path.suffix.lower() == ".tridb":
        name = inputs.get("topography_name")
        meshes = read_tridb(path, [name] if name else None)
        mesh = next(iter(meshes.values()))
        return mesh_to_grid(mesh, float(inputs.get("cell", 5.0)), mode="max")
    if path.suffix.lower() in (".asc", ".dxf"):
        from .importsurface import topography_from_asc, topography_from_dxf

        cell = float(inputs["cell"]) if inputs.get("cell") else None
        return (topography_from_asc if path.suffix.lower() == ".asc" else topography_from_dxf)(path, cell)
    return read_grid_csv(path)


def _read_blocks(path: Path, inputs: dict[str, Any]) -> pd.DataFrame:
    from .io import read_micromine_dat

    if path.suffix.lower() == ".dat":
        df = read_micromine_dat(path)
        df = df.rename(columns={"EAST": "x", "NORTH": "y", "RL": "z", "_EAST": "dx", "_NORTH": "dy", "_RL": "dz"})
    else:
        df = pd.read_csv(path)
    cols = inputs.get("columns") or {}
    df = df.rename(columns={src: std for std, src in cols.items()})
    size = inputs.get("block_size")              # [dx, dy, dz] when the model has no size columns
    if size:
        for k, v in zip(("dx", "dy", "dz"), size, strict=False):
            if k not in df.columns:
                df[k] = float(v)
    if inputs.get("density") and "density" not in df.columns:
        df["density"] = float(inputs["density"])  # one density when the model has none
    return df


def load_project(path: str | Path) -> Project:
    """Load a project YAML (see module docstring).

    Raises:
        ValueError: missing ``inputs`` or ``design`` sections.
    """
    path = Path(path)
    with open(path, encoding="utf-8") as fh:
        d = yaml.safe_load(fh) or {}
    if "inputs" not in d or "design" not in d:
        raise ValueError(f"{path.name}: a project needs 'inputs' and 'design' sections")
    inputs = d["inputs"]
    base = path.parent
    topo = _read_topography(base / inputs["topography"], inputs)
    blocks = _read_blocks(base / inputs["blocks"], inputs)
    cfg = config_from_dict(d.get("plan", {}))
    design = design_from_dict(d["design"], path.stem)
    ug = stope_config_from_dict(d.get("underground"))
    stopes = [stope_from_dict(x) for x in d.get("stopes") or []]
    devc = dev_config_from_dict(d.get("development_settings"))
    dev = [item_from_dict(x) for x in d.get("development") or []]
    topo_opt = None
    if inputs.get("topography_optimise"):
        topo_opt = _read_topography(base / inputs["topography_optimise"], inputs)
    more = [design_from_dict(x, f"pit {k + 2}") for k, x in enumerate(d.get("more_pits") or [])]
    from .landform import landform_from_dict

    lands = [landform_from_dict(x, f"{x.get('kind', 'dump')} {k + 1}") for k, x in enumerate(d.get("landforms") or [])]
    return Project(topo, blocks, cfg, design, d.get("name", path.stem), base, ug, stopes, devc, dev, topo_opt, more,
                   lands)


def demo_project() -> Project:
    """The synthetic demo project."""
    from .synthetic import demo_blocks, demo_design, demo_topography

    cfg = PlanConfig(geotech={"default": config_from_dict({}).geotech["default"]})
    from .config import GeotechDomain

    cfg.geotech = {"default": GeotechDomain(75, 55, 50, 5), "east": GeotechDomain(70, 50, 45, 6)}
    cfg.min_mining_width = 30
    cfg.truck_width = 5
    return Project(demo_topography(), demo_blocks(), cfg, demo_design(), "demo", None)


def json_safe(v: Any) -> Any:
    """Convert numpy / pandas values to plain JSON types (NaN/inf -> None)."""
    if isinstance(v, dict):
        return {str(k): json_safe(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [json_safe(x) for x in v]
    if isinstance(v, (np.bool_, bool)):
        return bool(v)
    if isinstance(v, (np.integer,)):
        return int(v)
    if isinstance(v, (float, np.floating)):
        return float(v) if np.isfinite(v) else None
    return v


# --------------------------------------------------------------------------------------- saving the working state


def _replace_section(lines: list[str], name: str, block: list[str]) -> list[str]:
    """Replace the top-level ``name:`` section (in place) by ``block``, or append it; other lines stay."""
    start = end = None
    for k, ln in enumerate(lines):
        top = ln[:1] not in ("", " ", "\t", "#", "-")
        if start is None and top and ln.split(":")[0].strip() == name:
            start = k
        elif start is not None and top:
            end = k
            break
    if start is None:
        while lines and not lines[-1].strip():
            lines.pop()
        return lines + block
    end = len(lines) if end is None else end
    while end > start + 1 and (not lines[end - 1].strip() or lines[end - 1].lstrip().startswith("#")):
        end -= 1                                  # keep comment lines that belong to the next section
    return lines[:start] + block + lines[end:]


def _set_keys(lines: list[str], section: str, values: dict[str, Any], nested: tuple[str, ...] = ()) -> list[str]:
    """Inside a top-level section, set ``key: value`` on the first matching line (any depth), keeping comments.

    Keys with no line yet are added at the end of the section (the section is created if missing), except the
    ``nested`` ones (e.g. commodity price), which are only updated where they already are.
    """
    import re

    inside, done = False, set()
    out = []
    for ln in lines:
        top = ln[:1] not in ("", " ", "\t", "#", "-")
        if top:
            inside = ln.split(":")[0].strip() == section
        if inside and not top:
            m = re.match(r"^(\s+(?:- )?)([A-Za-z_]\w*):(\s*)([^#\n]*?)(\s*#.*)?$", ln)
            if m and m.group(2) in values and m.group(2) not in done and m.group(4).strip() and not m.group(4).strip().startswith("{"):
                v = values[m.group(2)]
                ln = f"{m.group(1)}{m.group(2)}:{m.group(3) or ' '}{v:g}{m.group(5) or ''}" if isinstance(v, float) else ln
                done.add(m.group(2))
        out.append(ln)
    missing = [k for k in values if k not in done and k not in nested]
    if not missing:
        return out
    add = [f"  {k}: {values[k]:g}" if isinstance(values[k], float) else f"  {k}: {values[k]}" for k in missing]
    start = next((i for i, ln in enumerate(out) if ln[:1] not in ("", " ", "\t", "#", "-")
                  and ln.split(":")[0].strip() == section), None)
    if start is None:
        while out and not out[-1].strip():
            out.pop()
        return out + [f"{section}:    # added by the app"] + add
    end = start + 1
    while end < len(out) and (out[end][:1] in ("", " ", "\t", "-") or not out[end].strip()):
        end += 1
    while end > start + 1 and not out[end - 1].strip():
        end -= 1
    return out[:end] + add + out[end:]


SAVES_DIR = "saves"


def saves_folder(path: str | Path) -> Path:
    """Folder that keeps every saved version of a project (next to the project file)."""
    return Path(path).parent / SAVES_DIR


def list_saves(path: str | Path) -> list[dict[str, str]]:
    """Saved versions of a project, newest first: ``[{"file", "time"}]``."""
    import datetime as _dt

    folder, stem = saves_folder(path), Path(path).stem
    out = []
    for f in folder.glob(f"{stem}_*.yaml"):
        tag = f.stem[len(stem) + 1:]
        try:
            t = _dt.datetime.strptime(tag, "%Y%m%d_%H%M%S").strftime("%d/%m/%Y %H:%M:%S")
        except ValueError:
            t = tag                                  # e.g. "original"
        out.append({"file": f.name, "time": t, "mtime": f.stat().st_mtime})
    out.sort(key=lambda r: r["mtime"], reverse=True)
    return [{"file": r["file"], "time": r["time"]} for r in out]


def read_saved(path: str | Path, file: str) -> dict[str, Any]:
    """The sections of one saved version (file name from :func:`list_saves`)."""
    f = saves_folder(path) / Path(file).name
    if not f.is_file():
        raise ValueError(f"no saved version {file!r}")
    with open(f, encoding="utf-8") as fh:
        return yaml.safe_load(fh) or {}


def save_state(path: str | Path, design: dict[str, Any] | None = None, stopes: list | None = None,
               development: list | None = None, plan: dict[str, float] | None = None,
               underground: dict[str, float] | None = None, development_settings: dict[str, Any] | None = None,
               more_pits: list | None = None, landforms: list | None = None) -> Path:
    """Write the app's working state into a project YAML, and keep a timestamped copy of it.

    ``design`` (pit 1), ``more_pits`` (pits 2, 3, ...; an empty list removes the section), ``landforms`` (dumps
    and stockpiles; an empty list removes the section), ``stopes`` and
    ``development`` replace their whole sections (in place); ``plan``,
    ``underground`` and ``development_settings`` values replace single keys so comments stay (missing keys are
    added). Every save is also kept as ``saves/<name>_YYYYMMDD_HHMMSS.yaml`` next to the project, and the file as it
    was before the first save as ``saves/<name>_original.yaml``, so any version can be loaded again.

    Returns:
        The timestamped copy.
    """
    import datetime as _dt

    path = Path(path)
    raw = path.read_bytes()
    folder = saves_folder(path)
    folder.mkdir(exist_ok=True)
    original = folder / f"{path.stem}_original.yaml"
    if not original.exists():
        original.write_bytes(raw)
    eol = "\r\n" if b"\r\n" in raw else "\n"
    text = raw.decode("utf-8")
    lines = text.splitlines()

    def dump(name: str, value: Any, note: str) -> list[str]:
        body = yaml.safe_dump({name: value}, sort_keys=False, default_flow_style=None, width=140).rstrip().splitlines()
        return [f"{body[0]}    # {note}"] + body[1:]

    if design is not None:
        lines = _replace_section(lines, "design", dump("design", design, "saved from the app"))
    if more_pits is not None:
        if more_pits:
            lines = _replace_section(lines, "more_pits", dump("more_pits", more_pits, "pits 2, 3, ... saved from the app"))
        else:
            lines = _replace_section(lines, "more_pits", [])
    if landforms is not None:
        block = dump("landforms", landforms, "dumps and stockpiles saved from the app") if landforms else []
        lines = _replace_section(lines, "landforms", block)
    if stopes is not None:
        lines = _replace_section(lines, "stopes", dump("stopes", stopes, "saved from the app"))
    if development is not None:
        lines = _replace_section(lines, "development", dump("development", development, "saved from the app"))
    if plan:
        lines = _set_keys(lines, "plan", {k: float(v) for k, v in plan.items()}, nested=("price", "recovery"))
    if underground:
        lines = _set_keys(lines, "underground", {k: float(v) for k, v in underground.items()})
    if development_settings:
        flat = {k: float(v) for k, v in development_settings.items() if isinstance(v, (int, float))}
        lines = _set_keys(lines, "development_settings", flat)
        profs = development_settings.get("profiles") or {}
        out = []
        for ln in lines:
            s = ln.strip()
            name = s.split(":")[0]
            if ln.startswith("    ") and name in profs and s[len(name) + 1:].strip().startswith("{"):
                p = profs[name]
                ln = (f"    {name}: {{width: {p['width']:g}, wall_height: {p['wall_height']:g}, "
                      f"arch_rise: {p['arch_rise']:g}, cost_per_m: {p['cost_per_m']:g}}}")
            if name in profs and ln.startswith("    ") and s[len(name) + 1:].strip().startswith("{"):
                profs = {k: v for k, v in profs.items() if k != name}
            out.append(ln)
        lines = out
        if profs:                                   # profiles not in the file yet
            at = next((i for i, ln in enumerate(lines) if ln.strip() == "profiles:"), None)
            add = [f"    {k}: {{width: {p['width']:g}, wall_height: {p['wall_height']:g}, arch_rise: {p['arch_rise']:g}, "
                   f"cost_per_m: {p['cost_per_m']:g}}}" for k, p in profs.items()]
            if at is None:
                lines = _set_keys(lines, "development_settings", {})
                st = next(i for i, ln in enumerate(lines) if ln.split(":")[0].strip() == "development_settings")
                end = st + 1
                while end < len(lines) and (lines[end][:1] in ("", " ", "\t", "-") or not lines[end].strip()):
                    end += 1
                lines = lines[:end] + ["  profiles:"] + add + lines[end:]
            else:
                lines = lines[:at + 1] + add + lines[at + 1:]
    data = (eol.join(lines) + eol).encode("utf-8")
    path.write_bytes(data)
    stamp = folder / f"{path.stem}_{_dt.datetime.now():%Y%m%d_%H%M%S}.yaml"
    stamp.write_bytes(data)
    return stamp
