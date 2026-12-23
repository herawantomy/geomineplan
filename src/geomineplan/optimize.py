"""Ultimate-pit optimisation: the maximum-value pit under slope limits, and nested pits by revenue factor.

The block model is put on a regular optimisation grid (default 10 x 10 m columns, bench-high levels).
Each cell gets a cash value (revenue - processing - G&A - mining) with the same rules as
:mod:`geomineplan.evaluate`: a sub-block is ore when its revenue per tonne beats processing + G&A,
dilution and mining recovery apply to ore, and waste is mined at the waste cost. Air above the
topography is free.

The slope limit is turned into precedence arcs: a cell can only be mined when every cell inside the
upward cone of the slope angle above it is mined. Arcs reaching up to ``max_levels`` levels are added
where the one-level pattern alone would make the cone too narrow.

The best pit is then the maximum-value closure of that graph (Picard 1976), found exactly as a minimum
s-t cut. This is the same problem that Lerchs-Grossmann and Hochbaum's pseudoflow solve and the answer is
the same optimal pit. The cut is computed with SciPy's maximum-flow solver (Dinic); only cells that can
belong to a pit (rock inside the upward cone of some positive cell) enter the graph.

Nested pits: the same solve at a list of revenue factors (price x factor), like the pit-by-pit run of a
commercial optimiser. Each shell is also returned as a surface :class:`~geomineplan.grid.Grid` that
:func:`~geomineplan.evaluate.evaluate_surface` and the app can read.

Command line::

    geomineplan optimize Input/PRJ/project.yaml --output Output/PRJ/optimize --rf 0.5 1.5 0.1

Settings (cell size, revenue factors, slope) can be stored in the project YAML::

    optimize:
      cell: [10, 10, 15]
      rf: [0.5, 1.5, 0.1]
      slope: 65
"""

from __future__ import annotations

import argparse
import math
import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import breadth_first_order, maximum_flow

from .config import PlanConfig
from .evaluate import revenue_per_tonne
from .grid import Grid

INT_MAX = 2**31 - 1


# --------------------------------------------------------------------------------------- slope precedence


def precedence_arcs(cell: tuple[float, float, float], slope_deg: float, max_levels: int = 8) -> list[tuple[int, int, int]]:
    """Offsets ``(dlevel, di, dj)`` from a cell to the cells above it that must be mined first.

    The level-1 pattern is every column within ``dz / tan(slope)`` of the cell's column. Higher levels add only
    the offsets inside the level-k cone that combinations of shorter arcs cannot reach, so the chained cone
    follows the slope angle and not the coarse one-level disc.
    """
    dx, dy, dz = cell
    t = math.tan(math.radians(slope_deg))
    if t <= 0:
        raise ValueError("slope angle must be between 0 and 90 degrees")
    arcs: list[tuple[int, int, int]] = []
    reach: list[set[tuple[int, int]]] = [set()]  # reach[k] = column offsets reachable in exactly k levels
    for k in range(1, max_levels + 1):
        r = k * dz / t + 1e-6
        ni, nj = int(r // dx), int(r // dy)
        cone = {(i, j) for i in range(-ni, ni + 1) for j in range(-nj, nj + 1) if math.hypot(i * dx, j * dy) <= r}
        got: set[tuple[int, int]] = set()
        for m in range(1, k):
            for a in reach[m]:
                for b in reach[k - m]:
                    got.add((a[0] + b[0], a[1] + b[1]))
        new = cone - got
        arcs += [(k, i, j) for i, j in sorted(new)]
        reach.append(got | new)
    return arcs


# --------------------------------------------------------------------------------------- max closure


def max_closure(values: np.ndarray, arcs_from: np.ndarray, arcs_to: np.ndarray) -> np.ndarray:
    """Maximum-value closure: the node set with the highest total value that contains every successor of its nodes.

    Args:
        values: node values (any sign).
        arcs_from, arcs_to: arc ``u -> v`` means "u needs v" (v is above u).

    Returns:
        Boolean mask of the nodes in the optimal closure (exact minimum s-t cut).
    """
    n = len(values)
    pos = np.clip(values, 0, None)
    total = float(pos.sum())
    if total <= 0:
        return np.zeros(n, bool)
    scale = min(1.0, (INT_MAX - 2) / (total * 1.0001 + 1.0))
    cap = np.rint(values * scale).astype(np.int64)
    inf = int(np.clip(cap, 0, None).sum()) + 1
    s, t = n, n + 1
    src = np.nonzero(cap > 0)[0]
    snk = np.nonzero(cap < 0)[0]
    rows = np.concatenate([np.full(len(src), s), snk, arcs_from])
    cols = np.concatenate([src, np.full(len(snk), t), arcs_to])
    data = np.concatenate([cap[src], -cap[snk], np.full(len(arcs_from), inf)]).astype(np.int32)
    g = csr_matrix((data, (rows, cols)), shape=(n + 2, n + 2))
    g.sum_duplicates()
    flow = maximum_flow(g, s, t, method="dinic").flow
    resid = (g - flow).tocsr()
    resid.data[resid.data < 0] = 0
    resid.eliminate_zeros()
    reach = breadth_first_order(resid, s, directed=True, return_predecessors=False)
    mask = np.zeros(n + 2, bool)
    mask[reach] = True
    return mask[:n]


# --------------------------------------------------------------------------------------- capped max-flow


try:  # numba compiles the capped solver below; without it (e.g. Python in a web browser) the exact solve uses scipy
    from numba import njit as _numba_njit

    HAVE_NUMBA = True
except ImportError:  # pragma: no cover - environment without numba
    _numba_njit = None
    HAVE_NUMBA = False


def _njit(f):
    if HAVE_NUMBA:
        return _numba_njit(cache=True)(f)
    return f  # pragma: no cover - plain Python fallback (slow; only used for a capped solve without numba)


@_njit
def _dinic(n, s, t, indptr, tail, head, cap, rev, max_paths):  # pragma: no cover - compiled
    """Dinic max-flow on a CSR residual graph. One iteration = one augmenting path.

    Stops after ``max_paths`` paths when ``max_paths > 0``. Returns (flow, paths, finished).
    """
    level = np.empty(n, np.int64)
    it = np.empty(n, np.int64)
    queue = np.empty(n, np.int64)
    stack = np.empty(n, np.int64)
    flow = 0
    paths = 0
    while True:
        level[:] = -1
        level[s] = 0
        qh, qt = 0, 1
        queue[0] = s
        while qh < qt:
            u = queue[qh]
            qh += 1
            for e in range(indptr[u], indptr[u + 1]):
                v = head[e]
                if cap[e] > 0 and level[v] < 0:
                    level[v] = level[u] + 1
                    queue[qt] = v
                    qt += 1
        if level[t] < 0:
            return flow, paths, True
        for u in range(n):
            it[u] = indptr[u]
        u = s
        depth = 0
        while True:
            if u == t:
                b = cap[stack[0]]
                for d in range(1, depth):
                    if cap[stack[d]] < b:
                        b = cap[stack[d]]
                for d in range(depth):
                    e = stack[d]
                    cap[e] -= b
                    cap[rev[e]] += b
                flow += b
                paths += 1
                if max_paths > 0 and paths >= max_paths:
                    return flow, paths, False
                u = s
                depth = 0
                continue
            moved = False
            while it[u] < indptr[u + 1]:
                e = it[u]
                v = head[e]
                if cap[e] > 0 and level[v] == level[u] + 1:
                    stack[depth] = e
                    depth += 1
                    u = v
                    moved = True
                    break
                it[u] += 1
            if not moved:
                if u == s:
                    break
                level[u] = -1  # dead end for this phase
                depth -= 1
                u = tail[stack[depth]]
                it[u] += 1


@_njit
def _reach(n, start, indptr, head, cap, rev, backward):  # pragma: no cover - compiled
    """Nodes reachable from ``start`` in the residual graph (or, backward, that can reach it)."""
    seen = np.zeros(n, np.bool_)
    queue = np.empty(n, np.int64)
    seen[start] = True
    queue[0] = start
    qh, qt = 0, 1
    while qh < qt:
        u = queue[qh]
        qh += 1
        for e in range(indptr[u], indptr[u + 1]):
            v = head[e]
            ok = cap[rev[e]] > 0 if backward else cap[e] > 0
            if ok and not seen[v]:
                seen[v] = True
                queue[qt] = v
                qt += 1
    return seen


def max_closure_capped(values: np.ndarray, arcs_from: np.ndarray, arcs_to: np.ndarray,
                       max_iterations: int | None = None) -> tuple[np.ndarray, dict]:
    """Maximum-value closure with an optional cap on the number of iterations (augmenting paths).

    Without a cap (or when the cap is not reached) the result is the exact optimum, the same as
    :func:`max_closure`. When the cap stops the solver early, the best of the two valid pits the partial flow
    defines is returned (nodes still reachable from the source, and nodes that can no longer reach the sink -
    both always respect the slope), together with an upper bound on the optimum.

    Returns:
        (mask, info) with ``iterations``, ``finished``, ``value``, ``upper_bound`` and ``gap``.
    """
    n = len(values)
    pos_total = float(np.clip(values, 0, None).sum())
    if pos_total <= 0:
        return np.zeros(n, bool), {"iterations": 0, "finished": True, "value": 0.0, "upper_bound": 0.0, "gap": 0.0}
    if not HAVE_NUMBA and not max_iterations:  # pragma: no cover - no numba: exact optimum with scipy's max-flow
        mask = max_closure(values, arcs_from, arcs_to)
        value = float(values[mask].sum())
        return mask, {"iterations": 0, "finished": True, "value": value, "upper_bound": value, "gap": 0.0}
    scale = 100.0 if pos_total * 100 < 2**60 else (2**60) / pos_total  # cents
    cap0 = np.rint(values * scale).astype(np.int64)
    inf = int(np.clip(cap0, 0, None).sum()) + 1
    s, t = n, n + 1
    src = np.nonzero(cap0 > 0)[0]
    snk = np.nonzero(cap0 < 0)[0]
    u = np.concatenate([np.full(len(src), s), snk, arcs_from]).astype(np.int64)
    v = np.concatenate([src, np.full(len(snk), t), arcs_to]).astype(np.int64)
    c = np.concatenate([cap0[src], -cap0[snk], np.full(len(arcs_from), inf)]).astype(np.int64)
    m = len(u)
    tails = np.concatenate([u, v])
    heads = np.concatenate([v, u])
    caps = np.concatenate([c, np.zeros(m, np.int64)])
    order = np.argsort(tails, kind="stable")
    where = np.empty(2 * m, np.int64)
    where[order] = np.arange(2 * m)
    rev = np.empty(2 * m, np.int64)
    rev[where[:m]] = where[m:]
    rev[where[m:]] = where[:m]
    tail, head, cap = tails[order], heads[order], caps[order]
    indptr = np.zeros(n + 3, np.int64)
    np.add.at(indptr, tail + 1, 1)
    indptr = np.cumsum(indptr)
    flow, paths, finished = _dinic(n + 2, s, t, indptr, tail, head, cap, rev, int(max_iterations or 0))
    a = _reach(n + 2, s, indptr, head, cap, rev, False)[:n]
    b = ~_reach(n + 2, t, indptr, head, cap, rev, True)[:n]
    va, vb = float(values[a].sum()), float(values[b].sum())
    mask = a if va >= vb else b
    value = max(va, vb)
    upper = (pos_total * scale - flow) / scale
    return mask, {"iterations": int(paths), "finished": bool(finished), "value": value,
                  "upper_bound": float(upper), "gap": max(0.0, float(upper) - value)}


# --------------------------------------------------------------------------------------- optimisation model


@dataclass
class OptModel:
    """Block model on the regular optimisation grid (index order: level, row j, column i; level 0 = lowest)."""

    x0: float
    y0: float
    z0: float  # bottom of level 0
    cell: tuple[float, float, float]
    shape: tuple[int, int, int]
    topo: np.ndarray  # (ny, nx) topography at column centres
    rock_t: np.ndarray  # total rock tonnes below topography
    sub: pd.DataFrame = field(repr=False)  # sub-blocks: cell index, tonnes, revenue_t, metal per commodity
    depth_benches: np.ndarray = field(repr=False, default=None)
    outside: np.ndarray = field(repr=False, default=None)  # (ny, nx) columns beyond the real topography
    masks: dict = field(repr=False, default_factory=dict)  # revenue factor -> mined-cell mask (set by nested_pits)

    @property
    def size(self) -> int:
        return int(np.prod(self.shape))

    def centres(self) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        nz, ny, nx = self.shape
        dx, dy, dz = self.cell
        k, j, i = np.unravel_index(np.arange(self.size), self.shape)
        return self.x0 + (i + 0.5) * dx, self.y0 + (j + 0.5) * dy, self.z0 + (k + 0.5) * dz


MAX_CELLS = 12_000_000   # about 5 GB and half a minute per shell; 2.5 m cells over a 2 km model needed 30 GB
BYTES_PER_CELL = 400      # measured peak memory per optimisation cell
SECONDS_PER_CELL = 3.2e-6  # measured solve time per cell and shell


def grid_extent(blocks: pd.DataFrame, topo: Grid, cfg: PlanConfig, slope_deg: float | None = None,
                pad: float | None = None, exclude_mined: str | None = "mined") -> dict[str, float]:
    """Box the optimisation grid covers: the blocks plus room for walls at the slope angle (metres and RL)."""
    b = blocks
    if exclude_mined and exclude_mined in b:
        b = b.loc[b[exclude_mined].to_numpy(float) < 0.5]
    slope = slope_deg or cfg.domain(None).overall_max
    bx, by, bz = (b[c].to_numpy(float) for c in ("x", "y", "z"))
    zt_max = float(np.nanmax(topo.z))
    zmin = float(np.min(bz - b["dz"].to_numpy(float) / 2))
    if pad is None:
        pad = (zt_max - zmin) / math.tan(math.radians(slope))
    return {"xmin": float(bx.min() - pad), "xmax": float(bx.max() + pad), "ymin": float(by.min() - pad),
            "ymax": float(by.max() + pad), "zmin": zmin, "zmax": zt_max}


def grid_cells(extent: dict[str, float], cell: tuple[float, float, float]) -> int:
    """Number of optimisation cells for a cell size (same rounding as :func:`build_model`)."""
    dx, dy, dz = cell
    z0 = math.floor(extent["zmin"] / dz) * dz
    return (int(math.ceil((extent["xmax"] - extent["xmin"]) / dx)) * int(math.ceil((extent["ymax"] - extent["ymin"]) / dy))
            * int(math.ceil((extent["zmax"] - z0) / dz)))


def build_model(blocks: pd.DataFrame, topo: Grid, cfg: PlanConfig, cell: tuple[float, float, float] = (10.0, 10.0, 10.0),
                pad: float | None = None, slope_deg: float | None = None, exclude_mined: str | None = "mined") -> OptModel:
    """Put the block model on the optimisation grid.

    Args:
        blocks: block centroids with ``x, y, z, dx, dy, dz``, the density column and grade columns.
        topo: current topography.
        cfg: plan configuration (economics, densities, model type).
        cell: optimisation cell size (dx, dy, dz) in metres.
        pad: margin added around the blocks for the pit walls; default = model depth / tan(slope).
        slope_deg: slope used for the default pad (default: overall angle of the default geotech domain).
        exclude_mined: column flagging mined-out blocks (left out); ``None`` keeps all blocks.
    """
    b = blocks
    if exclude_mined and exclude_mined in b:
        b = b.loc[b[exclude_mined].to_numpy(float) < 0.5]
    dx, dy, dz = cell
    bx, by, bz = (b[c].to_numpy(float) for c in ("x", "y", "z"))
    ext = grid_extent(b, topo, cfg, slope_deg, pad, None)  # not clipped to the topography: the walls need room
    n_cells = grid_cells(ext, cell)
    if n_cells > MAX_CELLS:
        raise ValueError(f"{cell[0]:g} x {cell[1]:g} x {cell[2]:g} m cells make {n_cells / 1e6:.1f} million cells "
                         f"(limit {MAX_CELLS / 1e6:.0f} million, about {n_cells * BYTES_PER_CELL / 1e9:.0f} GB) - "
                         "use larger cells")
    xmin, ymin, xmax, ymax = ext["xmin"], ext["ymin"], ext["xmax"], ext["ymax"]
    zt_max, zmin = ext["zmax"], ext["zmin"]
    nx, ny = int(math.ceil((xmax - xmin) / dx)), int(math.ceil((ymax - ymin) / dy))
    z0 = math.floor(zmin / dz) * dz
    nz = int(math.ceil((zt_max - z0) / dz))
    xc, yc = xmin + (np.arange(nx) + 0.5) * dx, ymin + (np.arange(ny) + 0.5) * dy
    gx, gy = np.meshgrid(xc, yc)
    outside = (gx < topo.x0) | (gx > topo.xs[-1]) | (gy < topo.y0) | (gy > topo.ys[-1])
    # beyond the topography (or in its holes) the nearest known elevation is carried on: rock is never free
    zt = topo.sample(np.clip(gx, topo.x0, topo.xs[-1]).ravel(), np.clip(gy, topo.y0, topo.ys[-1]).ravel()).reshape(ny, nx)
    bad = ~np.isfinite(zt)
    if bad.all():
        raise ValueError("the topography does not cover the block model")
    if bad.any():
        from scipy import ndimage

        near = ndimage.distance_transform_edt(bad, return_distances=False, return_indices=True)
        zt = zt[near[0], near[1]]
    outside |= bad
    zb = z0 + np.arange(nz) * dz
    frac = np.clip((zt[None, :, :] - zb[:, None, None]) / dz, 0.0, 1.0)  # rock fraction of each cell
    vol = dx * dy * dz * frac

    # sub-blocks -> cells
    i = np.floor((bx - xmin) / dx).astype(int)
    j = np.floor((by - ymin) / dy).astype(int)
    k = np.floor((bz - z0) / dz).astype(int)
    ok = (i >= 0) & (j >= 0) & (k >= 0) & (i < nx) & (j < ny) & (k < nz)
    b = b.loc[ok]
    idx = np.ravel_multi_index((k[ok], j[ok], i[ok]), (nz, ny, nx))
    bvol = (b["dx"] * b["dy"] * b["dz"]).to_numpy(float)
    dens = b[cfg.density_column].to_numpy(float)
    t = bvol * dens
    # keep the sub-block only for the part below the current topography
    sub_top = np.minimum(b["z"].to_numpy(float) + b["dz"].to_numpy(float) / 2, zt.ravel()[np.ravel_multi_index((j[ok], i[ok]), (ny, nx))])
    sub_frac = np.clip((sub_top - (b["z"].to_numpy(float) - b["dz"].to_numpy(float) / 2)) / b["dz"].to_numpy(float), 0, 1)
    t = t * sub_frac
    sub = pd.DataFrame({"cell": idx, "tonnes": t, "revenue_t": revenue_per_tonne(b, cfg, cfg.dilution),
                        "row": b.index.to_numpy()})  # row = index label in the input block model
    for c in cfg.commodities:
        sub[c.column] = np.nan_to_num(b[c.column].to_numpy(float))
    sub = sub.loc[sub.tonnes > 0].reset_index(drop=True)

    flat_vol = vol.ravel()
    if cfg.block_model_type == "ore_only":
        ore_vol = np.bincount(sub.cell, sub.tonnes / cfg.ore_density, minlength=flat_vol.size)
        rock_t = np.bincount(sub.cell, sub.tonnes, minlength=flat_vol.size) + np.clip(flat_vol - ore_vol, 0, None) * cfg.waste_density
    else:
        blk_t = np.bincount(sub.cell, sub.tonnes, minlength=flat_vol.size)
        # cells without model blocks are filled with waste at the waste density
        rock_t = np.where(blk_t > 0, blk_t, flat_vol * cfg.waste_density)
    depth = np.clip((zt[None, :, :] - (zb[:, None, None] + dz / 2)) / max(dz, 1e-9), 0, None).ravel()
    return OptModel(xmin, ymin, z0, (dx, dy, dz), (nz, ny, nx), zt, rock_t, sub, depth, outside)


def cell_values(m: OptModel, cfg: PlanConfig, rf: float = 1.0) -> dict[str, np.ndarray]:
    """Cash value and tonnes of every cell at revenue factor ``rf``."""
    n = m.size
    s = m.sub
    rev_t = s.revenue_t.to_numpy() * rf
    is_ore = rev_t > cfg.ore_cost()
    t = s.tonnes.to_numpy()
    ore_t_sub = np.where(is_ore, t * cfg.mining_recovery * (1 + cfg.dilution), 0.0)
    ore_mined = np.where(is_ore, t * cfg.mining_recovery, 0.0)
    ore_t = np.bincount(s.cell, ore_t_sub, minlength=n)
    ore_in_rock = np.bincount(s.cell, ore_mined, minlength=n)
    revenue = np.bincount(s.cell, ore_t_sub * rev_t, minlength=n)
    waste_t = np.clip(m.rock_t - ore_in_rock, 0, None)
    out = {"ore_t": ore_t, "waste_t": waste_t, "revenue": revenue}
    for c in cfg.commodities:
        g = s[c.column].to_numpy() / (1 + cfg.dilution)
        out[f"metal_{c.column}"] = np.bincount(s.cell, ore_t_sub * g, minlength=n)
    mining = ore_t * cfg.mining_cost_ore + waste_t * cfg.mining_cost_waste
    mining += (ore_t + waste_t) * cfg.mining_cost_per_bench * m.depth_benches
    out["cost"] = ore_t * cfg.ore_cost() + mining
    out["value"] = revenue - out["cost"]
    return out


def _candidates(m: OptModel, positive: np.ndarray, arcs: list[tuple[int, int, int]]) -> np.ndarray:
    """Rock cells that lie in the upward cone of at least one positive cell (only these can be mined)."""
    nz, ny, nx = m.shape
    need = positive.reshape(nz, ny, nx).copy()
    for k in range(nz):  # bottom to top: a cell is needed if any cell below needs it
        for dl, di, dj in arcs:
            kb = k - dl
            if kb < 0:
                continue
            src = need[kb]
            # cell (k, j, i) is needed by (kb, j - dj, i - di)
            ys, ye = max(dj, 0), ny + min(dj, 0)
            xs, xe = max(di, 0), nx + min(di, 0)
            need[k, ys:ye, xs:xe] |= src[ys - dj:ye - dj, xs - di:xe - di]
    return need.ravel() & (m.rock_t > 0)


def solve_pit(m: OptModel, cfg: PlanConfig, rf: float = 1.0, slope_deg: float | None = None,
              max_levels: int = 8, max_iterations: int | None = None) -> tuple[np.ndarray, dict[str, np.ndarray]]:
    """Optimal pit at one revenue factor. Returns (mined-cell mask, cell values)."""
    vals = cell_values(m, cfg, rf)
    slope = slope_deg or cfg.domain(None).overall_max
    arcs = precedence_arcs(m.cell, slope, max_levels)
    v = vals["value"]
    cand = _candidates(m, v > 0, arcs)
    ids = np.nonzero(cand)[0]
    if ids.size == 0:
        vals["solver"] = {"iterations": 0, "finished": True, "value": 0.0, "upper_bound": 0.0, "gap": 0.0}
        return np.zeros(m.size, bool), vals
    local = np.full(m.size, -1, np.int64)
    local[ids] = np.arange(ids.size)
    nz, ny, nx = m.shape
    k, j, i = np.unravel_index(ids, (nz, ny, nx))
    af, at = [], []
    for dl, di, dj in arcs:
        kk, jj, ii = k + dl, j + dj, i + di
        ok = (kk < nz) & (jj >= 0) & (jj < ny) & (ii >= 0) & (ii < nx)
        tgt = np.full(ids.size, -1, np.int64)
        tgt[ok] = local[np.ravel_multi_index((kk[ok], jj[ok], ii[ok]), (nz, ny, nx))]
        good = tgt >= 0  # predecessors that are air or outside the candidates cost nothing
        af.append(np.nonzero(good)[0])
        at.append(tgt[good])
    sel, info = max_closure_capped(v[ids], np.concatenate(af), np.concatenate(at), max_iterations)
    vals["solver"] = info
    mask = np.zeros(m.size, bool)
    mask[ids[sel]] = True
    return mask, vals


def pit_totals(mask: np.ndarray, vals: dict[str, np.ndarray], base: dict[str, np.ndarray], cfg: PlanConfig) -> dict[str, float]:
    """Totals of a pit: tonnes and grade at its own revenue factor, cash at the base price (rf = 1)."""
    ore_t = float(vals["ore_t"][mask].sum())
    waste_t = float(vals["waste_t"][mask].sum())
    out = {"ore_t": ore_t, "waste_t": waste_t, "strip_ratio": waste_t / ore_t if ore_t > 0 else float("nan")}
    for c in cfg.commodities:
        metal = float(vals[f"metal_{c.column}"][mask].sum())
        out[f"grade_{c.column}"] = metal / ore_t if ore_t > 0 else float("nan")
        out[f"metal_{c.column}"] = metal / 31.1035 if c.unit == "g/t" else metal / 100.0
    out["value_at_rf"] = float(vals["value"][mask].sum())
    out["value_base_price"] = float(base["value"][mask].sum())  # ore/waste decided at the shell's rf, base price cash
    return out


def shell_surface(m: OptModel, mask: np.ndarray, topo: Grid) -> Grid:
    """Pit shell as a surface on the topography grid (bottom of the lowest mined cell, topography elsewhere)."""
    nz, ny, nx = m.shape
    mk = mask.reshape(nz, ny, nx)
    any_ = mk.any(axis=0)
    low = np.argmax(mk, axis=0)  # first mined level from the bottom
    bottom = np.where(any_, m.z0 + low * m.cell[2], np.inf)
    gx, gy = topo.mesh()
    ci = np.floor((gx - m.x0) / m.cell[0]).astype(int)
    cj = np.floor((gy - m.y0) / m.cell[1]).astype(int)
    inside = (ci >= 0) & (cj >= 0) & (ci < nx) & (cj < ny)
    zb = np.full(topo.z.shape, np.inf)
    zb[inside] = bottom[cj[inside], ci[inside]]
    return topo.like(np.minimum(topo.z, zb))


def nested_pits(blocks: pd.DataFrame, topo: Grid, cfg: PlanConfig, rfs: list[float],
                cell: tuple[float, float, float] = (10.0, 10.0, 10.0), slope_deg: float | None = None,
                max_levels: int = 8, exclude_mined: str | None = "mined", verbose: bool = False,
                max_iterations: int | None = None, surface_topo: Grid | None = None,
                masks: dict[float, np.ndarray] | None = None,
                ) -> tuple[pd.DataFrame, dict[float, Grid], OptModel]:
    """Optimal pits for each revenue factor.

    Args:
        max_iterations: stop each solve after this many iterations (augmenting paths); ``None`` = solve to
            the exact optimum. A capped shell is still a valid pit (slopes respected), but may be worse.
        surface_topo: grid the shell surfaces are returned on (default ``topo``), e.g. the app's display grid
            when the optimiser runs on a coarser, larger topography.
        masks: mined-cell masks by revenue factor from an earlier run with the same inputs (``OptModel.masks``);
            those shells are rebuilt from the mask instead of being solved again.

    Returns:
        (table with one row per revenue factor, surfaces by revenue factor, optimisation model).
    """
    m = build_model(blocks, topo, cfg, cell, slope_deg=slope_deg, exclude_mined=exclude_mined)
    base = cell_values(m, cfg, 1.0)
    rows, shells = [], {}
    for rf in rfs:
        t0 = time.time()
        if masks is not None and rf in masks and np.size(masks[rf]) == m.size:
            mask = np.asarray(masks[rf], bool).ravel()
            vals = cell_values(m, cfg, rf)
            value = float(vals["value"][mask].sum())
            vals["solver"] = {"iterations": 0, "finished": True, "value": value, "upper_bound": value, "gap": 0.0}
        else:
            mask, vals = solve_pit(m, cfg, rf, slope_deg, max_levels, max_iterations)
        m.masks[rf] = mask
        row = {"rf": rf, "price": cfg.commodities[0].price * rf if cfg.commodities else float("nan"),
               "cells": int(mask.sum())}
        row.update(pit_totals(mask, vals, base, cfg))
        cols = mask.reshape(m.shape).any(axis=0)
        row["columns_beyond_topo"] = int((cols & m.outside).sum()) if m.outside is not None else 0
        info = vals["solver"]
        row.update({"iterations": info["iterations"], "finished": info["finished"],
                    "gap_at_rf": info["gap"]})  # upper bound on value missed when the cap stopped the solver
        row["seconds"] = round(time.time() - t0, 1)
        rows.append(row)
        shells[rf] = shell_surface(m, mask, surface_topo if surface_topo is not None else topo)
        if verbose:
            print(f"rf {rf:.2f}: {row['ore_t'] / 1e6:.2f} Mt ore, strip {row['strip_ratio']:.1f}, "
                  f"value {row['value_base_price'] / 1e6:.1f} M at base price, {row['iterations']} iterations"
                  f"{'' if row['finished'] else ' (CAPPED)'} ({row['seconds']} s)", flush=True)
    return pd.DataFrame(rows), shells, m


# --------------------------------------------------------------------------------------- blocks and wireframes

PIT_CLASSES = ("ORE", "WASTE", "OUT", "MINED")


def classify_blocks(blocks: pd.DataFrame, m: OptModel, mask: np.ndarray, cfg: PlanConfig, rf: float = 1.0,
                    exclude_mined: str | None = "mined") -> pd.Series:
    """Pit class of every input block for one shell.

    ``ORE`` = inside the shell and pays processing + G&A at ``rf`` (the optimiser's own rule); ``WASTE`` = inside
    the shell but below that cut-off; ``OUT`` = outside the shell (not mined); ``MINED`` = already mined out.
    A block counts as inside when the optimisation cell holding its centre is mined.

    Returns:
        Labels indexed like ``blocks``.
    """
    out = pd.Series("OUT", index=blocks.index, dtype=object)
    if exclude_mined and exclude_mined in blocks:
        out[blocks[exclude_mined].to_numpy(float) >= 0.5] = "MINED"
    s = m.sub
    inside = mask[s.cell.to_numpy()]
    ore = s.revenue_t.to_numpy() * rf > cfg.ore_cost()
    out.loc[s.row.to_numpy()[inside & ore]] = "ORE"
    out.loc[s.row.to_numpy()[inside & ~ore]] = "WASTE"
    return out


def write_block_classes(blocks: pd.DataFrame, classes: pd.Series, path: str | Path, rf: float = 1.0) -> Path:
    """Block model CSV with two extra columns: ``pit_class`` (ORE / WASTE / OUT / MINED) and ``pit_rf``."""
    out = blocks.copy()
    out["pit_class"] = classes.reindex(out.index).fillna("OUT").to_numpy()
    out["pit_rf"] = rf
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    out.to_csv(path, index=False, float_format="%.4f")
    return path


def shell_mesh(shell: Grid, topo: Grid) -> tuple[np.ndarray, np.ndarray]:
    """Triangle mesh of a shell surface: every grid square touching the pit, crest corners on the topography.

    Returns:
        (vertices ``(n, 3)``, triangles ``(m, 3)`` as 0-based vertex indices).
    """
    z = np.where(np.isfinite(shell.z), shell.z, topo.z)
    pit = np.isfinite(z) & np.isfinite(topo.z) & (z < topo.z - 0.01)
    ny, nx = z.shape
    quad = pit[:-1, :-1] | pit[:-1, 1:] | pit[1:, 1:] | pit[1:, :-1]
    fin = np.isfinite(z)
    quad &= fin[:-1, :-1] & fin[:-1, 1:] & fin[1:, 1:] & fin[1:, :-1]
    used = np.zeros((ny, nx), bool)
    jj, ii = np.nonzero(quad)
    for dj, di in ((0, 0), (0, 1), (1, 1), (1, 0)):
        used[jj + dj, ii + di] = True
    vid = -np.ones((ny, nx), np.int64)
    vid[used] = np.arange(used.sum())
    gx, gy = shell.mesh()
    verts = np.column_stack([gx[used], gy[used], z[used]])
    a, b, c, d = vid[jj, ii], vid[jj, ii + 1], vid[jj + 1, ii + 1], vid[jj + 1, ii]
    tris = np.vstack([np.column_stack([a, b, c]), np.column_stack([a, c, d])])
    return verts, tris


def write_mesh_obj(verts: np.ndarray, tris: np.ndarray, path: str | Path) -> Path:
    """Wavefront OBJ (opens in most 3D tools and Leapfrog)."""
    path = Path(path)
    lines = [f"v {x:.3f} {y:.3f} {z:.3f}" for x, y, z in verts]
    lines += [f"f {i + 1} {j + 1} {k + 1}" for i, j, k in tris]
    path.write_text("\n".join(lines) + "\n", encoding="ascii")
    return path


def write_mesh_dxf(verts: np.ndarray, tris: np.ndarray, path: str | Path, layer: str = "PIT_SHELL") -> Path:
    """ASCII DXF of 3DFACE triangles (imports into Micromine, Surpac, Vulcan, Datamine, Leapfrog, AutoCAD)."""
    path = Path(path)
    out = ["0", "SECTION", "2", "ENTITIES"]
    for t in tris:
        p = verts[t]
        out += ["0", "3DFACE", "8", layer]
        for n, q in enumerate((p[0], p[1], p[2], p[2])):
            out += [f"1{n}", f"{q[0]:.3f}", f"2{n}", f"{q[1]:.3f}", f"3{n}", f"{q[2]:.3f}"]
    out += ["0", "ENDSEC", "0", "EOF"]
    path.write_text("\n".join(out) + "\n", encoding="ascii")
    return path


def shell_attributes(row: pd.Series | dict, cfg: PlanConfig) -> dict:
    """Shell totals from a pit-by-pit table row, as text attributes for the wireframe."""
    r = dict(row)
    out = {"OreTonnes": f"{r.get('ore_t', 0):.0f}", "WasteTonnes": f"{r.get('waste_t', 0):.0f}",
           "StripRatio": f"{r.get('strip_ratio', float('nan')):.2f}",
           "ValueAtRF": f"{r.get('value_at_rf', 0):.0f}", "ValueBasePrice": f"{r.get('value_base_price', 0):.0f}",
           "Currency": cfg.currency, "Iterations": str(r.get("iterations", "")), "Exact": str(bool(r.get("finished", True)))}
    for c in cfg.commodities:
        out[f"{c.column}_Grade"] = f"{r.get(f'grade_{c.column}', float('nan')):.4f}"
    return out


def export_shell(blocks: pd.DataFrame, m: OptModel, rf: float, topo: Grid, cfg: PlanConfig,
                 folder: str | Path, stem: str, attrs: dict | None = None) -> dict:
    """Write, for one revenue factor: the block model with its pit class, the shell as a grid (CSV, pit cells
    only) and as a wireframe: Micromine ``.tridb`` (with ``attrs`` stored as wireframe attributes), DXF 3DFACE
    and OBJ.

    The shell is built on ``topo`` (use the optimiser ground, e.g. 5 m, to keep the wireframe light).

    Returns:
        ``{"paths": [...], "counts": {class: blocks}, "tonnes": {class: t}}``.
    """
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    cls = classify_blocks(blocks, m, m.masks[rf], cfg, rf)
    tag = f"{stem}_rf{rf:.2f}"
    paths = [write_block_classes(blocks, cls, folder / f"{tag}_blocks_pitclass.csv", rf)]
    shell = shell_surface(m, m.masks[rf], topo)
    paths.append(folder / f"{tag}_shell_grid.csv")
    _write_shell_csv(shell, topo, paths[-1])
    verts, tris = shell_mesh(shell, topo)
    from .io import write_tridb

    paths.append(write_tridb(folder / f"{tag}_shell.tridb",
                             [(f"Pit shell RF {rf:.2f}", verts, tris, {"RevenueFactor": f"{rf:g}", **(attrs or {})})],
                             code=f"{stem}_rf{rf:.2f}"))
    paths.append(write_mesh_dxf(verts, tris, folder / f"{tag}_shell.dxf"))
    paths.append(write_mesh_obj(verts, tris, folder / f"{tag}_shell.obj"))
    t = (blocks["dx"] * blocks["dy"] * blocks["dz"] * blocks[cfg.density_column]).to_numpy(float)
    tonnes = pd.Series(t, index=blocks.index).groupby(cls).sum()
    return {"paths": paths, "counts": cls.value_counts().to_dict(), "tonnes": tonnes.to_dict(),
            "triangles": int(len(tris))}


# --------------------------------------------------------------------------------------- settings and shells

DEFAULT_RF = (0.5, 1.5, 0.1)
GROUNDS = ("optimise", "pit")  # optimise = inputs.topography_optimise (whole area); pit = inputs.topography


def ground_topography(project, ground: str = "optimise") -> tuple[Grid, str]:
    """Topography the optimiser uses: the optimiser grid when asked for and present, else the main topography.

    Returns:
        (grid, key actually used: ``"optimise"`` or ``"pit"``).
    """
    if ground == "optimise" and getattr(project, "topo_opt", None) is not None:
        return project.topo_opt, "optimise"
    return project.topo, "pit"


def ground_options(project) -> list[dict]:
    """The ground choices for the app, with cell size and area of each grid."""
    out = []
    for key, g in (("optimise", getattr(project, "topo_opt", None)), ("pit", project.topo)):
        if g is None:
            out.append({"key": key, "available": False, "label": "optimiser topography (not in project)"})
            continue
        ny, nx = g.shape
        w, h = nx * g.cell, ny * g.cell
        what = "whole area" if key == "optimise" else "pit area (display topography)"
        out.append({"key": key, "available": True, "cell": g.cell,
                    "label": f"{g.cell:g} m - {what}, {w / 1000:.1f} x {h / 1000:.1f} km"})
    return out


def default_settings(cfg: PlanConfig, bench_height: float = 10.0) -> dict:
    """Optimiser settings when the project file has none: 10 x 10 m columns, bench-high levels, overall slope."""
    return {"cell": [10.0, 10.0, float(bench_height)], "rf": list(DEFAULT_RF),
            "slope": float(cfg.domain(None).overall_max), "max_levels": 8,
            "cap_iterations": False, "max_iterations": 10000, "ground": "optimise"}


def settings_from_dict(d: dict | None, cfg: PlanConfig, bench_height: float = 10.0) -> dict:
    """Optimiser settings from a project file's ``optimize:`` section (missing keys get the defaults)."""
    out = default_settings(cfg, bench_height)
    d = d or {}
    if d.get("cell") is not None:
        c = [float(v) for v in d["cell"]]
        if len(c) != 3 or min(c) < 1:
            raise ValueError("optimize.cell needs three sizes [dx, dy, dz] of at least 1 m")
        out["cell"] = c
    if d.get("rf") is not None:
        r = [float(v) for v in d["rf"]]
        if len(r) != 3 or r[2] <= 0 or r[1] < r[0] or r[0] <= 0:
            raise ValueError("optimize.rf needs [from, to, step] with 0 < from <= to and step > 0")
        out["rf"] = r
    if d.get("slope") is not None:
        sl = float(d["slope"])
        if not 10 <= sl < 90:
            raise ValueError("optimize.slope must be between 10 and 90 degrees")
        out["slope"] = sl
    if d.get("max_levels") is not None:
        out["max_levels"] = max(1, min(20, int(d["max_levels"])))
    if d.get("ground") is not None:
        g = str(d["ground"]).strip().lower()
        if g not in GROUNDS:
            raise ValueError(f"optimize.ground must be one of {', '.join(GROUNDS)}")
        out["ground"] = g
    if d.get("cap_iterations") is not None:
        out["cap_iterations"] = bool(d["cap_iterations"])
    if d.get("max_iterations") is not None:
        mi = int(d["max_iterations"])
        if mi < 1:
            raise ValueError("optimize.max_iterations must be at least 1")
        out["max_iterations"] = mi
    return out


def revenue_factors(rf: list[float]) -> list[float]:
    """Expand ``[from, to, step]`` to the list of revenue factors (at most 60)."""
    a, b, st = rf
    vals = [round(v, 4) for v in np.arange(a, b + st / 2, st)]
    if len(vals) > 60:
        raise ValueError(f"{len(vals)} revenue factors - use a larger step (60 at most)")
    return vals


def read_settings(project_file: str | Path, cfg: PlanConfig, bench_height: float = 10.0) -> dict:
    """Optimiser settings stored in a project YAML (``optimize:`` section), or the defaults."""
    import yaml

    with open(project_file, encoding="utf-8") as fh:
        d = yaml.safe_load(fh) or {}
    return settings_from_dict(d.get("optimize"), cfg, bench_height)


def write_settings(project_file: str | Path, settings: dict) -> None:
    """Store the optimiser settings as the ``optimize:`` section of a project YAML.

    Only that section is replaced (or appended); every other line, comments included, stays as it is.
    """
    path = Path(project_file)
    lines = path.read_text(encoding="utf-8").splitlines()
    out, skip = [], False
    for ln in lines:
        top = ln[:1] not in ("", " ", "\t", "#", "-")
        if top and ln.split(":")[0].strip() == "optimize":
            skip = True
            continue
        if skip and top:
            skip = False
        if not skip:
            out.append(ln)
    while out and not out[-1].strip():
        out.pop()
    c, r = settings["cell"], settings["rf"]
    out += ["optimize:                 # pit optimiser settings (app Optimise panel)",
            f"  cell: [{c[0]:g}, {c[1]:g}, {c[2]:g}]    # optimisation cell dx, dy, dz (m)",
            f"  rf: [{r[0]:g}, {r[1]:g}, {r[2]:g}]       # revenue factors from, to, step",
            f"  slope: {settings['slope']:g}               # overall slope angle (deg)",
            f"  max_levels: {int(settings.get('max_levels', 8))}",
            f"  cap_iterations: {'true' if settings.get('cap_iterations') else 'false'}     # stop the solver early?",
            f"  max_iterations: {int(settings.get('max_iterations', 10000))}    # iterations (augmenting paths) when capped",
            f"  ground: {settings.get('ground', 'optimise')}          # optimise = inputs.topography_optimise, pit = inputs.topography"]
    path.write_text("\n".join(out) + "\n", encoding="utf-8")


def floor_from_shell(shell: Grid, topo: Grid, near_xy: tuple[float, float] | None = None,
                     min_floor_cells: int = 4) -> tuple[list[list[float]], float]:
    """Pit floor polygon and floor RL taken from the bottom of an optimiser shell.

    The shell's pit areas are split into separate pits; the pit under ``near_xy`` (else the largest) is used.
    Its floor is the flat bottom of the shell, widened to the next level up if it is smaller than
    ``min_floor_cells`` cells.

    Returns:
        (floor polygon as ``[[x, y], ...]``, floor RL).
    """
    from scipy import ndimage
    from shapely.geometry import box
    from shapely.ops import unary_union

    pit = np.isfinite(shell.z) & np.isfinite(topo.z) & (shell.z < topo.z - 0.5)
    lab, n = ndimage.label(pit)
    if n == 0:
        raise ValueError("this shell has no pit")
    pick = 0
    if near_xy is not None:
        i = int(round((near_xy[0] - shell.x0) / shell.cell))
        j = int(round((near_xy[1] - shell.y0) / shell.cell))
        if 0 <= j < lab.shape[0] and 0 <= i < lab.shape[1]:
            pick = int(lab[j, i])
    if pick == 0:
        pick = int(np.argmax(np.bincount(lab.ravel())[1:])) + 1
    comp = lab == pick
    zc = np.where(comp, shell.z, np.inf)
    levels = np.unique(np.round(zc[comp], 2))
    floor_rl = float(levels[0])
    cells = comp & (zc <= levels[0] + 0.01)
    for lv in levels[1:]:
        if cells.sum() >= min_floor_cells:
            break
        cells = comp & (zc <= lv + 0.01)
    jj, ii = np.nonzero(cells)
    h = shell.cell / 2
    xs, ys = shell.x0 + ii * shell.cell, shell.y0 + jj * shell.cell
    poly = unary_union([box(x - h, y - h, x + h, y + h) for x, y in zip(xs, ys, strict=True)])
    poly = poly.buffer(h).buffer(-h).simplify(shell.cell * 0.75)
    if poly.geom_type != "Polygon":
        poly = max(getattr(poly, "geoms", [poly]), key=lambda g: g.area)
    if poly.is_empty or len(poly.exterior.coords) < 4:
        poly = unary_union([box(x - h, y - h, x + h, y + h) for x, y in zip(xs, ys, strict=True)]).convex_hull
    pts = [[round(float(x), 2), round(float(y), 2)] for x, y in list(poly.exterior.coords)[:-1]]
    return pts, floor_rl


# --------------------------------------------------------------------------------------- command line


def _write_shell_csv(g: Grid, topo: Grid, path: Path) -> None:
    """Write only the cells inside the pit (below the topography); other cells read back as NaN = not mined."""
    pit = g.like(np.where(g.z < topo.z - 0.01, g.z, np.nan))
    pit.to_points().to_csv(path, index=False, float_format="%.2f")


def write_results(table: pd.DataFrame, shells: dict[float, Grid], topo: Grid, out: str | Path, stem: str) -> list[Path]:
    """Write the pit-by-pit table and one pit-only CSV per shell. Returns the written paths."""
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    t = table.copy()
    if "shell" not in t:
        t.insert(0, "shell", range(1, len(t) + 1))
    paths = [out / f"{stem}_pit_by_pit.csv"]
    t.to_csv(paths[0], index=False)
    for n, (rf, g) in enumerate(shells.items(), 1):
        paths.append(out / f"{stem}_shell_{n:02d}_rf{rf:.2f}.csv")
        _write_shell_csv(g, topo, paths[-1])
    return paths


def main(argv: list[str] | None = None) -> None:
    from .project import load_project

    ap = argparse.ArgumentParser(prog="geomineplan optimize", description="Nested optimal pits (exact min-cut).")
    ap.add_argument("project", help="project YAML (inputs + plan)")
    ap.add_argument("--output", required=True, help="output folder")
    ap.add_argument("--rf", nargs=3, type=float, default=None, metavar=("FROM", "TO", "STEP"),
                    help="revenue factors (default: project optimize.rf, else 0.5 1.5 0.1)")
    ap.add_argument("--cell", nargs=3, type=float, default=None, metavar=("DX", "DY", "DZ"),
                    help="optimisation cell (default: project optimize.cell, else 10 10 <bench height>)")
    ap.add_argument("--slope", type=float, default=None, help="overall slope angle (default: project optimize.slope, "
                                                              "else geotech overall_max)")
    ap.add_argument("--levels", type=int, default=None, help="max levels in the slope pattern (default 8)")
    ap.add_argument("--max-iterations", type=int, default=None,
                    help="cap the solver at this many iterations (default: project optimize: settings, else no cap)")
    ap.add_argument("--no-cap", action="store_true", help="solve to the exact optimum even if the project sets a cap")
    ap.add_argument("--export-rf", type=float, default=None, metavar="RF",
                    help="also write the block model with pit_class (ORE/WASTE/OUT/MINED) and the shell as grid, "
                         "DXF and OBJ for this revenue factor (e.g. 1)")
    ap.add_argument("--design-rf", type=float, default=None, metavar="RF",
                    help="also design a pit from this shell (benches, berms, roads from the project design:, minimum "
                         "width from plan min_mining_width) and write it as grid, .tridb, DXF and OBJ")
    ap.add_argument("--ground", choices=GROUNDS, default=None,
                    help="topography: optimise = inputs.topography_optimise (default when present), pit = inputs.topography")
    a = ap.parse_args(argv)
    p = load_project(a.project)
    cfg = p.config
    st = read_settings(a.project, cfg, float(p.design.bench_height if p.design else 10.0))
    cell = tuple(a.cell) if a.cell else tuple(st["cell"])
    rfs = revenue_factors(a.rf if a.rf else st["rf"])
    for extra in (a.export_rf, a.design_rf):
        if extra is not None and round(extra, 4) not in rfs:
            rfs = sorted(rfs + [round(extra, 4)])
    slope = a.slope if a.slope else st["slope"]
    levels = a.levels if a.levels else st["max_levels"]
    cap = None if a.no_cap else (a.max_iterations or (st["max_iterations"] if st["cap_iterations"] else None))
    out = Path(a.output)
    out.mkdir(parents=True, exist_ok=True)
    topo, used = ground_topography(p, a.ground or st["ground"])
    print(f"ground: {used} topography, {topo.cell:g} m cells, {topo.shape[1]} x {topo.shape[0]}")
    table, shells, m = nested_pits(p.blocks, topo, cfg, rfs, cell, slope, levels, verbose=True, max_iterations=cap)
    if not table.finished.all():
        print(f"NOTE: the iteration cap ({cap}) stopped {int((~table.finished).sum())} shell(s) before the optimum "
              "- see gap_at_rf in the table")
    stem = (p.name or "pit").split(" ")[0].replace("/", "_")
    write_results(table, shells, topo, out, stem)
    if a.export_rf is not None:
        row = table.loc[(table.rf - a.export_rf).abs() < 1e-6].iloc[0]
        r = export_shell(p.blocks, m, round(a.export_rf, 4), topo, cfg, out, stem, shell_attributes(row, cfg))
        print(f"rf {a.export_rf:.2f} blocks: " + ", ".join(f"{k} {v:,}" for k, v in r["counts"].items()))
        for q in r["paths"]:
            print("wrote", q)
    if a.design_rf is not None:
        from .evaluate import evaluate_surface
        from .shelldesign import ShellDesignParams, design_from_shell, export_design

        d = p.design
        prm = ShellDesignParams(d.bench_height, d.batter, d.berm, d.ramp_width, d.ramp_grade, cfg.min_mining_width)
        surf, info = design_from_shell(shells[round(a.design_rf, 4)], p.topo, prm)
        ev = evaluate_surface(surf, p.topo, p.blocks, cfg, prm.bench_height,
                            exclude_mined="mined" if "mined" in p.blocks.columns else None)
        print(f"design from rf {a.design_rf:.2f}: {info['pits']} pit(s), {info['benches']} benches, road "
              f"{info['road_m'] / 1000:.1f} km; ore {ev['ore_t'] / 1e6:.3f} Mt @ {ev['grade']:.3f}, waste "
              f"{ev['waste_t'] / 1e6:.2f} Mt, margin {ev['margin'] / 1e6:.1f} M {cfg.currency}")
        for q in export_design(surf, p.topo, out, f"{stem}_rf{a.design_rf:.2f}"):
            print("wrote", q)
    far = table[table.columns_beyond_topo > 0]
    if len(far):
        print(f"WARNING: {len(far)} shell(s) reach past the topography (from rf {far.rf.min():.2f}); there the edge "
              "elevation was carried on - use a topography that covers the whole pit for final numbers")
    print(f"optimisation grid {m.shape[2]} x {m.shape[1]} x {m.shape[0]} cells of {m.cell}; wrote {len(shells)} shells to {out}")


if __name__ == "__main__":
    main()
