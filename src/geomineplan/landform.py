"""Waste dumps and stockpiles: landforms built up on the ground from a drawn toe outline.

A landform is a footprint polygon (the toe line), lifts of ``lift_height`` with faces at ``slope`` (the angle of
repose) and berms of ``berm`` between lifts, cut flat at ``top_rl``. Every face starts from the ground at the
nearest point of the toe line, so the landform follows sloping ground. Its volume is loose (dumped) material;
``capacity_t = volume / swell * density`` gives the in-situ tonnes of waste (or ore) it holds, to compare with the
pit waste.

```yaml
landforms:
  - {name: north dump, kind: dump, footprint: [[x, y], ...], top_rl: 1850, lift_height: 20, slope: 37, berm: 15,
     swell: 1.3, density: 2.7}
  - {name: ROM pad, kind: stockpile, footprint: [...], top_rl: 1795, lift_height: 10, slope: 37, berm: 0}
```
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

from .grid import Grid

KINDS = ("dump", "stockpile")
DEFAULTS: dict[str, dict[str, float]] = {
    "dump": {"lift_height": 20.0, "slope": 37.0, "berm": 15.0, "swell": 1.3},
    "stockpile": {"lift_height": 10.0, "slope": 37.0, "berm": 0.0, "swell": 1.2},
}
MAX_CELLS = 250_000        # landforms larger than this many ground cells are built on every 2nd, 3rd ... cell


@dataclass
class Landform:
    """A waste dump or stockpile.

    Attributes:
        footprint: toe outline ``[[x, y], ...]`` (m), at least 3 corners.
        kind: ``dump`` or ``stockpile``.
        name: label.
        top_rl: elevation of the flat top (m); ``None`` = as high as the slopes allow.
        lift_height: height of one lift (m).
        slope: face angle of every lift (degrees, angle of repose about 37).
        berm: berm width between lifts (m); 0 = one continuous face.
        swell: loose / in-situ volume (1.3 = 30 % swell).
        density: in-situ density of the material (t/m3).
    """

    footprint: list[list[float]]
    kind: str = "dump"
    name: str = "dump 1"
    top_rl: float | None = None
    lift_height: float = 20.0
    slope: float = 37.0
    berm: float = 15.0
    swell: float = 1.3
    density: float = 2.7

    def __post_init__(self) -> None:
        if self.kind not in KINDS:
            raise ValueError(f"landform kind must be one of {KINDS}, not {self.kind!r}")
        if len(self.footprint) < 3:
            raise ValueError(f"{self.name}: a footprint needs at least 3 corners")
        if not 5 <= self.slope < 89:
            raise ValueError(f"{self.name}: slope must be between 5 and 89 degrees")
        if self.lift_height <= 0 or self.swell <= 0 or self.density <= 0 or self.berm < 0:
            raise ValueError(f"{self.name}: lift height, swell and density must be > 0, berm >= 0")

    @property
    def overall_slope(self) -> float:
        """Overall angle from toe to crest (degrees)."""
        run = self.lift_height / np.tan(np.radians(self.slope)) + self.berm
        return float(np.degrees(np.arctan(self.lift_height / run)))


def landform_from_dict(d: dict[str, Any], default_name: str = "dump 1") -> Landform:
    kind = d.get("kind", "dump")
    base = {**DEFAULTS.get(kind, DEFAULTS["dump"])}
    keys = {"lift_height", "slope", "berm", "swell", "density", "top_rl"}
    base.update({k: (None if d[k] is None else float(d[k])) for k in keys if k in d})
    return Landform(footprint=[[float(p[0]), float(p[1])] for p in d["footprint"]], kind=kind,
                    name=str(d.get("name") or default_name), **base)


def landform_to_dict(lf: Landform) -> dict[str, Any]:
    d = asdict(lf)
    d["footprint"] = [[round(float(x), 2), round(float(y), 2)] for x, y in lf.footprint]
    return d


@dataclass
class Built:
    """A landform built on the ground: surface on a window of the ground grid.

    ``z`` and ``ground`` cover rows ``j0, j0+step, ...`` and columns ``i0, i0+step, ...`` of the ground grid;
    ``z`` is NaN outside the landform.
    """

    landform: Landform
    j0: int
    i0: int
    step: int
    z: np.ndarray
    ground: np.ndarray
    info: dict[str, Any] = field(default_factory=dict)

    def window(self, ground: Grid) -> Grid:
        """The landform surface as a :class:`Grid` (NaN outside)."""
        c = ground.cell * self.step
        return Grid(ground.x0 + ground.cell * self.i0, ground.y0 + ground.cell * self.j0, c, self.z)


def _window(lf: Landform, ground: Grid):
    import shapely

    poly = shapely.make_valid(shapely.Polygon(lf.footprint))
    if poly.is_empty or poly.area <= 0:
        raise ValueError(f"{lf.name}: the footprint has no area")
    xmin, ymin, xmax, ymax = poly.bounds
    c = ground.cell
    ny, nx = ground.shape
    i0, i1 = max(0, int(np.floor((xmin - ground.x0) / c)) - 1), min(nx, int(np.ceil((xmax - ground.x0) / c)) + 2)
    j0, j1 = max(0, int(np.floor((ymin - ground.y0) / c)) - 1), min(ny, int(np.ceil((ymax - ground.y0) / c)) + 2)
    if i1 <= i0 or j1 <= j0:
        raise ValueError(f"{lf.name}: the footprint is outside the topography")
    step = max(1, int(np.ceil(np.sqrt((i1 - i0) * (j1 - j0) / MAX_CELLS))))
    return poly, j0, j1, i0, i1, step


_PREP: dict = {}
_ENV: dict = {}


def _prepare(lf: Landform, ground: Grid) -> dict[str, Any]:
    """Window, inside mask and lowest toe (cached: they depend only on the footprint and the ground)."""
    import shapely

    poly, j0, j1, i0, i1, step = _window(lf, ground)
    g = ground.z[j0:j1:step, i0:i1:step]
    key = (tuple(map(tuple, lf.footprint)), ground.x0, ground.y0, ground.cell, ground.shape, hash(g.tobytes()))
    if key in _PREP:
        return _PREP[key]
    from scipy import ndimage

    xs = ground.x0 + ground.cell * np.arange(i0, i1, step)
    ys = ground.y0 + ground.cell * np.arange(j0, j1, step)
    gx, gy = np.meshgrid(xs, ys)
    inpoly = shapely.contains_xy(poly, gx, gy)
    inside = inpoly & np.isfinite(g)
    if not inside.any():
        raise ValueError(f"{lf.name}: no topography under the footprint")
    ring = ndimage.binary_dilation(inpoly, np.ones((3, 3), bool)) & ~inpoly & np.isfinite(g)
    edge = bool((inpoly & ~np.isfinite(g)).any()) or bool(
        (inpoly[0].any() and j0 == 0) or (inpoly[-1].any() and j1 >= ground.shape[0])
        or (inpoly[:, 0].any() and i0 == 0) or (inpoly[:, -1].any() and i1 >= ground.shape[1]))
    prep = {"key": key, "poly": poly, "j0": j0, "i0": i0, "step": step, "g": g, "inside": inside,
            "toe_rl": float(g[ring].min()) if ring.any() else float(np.nanmin(g[inside])), "edge": edge}
    if len(_PREP) > 16:
        _PREP.clear()
    _PREP[key] = prep
    return prep


def _envelope(pr: dict[str, Any], tan_overall: float, cell: float, smooth_m: float = 0.0) -> np.ndarray:
    """Highest surface rising from the toe line at the overall slope that never goes below the ground.

    Spread inward from the toe cells with a cone (grey erosion), always taking the ground where it is higher: a
    hill or ridge inside the footprint starts the slope again from its own height, so the dump drapes over it.
    """
    from scipy import ndimage

    k = (pr["key"], round(tan_overall, 6), round(smooth_m, 2))
    if k in _ENV:
        return _ENV[k]
    g, inside = pr["g"], pr["inside"]
    big = 1e9
    gg = np.where(np.isfinite(g), g, big)          # holes in the ground: no support
    r = 3
    yy, xx = np.mgrid[-r:r + 1, -r:r + 1]
    cone = -tan_overall * cell * np.hypot(yy, xx)
    s = np.where(inside, big, gg)
    for _ in range(4000):
        n = ndimage.grey_erosion(s, structure=cone, mode="nearest")
        n = np.where(inside, np.maximum(n, gg), gg)
        if np.allclose(n, s, rtol=0, atol=0.01):
            s = n
            break
        s = n
    if smooth_m > cell:       # smooth the crest lines so berms run straight instead of following every gully
        sm = ndimage.gaussian_filter(np.where(s >= big / 2, np.nanmax(np.where(s < big / 2, s, np.nan)), s),
                                     smooth_m / cell)
        s = np.where(inside, np.maximum(np.minimum(sm, s + 5), gg), s)
    if len(_ENV) > 16:
        _ENV.clear()
    _ENV[k] = s
    return s


def benches(env: np.ndarray, lf: Landform, base: float) -> np.ndarray:
    """Cut a smooth overall-slope surface into lifts: berms at the absolute levels ``base + k * lift_height`` and
    faces at the face angle (the crest lines follow the contours of ``env``)."""
    t = np.tan(np.radians(lf.slope))
    H = lf.lift_height
    run = H / t + lf.berm
    fb = lf.berm / run                             # share of each lift's width that is berm
    k = np.floor((env - base) / H)
    lo = base + k * H
    u = (env - lo) / H
    return lo + H * np.clip((u - fb) / (1 - fb), 0, 1)


def build(lf: Landform, ground: Grid, topo: Grid | None = None) -> Built:
    """Build a landform on ``ground`` (the topography, or the topography with the pits cut out for backfill).

    The dump rises from the drawn toe line at its overall slope (lifts plus berms), draping over any ground that
    is higher; it is then cut into lifts with every berm at an absolute level ``top_rl - k * lift_height``
    (horizontal all round, crests parallel to the toe where the ground allows) and a flat top at ``top_rl``.
    It is never below the ground.

    Args:
        lf: the landform.
        ground: surface it stands on.
        topo: original topography, to report the part that stands in a pit (backfill); default ``ground``.

    Returns:
        :class:`Built` with ``info``: volume_m3, capacity_t, footprint_ha, top_ha, height_m, toe_rl, crest_rl,
        top_rl, overall_slope, backfill_m3, edge (True when the landform reaches the edge of the topography or a
        hole in it), step (grid step used).
    """
    pr = _prepare(lf, ground)
    g, inside, step, j0, i0 = pr["g"], pr["inside"], pr["step"], pr["j0"], pr["i0"]
    run = lf.lift_height / np.tan(np.radians(lf.slope)) + lf.berm
    env = _envelope(pr, float(np.tan(np.radians(lf.overall_slope))), ground.cell * step,
                    0.5 * run if lf.berm > 0 else 0.0)      # half a lift width; none for a single-face pile
    base = lf.top_rl if lf.top_rl is not None else pr["toe_rl"]
    surf = benches(env, lf, base)
    if lf.top_rl is not None:
        surf = np.minimum(surf, lf.top_rl)
    z = np.full(g.shape, np.nan)
    z[inside] = np.maximum(surf[inside], g[inside])
    thick = np.where(inside, z - g, 0.0)
    thick = np.where(np.isfinite(thick), np.maximum(thick, 0), 0)
    area = (ground.cell * step) ** 2
    vol = float(thick.sum() * area)
    backfill = 0.0
    if topo is not None and topo is not ground:
        t = topo.z[j0:j0 + g.shape[0] * step:step, i0:i0 + g.shape[1] * step:step]
        below = np.where(inside & np.isfinite(t), np.clip(np.minimum(z, t) - g, 0, None), 0)
        backfill = float(np.nansum(below) * area)
    on = thick > 0.05
    crest = float(np.nanmax(z[on])) if on.any() else float("nan")
    flat = on & (np.abs(z - (lf.top_rl if lf.top_rl is not None else crest)) < 0.05)
    poly = pr["poly"]
    info: dict[str, Any] = {
        "name": lf.name, "kind": lf.kind, "footprint_ha": poly.area / 1e4, "step": step,
        "overall_slope": lf.overall_slope,
        "volume_m3": vol, "capacity_t": vol / lf.swell * lf.density, "top_ha": float(flat.sum() * area / 1e4),
        "height_m": float(np.nanmax(thick)), "toe_rl": pr["toe_rl"], "crest_rl": crest,
        "top_rl": lf.top_rl, "backfill_m3": backfill, "edge": pr["edge"],
        "centre": [float(poly.centroid.x), float(poly.centroid.y)],
        "mid_rl": float(pr["toe_rl"] + np.nanmax(thick) / 2),
    }
    return Built(lf, j0, i0, step, z, g, info)


def max_top(lf: Landform, ground: Grid) -> float:
    """Highest top RL the slopes allow (the crest when ``top_rl`` is not set)."""
    from dataclasses import replace

    return build(replace(lf, top_rl=None), ground).info["crest_rl"]


def fit_top_rl(lf: Landform, ground: Grid, target_t: float, topo: Grid | None = None) -> tuple[float, bool]:
    """Top RL at which the landform holds ``target_t`` tonnes (in-situ).

    Returns:
        ``(top_rl, fits)``; ``fits`` is False when even the highest landform the slopes allow holds less (the top
        RL is then that highest one).
    """
    from dataclasses import replace

    hi = max_top(lf, ground)
    full = build(replace(lf, top_rl=None), ground, topo).info["capacity_t"]
    if full <= target_t:
        return round(hi, 1), False
    lo = build(replace(lf, top_rl=None), ground).info["toe_rl"]
    for _ in range(12):
        mid = (lo + hi) / 2
        if build(replace(lf, top_rl=mid), ground, topo).info["capacity_t"] < target_t:
            lo = mid
        else:
            hi = mid
        if hi - lo < 0.2:
            break
    return round(hi + 0.05, 1), True


def haul(pit_xy: tuple[float, float], pit_floor_rl: float, built: Built, ramp_grade_pct: float) -> dict[str, float]:
    """Rough haul from a pit to a landform: straight line between the centres plus the lift from the pit floor to
    half the landform height, climbed on a ramp of ``ramp_grade_pct`` (road = straight line + ramp length)."""
    cx, cy = built.info["centre"]
    flat = float(np.hypot(cx - pit_xy[0], cy - pit_xy[1]))
    lift = max(0.0, built.info["mid_rl"] - pit_floor_rl)
    return {"straight_m": flat, "lift_m": lift, "road_m": flat + lift / max(ramp_grade_pct, 1) * 100}


def mesh(built: Built, ground: Grid) -> tuple[np.ndarray, np.ndarray]:
    """Triangle mesh of the landform surface (every grid square that touches it; edges on the ground)."""
    z = np.where(np.isfinite(built.z), built.z, built.ground)
    on = np.isfinite(built.z) & (built.z > built.ground + 0.05)
    quad = on[:-1, :-1] | on[:-1, 1:] | on[1:, 1:] | on[1:, :-1]
    fin = np.isfinite(z)
    quad &= fin[:-1, :-1] & fin[:-1, 1:] & fin[1:, 1:] & fin[1:, :-1]
    used = np.zeros(z.shape, bool)
    jj, ii = np.nonzero(quad)
    for dj, di in ((0, 0), (0, 1), (1, 1), (1, 0)):
        used[jj + dj, ii + di] = True
    vid = -np.ones(z.shape, np.int64)
    vid[used] = np.arange(used.sum())
    w = built.window(ground)
    gx, gy = w.mesh()
    verts = np.column_stack([gx[used], gy[used], z[used]])
    a, b, c, d = vid[jj, ii], vid[jj, ii + 1], vid[jj + 1, ii + 1], vid[jj + 1, ii]
    return verts, np.vstack([np.column_stack([a, b, c]), np.column_stack([a, c, d])])


def export_landforms(builts: list[Built], ground: Grid, folder: str | Path, stem: str) -> list[Path]:
    """Write every landform as DXF (3DFACE) and one ``.tridb`` with all of them, plus a summary CSV."""
    import pandas as pd

    from .io import write_tridb
    from .optimize import write_mesh_dxf

    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    out, meshes = [], []
    for b in builts:
        v, t = mesh(b, ground)
        if not len(t):
            continue
        safe = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in b.landform.name)
        out.append(write_mesh_dxf(v, t, folder / f"{stem}_{safe}.dxf", layer=b.landform.kind.upper()))
        i = b.info
        meshes.append((f"{b.landform.kind} {b.landform.name}", v, t,
                       {"kind": b.landform.kind, "volume_m3": f"{i['volume_m3']:.0f}",
                        "capacity_t": f"{i['capacity_t']:.0f}", "crest_rl": f"{i['crest_rl']:.1f}"}))
    if meshes:
        out.append(write_tridb(folder / f"{stem}_landforms.tridb", meshes, code=stem[:60]))
    rows = [{k: v for k, v in b.info.items() if k != "centre"} for b in builts]
    p = folder / f"{stem}_landforms.csv"
    pd.DataFrame(rows).to_csv(p, index=False, float_format="%.2f")
    out.append(p)
    return out
