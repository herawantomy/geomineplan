"""Pit design that follows an optimiser shell: benches, berms, a ramp in every pit and a minimum mining width.

A pit designer works bench by bench: at each bench floor the pit outline follows the shell at that level, the bench
above must hold the one below plus a face and a berm, the bottom is made wide enough for the fleet, and a road runs
down the walls. This module does the same on a grid, for any number of pits (separate parts of the shell, which
may join higher up):

1. **Target outline per bench.** Bench floors are ``bench_height`` apart from the shell bottom up to the highest
   ground. At bench floor ``z_k`` the target is every cell where the shell reaches ``z_k`` or deeper.
2. **Minimum mining width.** A part of a target outline narrower than ``min_width`` is widened to it (a designer
   widens a narrow bottom; it adds waste) or, with ``drop_narrow``, left out.
3. **Nesting.** Going up, every outline is joined with the one below grown by one face (``bench_height /
   tan(batter)``) plus one berm, so no wall is steeper than the bench geometry (inter-ramp angle).
4. **Ramp.** In every pit a road ``ramp_width`` wide climbs at ``ramp_grade`` %: on each bench it runs
   ``bench_height / grade`` metres along the wall, turning the same way round the pit, and the bench above is
   pushed out by the road width there. Pits that join higher up keep the road of the deepest one.
5. **Surface.** Bench faces are cut at the batter angle between bench floors; the surface never rises above the
   topography.

The result is a pit surface :class:`~geomineplan.grid.Grid` that :func:`~geomineplan.evaluate.evaluate_surface`
and the app read like a shell. It is a starting design for checking a shell (ore lost or waste added by benches,
berms and roads), not a final engineered design: ramp switchbacks, exits and pit-to-pit roads are not drawn.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy import ndimage

from .grid import Grid


@dataclass
class ShellDesignParams:
    """Bench geometry for :func:`design_from_shell` (FS-style values; set your own)."""

    bench_height: float = 15.0
    batter: float = 85.0        # bench face angle (deg)
    berm: float = 6.0           # berm (catch bench) width (m)
    ramp_width: float = 10.0    # road width (m); 0 = no road
    ramp_grade: float = 12.0    # road grade (%)
    min_width: float = 20.0     # minimum mining width at any bench floor (m)
    drop_narrow: bool = False   # True: leave out parts narrower than min_width instead of widening them
    clockwise: bool = True      # the road turns clockwise going up


def _disk(r_cells: float) -> np.ndarray:
    r = max(int(np.ceil(r_cells)), 0)
    y, x = np.mgrid[-r:r + 1, -r:r + 1]
    return x * x + y * y <= r_cells * r_cells + 1e-9


def _grow(mask: np.ndarray, dist_m: float, cell: float) -> np.ndarray:
    if dist_m <= 0 or not mask.any():
        return mask.copy()
    d = ndimage.distance_transform_edt(~mask, sampling=cell)
    return d <= dist_m + 1e-6


def _min_width(mask: np.ndarray, width: float, cell: float, drop: bool) -> np.ndarray:
    """Widen (or drop) parts of ``mask`` whose largest inscribed circle is narrower than ``width``."""
    if width <= cell or not mask.any():
        return mask
    lab, n = ndimage.label(mask)
    inside = ndimage.distance_transform_edt(mask, sampling=cell)       # distance to the nearest outside cell
    out = mask.copy()
    half = width / 2.0
    for c in range(1, n + 1):
        comp = lab == c
        widest = float(inside[comp].max()) - cell / 2                    # cell centre to edge
        if widest + 1e-6 >= half:
            # keep the wide part; narrow tails stay (a designer may follow them with a narrower cut)
            continue
        out[comp] = False
        if not drop:
            out |= _grow(comp, half - max(widest, 0.0), cell)
    return out


@dataclass
class _Road:
    az: float          # current azimuth (deg, from the pit centre) where the road leaves this bench going up
    start_z: float     # floor RL where the road starts (deepest point of its pit)
    cx: float
    cy: float


def _azimuth(x: np.ndarray, y: np.ndarray, cx: float, cy: float) -> np.ndarray:
    return np.degrees(np.arctan2(x - cx, y - cy)) % 360.0


def design_from_shell(shell: Grid, topo: Grid, p: ShellDesignParams | None = None) -> tuple[Grid, dict]:
    """Designed pit surface (on the topography grid) that follows ``shell``.

    Args:
        shell: optimiser shell (pit surface; topography or NaN outside the pit), any grid.
        topo: topography; the design is built on its grid.
        p: bench geometry.

    Returns:
        (pit surface grid, info with bench count, pits, road length).
    """
    p = p or ShellDesignParams()
    cell = topo.cell
    gx, gy = topo.mesh()
    if (shell.x0, shell.y0, shell.cell, shell.z.shape) == (topo.x0, topo.y0, topo.cell, topo.z.shape):
        sz = shell.z.copy()
    else:
        sz = shell.sample(gx.ravel(), gy.ravel()).reshape(gx.shape)
    tz = topo.z
    inpit = np.isfinite(sz) & np.isfinite(tz) & (sz < tz - 0.5)
    if not inpit.any():
        return topo.like(tz.copy()), {"benches": 0, "pits": 0, "road_m": 0.0}
    H = float(p.bench_height)
    face = H / np.tan(np.radians(p.batter))
    step = face + p.berm
    z0 = float(np.nanmin(np.where(inpit, sz, np.inf)))
    top = float(np.nanmax(tz[np.isfinite(tz)]))
    levels = z0 + H * np.arange(int(np.ceil((top - z0) / H)) + 1)
    road_len = H / max(p.ramp_grade, 0.1) * 100.0          # road length per bench (m)
    sign = 1.0 if p.clockwise else -1.0
    roads: dict[int, _Road] = {}
    outlines: list[np.ndarray] = []
    prev = np.zeros_like(inpit)
    road_total = 0.0
    for k, z in enumerate(levels):
        target = inpit & (sz <= z + 0.01)
        target = _min_width(target, p.min_width, cell, p.drop_narrow)
        g = target | (_grow(prev, step, cell) if prev.any() else prev)
        g &= np.isfinite(tz)
        if p.ramp_width > 0 and prev.any():
            g |= _road_cut(prev, g, roads, k, z, road_len, sign, p, cell, gx, gy) & np.isfinite(tz)
            if (prev & (tz > z)).any():                # road still below ground here
                road_total += road_len * len(roads)
        if p.ramp_width > 0:
            _track_roads(g, roads, z, gx, gy)
        outlines.append(g)
        prev = g
    # surface: lowest of the bench cones
    surf = np.full(tz.shape, np.inf)
    tanb = np.tan(np.radians(p.batter))
    for z, g in zip(levels, outlines, strict=False):
        d = ndimage.distance_transform_edt(~g, sampling=cell)
        surf = np.minimum(surf, z + d * tanb)   # face up from this bench floor; the next bench takes over above
    surf = np.where(np.isfinite(surf), surf, levels[-1] + H)
    z = np.where(np.isfinite(tz), np.minimum(surf, tz), np.nan)
    pits = int(ndimage.label(z < tz - 0.5)[1])
    below = sum(1 for lv, g in zip(levels, outlines, strict=False) if (g & (tz > lv + 0.5)).any())
    return topo.like(z), {"benches": below, "pits": pits, "road_m": round(road_total, 1),
                          "floor_rl": round(z0, 2), "inter_ramp_deg": round(float(np.degrees(np.arctan(H / step))), 1)}


def _track_roads(g: np.ndarray, roads: dict[int, _Road], z: float, gx: np.ndarray, gy: np.ndarray) -> None:
    """Give every part of outline ``g`` one road: keep the deepest road among parts that joined, start new ones."""
    lab, n = ndimage.label(g)
    new: dict[int, _Road] = {}
    for c in range(1, n + 1):
        comp = lab == c
        cx, cy = float(gx[comp].mean()), float(gy[comp].mean())
        mine = []
        for r in roads.values():
            j = int(round((r.cy - gy[0, 0]) / (gy[1, 0] - gy[0, 0]))) if gy.shape[0] > 1 else 0
            i = int(round((r.cx - gx[0, 0]) / (gx[0, 1] - gx[0, 0]))) if gx.shape[1] > 1 else 0
            j, i = min(max(j, 0), g.shape[0] - 1), min(max(i, 0), g.shape[1] - 1)
            if comp[j, i] or _near(comp, r.cx, r.cy, gx, gy):
                mine.append(r)
        if mine:
            r = min(mine, key=lambda q: q.start_z)
            new[c] = _Road(r.az, r.start_z, cx, cy)
        else:
            new[c] = _Road(180.0, z, cx, cy)
    roads.clear()
    roads.update(new)


def _near(comp: np.ndarray, x: float, y: float, gx: np.ndarray, gy: np.ndarray) -> bool:
    xs, ys = gx[comp], gy[comp]
    return bool(len(xs)) and float(np.min((xs - x) ** 2 + (ys - y) ** 2)) < (2 * (gx[0, 1] - gx[0, 0])) ** 2


def _road_cut(prev: np.ndarray, g: np.ndarray, roads: dict[int, _Road], k: int, z: float, road_len: float,
              sign: float, p: ShellDesignParams, cell: float, gx: np.ndarray, gy: np.ndarray) -> np.ndarray:
    step = p.bench_height / np.tan(np.radians(p.batter)) + p.berm
    """Cells the road adds on this bench: a strip ``ramp_width`` wide outside the crest of the bench below,
    ``road_len`` long along it, continuing round the pit from where the road left the bench below."""
    add = np.zeros_like(g)
    lab, n = ndimage.label(prev)
    edge = prev & ~ndimage.binary_erosion(prev)
    for c in range(1, n + 1):
        comp = lab == c
        r = next((q for q in roads.values() if comp[_ij(q.cy, gy, 0)][_ij(q.cx, gx, 1)]
                  or _near(comp, q.cx, q.cy, gx, gy)), None)
        if r is None:
            continue
        e = edge & comp
        if e.sum() < 3:
            continue
        perim = e.sum() * cell
        span = min(360.0, road_len / max(perim, 1.0) * 360.0)
        az = _azimuth(gx[e], gy[e], r.cx, r.cy)
        rel = ((az - r.az) * sign) % 360.0
        sel = np.zeros_like(prev)
        sel[e] = rel <= span
        add |= _grow(sel, step - p.berm + max(p.ramp_width, p.berm), cell) & ~prev   # the road takes the berm's place
        r.az = (r.az + sign * span) % 360.0
    return add


def _ij(v: float, g: np.ndarray, axis: int) -> int:
    if axis == 0:
        n, v0, d = g.shape[0], g[0, 0], (g[1, 0] - g[0, 0]) if g.shape[0] > 1 else 1.0
    else:
        n, v0, d = g.shape[1], g[0, 0], (g[0, 1] - g[0, 0]) if g.shape[1] > 1 else 1.0
    return int(min(max(round((v - v0) / d), 0), n - 1))


def export_design(surface: Grid, topo: Grid, folder, stem: str, attrs: dict | None = None) -> list:
    """Write a designed pit as a grid (CSV, pit cells only) and a wireframe (``.tridb``, DXF, OBJ)."""
    from pathlib import Path

    from .io import write_tridb
    from .optimize import _write_shell_csv, shell_mesh, write_mesh_dxf, write_mesh_obj

    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    paths = [folder / f"{stem}_design_grid.csv"]
    _write_shell_csv(surface, topo, paths[0])
    verts, tris = shell_mesh(surface, topo)
    paths.append(write_tridb(folder / f"{stem}_design.tridb", [(f"Pit design {stem}", verts, tris, attrs or {})],
                             code=stem))
    paths.append(write_mesh_dxf(verts, tris, folder / f"{stem}_design.dxf", layer="PIT_DESIGN"))
    paths.append(write_mesh_obj(verts, tris, folder / f"{stem}_design.obj"))
    return paths
