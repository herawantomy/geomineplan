"""Evaluate a pit design: tonnes, grade, revenue, cost, and a red / yellow / green status per wall.

Economics per block: revenue per tonne = sum over paid elements of contained metal x price x recovery x
(1 - selling cost). A mined block is **ore** when its revenue per tonne exceeds processing + G&A (the marginal
cut-off: mining is already paid inside the pit); otherwise it is waste. Ore tonnes get mining recovery and
dilution (zero grade). Mining cost per tonne grows by ``mining_cost_per_bench`` for every bench below the
topography above the block.

Wall status (each floor edge is one wall):

* **Safety** - batter, inter-ramp and overall angle against the allowable angles of the wall's geotechnical
  domain, and berm against the minimum berm. Within ``tolerance_deg`` below a limit = yellow; above = red.
* **Productivity** - the wall's own cash margin: the ore and waste in the wedge of pit behind that wall.
  Margin above ``margin_yellow`` x revenue = green, within +/- that band = yellow, below = red.

The worst of the two is the wall's overall status.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd
from shapely.geometry import Point

from .config import PlanConfig
from .design import PitDesign, build_pit_surface
from .grid import Grid

OZ = 31.1035
STATUS_ORDER = {"green": 0, "yellow": 1, "red": 2}


def _worst(*s: str) -> str:
    return max(s, key=lambda v: STATUS_ORDER[v])


def angle_status(value: float, limit: float, tol: float) -> str:
    """Green when ``value <= limit - tol``, yellow up to ``limit``, red above."""
    if not np.isfinite(value):
        return "yellow"
    return "green" if value <= limit - tol else ("yellow" if value <= limit else "red")


def berm_status(value: float, minimum: float, tol: float) -> str:
    """Green when ``value >= minimum``, yellow down to ``minimum * (1 - tol)``, red below."""
    return "green" if value >= minimum else ("yellow" if value >= minimum * (1 - tol) else "red")


def margin_status(margin: float, revenue: float, band: float) -> str:
    """Green above ``band * revenue``, yellow within +/- that band, red below (red if all cost, no revenue)."""
    ref = max(abs(revenue), 1.0)
    return "green" if margin > band * ref else ("yellow" if margin >= -band * ref else "red")


@dataclass
class Evaluation:
    """Result of :func:`evaluate`.

    Attributes:
        design: the evaluated design.
        pit: pit surface grid (topography outside the pit).
        fields: per-cell arrays from :func:`~geomineplan.design.build_pit_surface`.
        summary: totals (tonnes, grade, metal, revenue, costs, margin, strip ratio, overall status).
        benches: one row per bench above the floor.
        walls: one row per wall (floor edge) with geometry, checks and statuses.
        floor_checks: checks that apply to the whole pit (floor width, ramp).
        blocks: mined part of every touched block (tonnes, class, value).
    """

    design: PitDesign
    pit: Grid
    fields: dict[str, np.ndarray]
    summary: dict[str, float | str]
    benches: pd.DataFrame
    walls: pd.DataFrame
    floor_checks: pd.DataFrame
    blocks: pd.DataFrame = field(repr=False, default_factory=pd.DataFrame)


# --------------------------------------------------------------------------------------- blocks and economics


def _nearest_index(grid: Grid, x: np.ndarray, y: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    i = np.round((x - grid.x0) / grid.cell).astype(int)
    j = np.round((y - grid.y0) / grid.cell).astype(int)
    ok = (i >= 0) & (j >= 0) & (i < grid.shape[1]) & (j < grid.shape[0])
    return np.clip(i, 0, grid.shape[1] - 1), np.clip(j, 0, grid.shape[0] - 1), ok


def revenue_per_tonne(blocks: pd.DataFrame, cfg: PlanConfig, dilution: float = 0.0) -> np.ndarray:
    """Net revenue per tonne of each block (after recovery and selling cost)."""
    rev = np.zeros(len(blocks))
    for c in cfg.commodities:
        g = blocks[c.column].to_numpy(float) / (1.0 + dilution)
        metal = g / OZ if c.unit == "g/t" else g / 100.0
        rev += np.nan_to_num(metal) * c.price * c.recovery * (1.0 - c.selling_cost)
    return rev


def mined_blocks(blocks: pd.DataFrame, pit: Grid, topo: Grid, cfg: PlanConfig) -> pd.DataFrame:
    """Mined fraction and tonnes of every block cut by the pit.

    Returns:
        The touched blocks with ``frac``, ``tonnes``, ``depth_benches`` (benches of rock above) columns.
    """
    x, y, z = (blocks[c].to_numpy(float) for c in ("x", "y", "z"))
    dz = blocks["dz"].to_numpy(float) if "dz" in blocks else np.full(len(blocks), 1.0)
    i, j, ok = _nearest_index(pit, x, y)
    zp, zt = pit.z[j, i], topo.z[j, i]
    top, bot = np.minimum(zt, z + dz / 2), np.maximum(zp, z - dz / 2)
    frac = np.where(ok, np.clip(top - bot, 0.0, None) / dz, 0.0)
    frac = np.nan_to_num(frac)
    m = frac > 0
    out = blocks.loc[m].copy()
    vol = (out["dx"] * out["dy"] * out["dz"]).to_numpy(float)
    out["frac"] = frac[m]
    out["tonnes"] = vol * out[cfg.density_column].to_numpy(float) * out["frac"].to_numpy()
    out["depth_m"] = np.nan_to_num(zt[m] - out["z"].to_numpy(float))
    return out


def _economics(ore_t: float, waste_t: float, revenue: float, depth_cost: float, cfg: PlanConfig) -> dict[str, float]:
    proc = ore_t * cfg.ore_cost()
    mining = ore_t * cfg.mining_cost_ore + waste_t * cfg.mining_cost_waste + depth_cost
    return {"revenue": revenue, "processing_cost": ore_t * cfg.processing_cost, "ga_cost": ore_t * cfg.ga_cost,
            "mining_cost": mining, "total_cost": proc + mining, "margin": revenue - proc - mining}


def ebitda_lines(margin: float, revenue: float, ore_t: float, cfg: PlanConfig) -> dict[str, float]:
    """EBITDA of a plan from its margin: margin - royalty - other ore cost - fixed opex.

    Royalty, other ore cost and fixed opex are EBITDA settings only (default 0): they do not change which blocks are
    ore, the optimiser or the margin. No capital, depreciation, interest or tax.
    """
    royalty = revenue * cfg.royalty
    other = ore_t * cfg.other_cost_ore
    e = margin - royalty - other - cfg.fixed_cost
    return {"royalty": royalty, "other_cost": other, "fixed_cost": float(cfg.fixed_cost), "ebitda": e,
            "ebitda_margin_pct": 100.0 * e / revenue if revenue else float("nan")}


def _block_classes(mb: pd.DataFrame, cfg: PlanConfig) -> pd.DataFrame:
    mb = mb.copy()
    rev_t = revenue_per_tonne(mb, cfg, cfg.dilution)
    mb["revenue_t"] = rev_t
    mb["is_ore"] = rev_t > cfg.ore_cost()
    mb["ore_t"] = np.where(mb.is_ore, mb.tonnes * cfg.mining_recovery * (1 + cfg.dilution), 0.0)
    mb["waste_t"] = mb.tonnes - np.where(mb.is_ore, mb.tonnes * cfg.mining_recovery, 0.0)
    mb["revenue"] = mb.ore_t * mb.revenue_t
    return mb


def _ore_only_waste(pit: Grid, topo: Grid, mb: pd.DataFrame, mask: np.ndarray | None, cfg: PlanConfig) -> tuple[float, float]:
    """Waste tonnes and their depth cost for an ore-only model: pit volume not taken by ore shells."""
    thick = np.nan_to_num(np.clip(topo.z - pit.z, 0.0, None))
    if mask is not None:
        thick = np.where(mask, thick, 0.0)
    pit_vol = float(thick.sum() * pit.cell ** 2)
    shell_vol = float(mb.tonnes.sum() / cfg.ore_density) if len(mb) else 0.0
    rock_t = max(pit_vol - shell_vol, 0.0) * cfg.waste_density
    depth_cost = float((thick * thick / 2.0).sum() * pit.cell ** 2 * cfg.waste_density
                       * cfg.mining_cost_per_bench / max(1.0, 1.0))
    return rock_t, depth_cost


# --------------------------------------------------------------------------------------- walls


def _wall_rows(design: PitDesign, pit: Grid, topo: Grid, fields: dict[str, np.ndarray], mb: pd.DataFrame,
               cfg: PlanConfig, waste_by_edge: dict[int, tuple[float, float]]) -> pd.DataFrame:
    poly = design.polygon()
    ring = np.asarray(poly.exterior.coords)
    rows = []
    H = design.bench_height
    dz = fields["design_z"]
    design_grid = Grid(pit.x0, pit.y0, pit.cell, np.where(np.isfinite(dz), dz, np.nan))
    for e in range(len(ring) - 1):
        p0, p1 = ring[e], ring[e + 1]
        mid = (p0 + p1) / 2
        t = p1 - p0
        length = float(np.hypot(*t))
        n = np.array([t[1], -t[0]]) / max(length, 1e-9)
        if poly.contains(Point(*(mid + n * 0.5))):
            n = -n
        az = float(np.degrees(np.arctan2(n[0], n[1])) % 360)
        batter, berm, ramp = (v[0] for v in design.wall_parameters(np.array([az])))
        ira = design.inter_ramp_angle(batter, berm)
        # march outward from the wall middle to the crest (where the design reaches topography)
        step = pit.cell / 2
        ds = np.arange(step, 4000.0, step)
        px, py = mid[0] + n[0] * ds, mid[1] + n[1] * ds
        w = design.bench_width(np.full(ds.shape, batter), np.full(ds.shape, berm), np.full(ds.shape, ramp))
        k = np.floor(ds / w)
        r = ds - k * w
        face = H / np.tan(np.radians(batter))
        zd = design.floor_rl + k * H + np.minimum(r, face) * np.tan(np.radians(batter))
        # where the designed surface is on the grid (it includes the spiral road), measure along it instead
        zg = design_grid.sample(px, py)
        zd = np.where(np.isfinite(zg), zg, zd)
        zt = topo.sample(px, py)
        hit = np.nonzero(zd >= zt)[0]
        if len(hit) and np.isfinite(zt[hit[0]]):
            crest_d, crest_z = float(ds[hit[0]]), float(zt[hit[0]])
            height = crest_z - design.floor_rl
            overall = float(np.degrees(np.arctan2(height, crest_d))) if height > 0 else 0.0
        else:
            crest_d = crest_z = height = overall = float("nan")
        domain = "default"
        if cfg.domain_column in mb.columns and len(mb):
            near = mb[(mb["_edge"] == e)]
            if len(near):
                domain = str(near[cfg.domain_column].mode().iloc[0])
        lim = cfg.domain(domain)
        s_batter = angle_status(batter, lim.batter_max, cfg.tolerance_deg)
        s_ira = angle_status(ira, lim.ira_max, cfg.tolerance_deg)
        s_overall = angle_status(overall, lim.overall_max, cfg.tolerance_deg) if np.isfinite(overall) else "green"
        s_berm = berm_status(berm, lim.berm_min, cfg.tolerance_berm)
        safety = _worst(s_batter, s_ira, s_overall, s_berm)
        wb = mb[mb["_edge"] == e] if len(mb) else mb
        ore_t = float(wb.ore_t.sum()) if len(wb) else 0.0
        rev = float(wb.revenue.sum()) if len(wb) else 0.0
        waste_t, depth_cost = waste_by_edge.get(e, (0.0, 0.0))
        if cfg.block_model_type == "full" and len(wb):
            waste_t = float(wb.waste_t.sum())
            depth_cost = float(((wb.ore_t + wb.waste_t) * wb.depth_m / H * cfg.mining_cost_per_bench).sum())
        eco = _economics(ore_t, waste_t, rev, depth_cost, cfg)
        prod = margin_status(eco["margin"], rev, cfg.margin_yellow)
        rows.append({
            "wall": e + 1, "x0": p0[0], "y0": p0[1], "x1": p1[0], "y1": p1[1], "length_m": length,
            "azimuth": az, "domain": domain, "batter": batter, "berm": berm, "ramp": bool(ramp),
            "ira": ira, "overall": overall, "height_m": height, "crest_distance_m": crest_d, "crest_z": crest_z,
            "batter_max": lim.batter_max, "ira_max": lim.ira_max, "overall_max": lim.overall_max,
            "berm_min": lim.berm_min, "ore_t": ore_t, "waste_t": waste_t, "revenue": rev,
            "cost": eco["total_cost"], "margin": eco["margin"],
            "safety": safety, "productivity": prod, "status": _worst(safety, prod),
            "safety_reason": ", ".join(f"{k} {s}" for k, s in (("batter", s_batter), ("IRA", s_ira),
                                                               ("overall", s_overall), ("berm", s_berm)) if s != "green"),
        })
    return pd.DataFrame(rows)


def touches_edge(mask: np.ndarray, ground: np.ndarray) -> bool:
    """True when the cells in ``mask`` reach the edge of the topography grid or a cell with no topography, i.e.
    the pit (or shell) would carry on beyond the ground the project has and is cut there."""
    if not mask.any():
        return False
    if mask[0].any() or mask[-1].any() or mask[:, 0].any() or mask[:, -1].any():
        return True
    hole = ~np.isfinite(ground)
    if not hole.any():
        return False
    near = hole.copy()
    near[1:] |= hole[:-1]
    near[:-1] |= hole[1:]
    near[:, 1:] |= hole[:, :-1]
    near[:, :-1] |= hole[:, 1:]
    return bool((mask & near).any())


def _edge_check(in_pit: np.ndarray, ground: np.ndarray) -> dict[str, str] | None:
    if not touches_edge(in_pit, ground):
        return None
    return {"check": "topography edge", "value": "pit reaches it", "status": "yellow",
            "note": "the pit carries on beyond the topography and is cut there: tonnes and costs beyond are missing "
                    "(use a topography that covers the whole pit)"}


def _floor_checks(design: PitDesign, cfg: PlanConfig) -> pd.DataFrame:
    poly = design.polygon()
    rows = []
    shrunk = poly.buffer(-cfg.min_mining_width / 2)
    rows.append({"check": "floor width", "value": f"{cfg.min_mining_width:g} m fleet width",
                 "status": "green" if not shrunk.is_empty else "red",
                 "note": "floor fits the minimum mining width" if not shrunk.is_empty else "floor narrower than the minimum mining width"})
    if design.ramp_width > 0:
        g = design.ramp_grade
        rows.append({"check": "ramp grade", "value": f"{g:g} %",
                     "status": "green" if g <= cfg.ramp_grade_max else ("yellow" if g <= cfg.ramp_grade_max + 2 else "red"),
                     "note": f"limit {cfg.ramp_grade_max:g} %"})
        two_way, one_way = 3.5 * cfg.truck_width, 2.0 * cfg.truck_width
        w = design.ramp_width
        rows.append({"check": "ramp width", "value": f"{w:g} m",
                     "status": "green" if w >= two_way else ("yellow" if w >= one_way else "red"),
                     "note": f"two-way needs {two_way:g} m, one-way {one_way:g} m ({cfg.truck_width:g} m truck)"})
    return pd.DataFrame(rows)


# --------------------------------------------------------------------------------------- main entry


def evaluate(design: PitDesign, topo: Grid, blocks: pd.DataFrame, cfg: PlanConfig) -> Evaluation:
    """Build the pit for ``design`` and evaluate tonnes, economics and wall statuses.

    Args:
        design: the pit design.
        topo: topography grid.
        blocks: block model with ``x, y, z, dx, dy, dz``, the density column and the commodity grade columns.
        cfg: planning parameters.

    Returns:
        The :class:`Evaluation`.

    Raises:
        ValueError: missing block-model columns or an invalid floor polygon.
    """
    need = {"x", "y", "z", "dx", "dy", "dz", cfg.density_column} | {c.column for c in cfg.commodities}
    missing = sorted(need - set(blocks.columns))
    if missing:
        raise ValueError(f"block model is missing columns: {', '.join(missing)}")
    pit_full, fields_full = build_pit_surface(design, topo)
    # all totals only need the cells the pit cuts (plus one cell): fast on fine grids
    pit, topo_c, fields = _crop_to_pit(pit_full, topo, fields_full)
    full_topo, topo = topo, topo_c
    mb = mined_blocks(blocks, pit, topo, cfg)
    mb = _block_classes(mb, cfg) if len(mb) else mb.assign(ore_t=[], waste_t=[], revenue=[], is_ore=[], revenue_t=[])
    if len(mb):
        i, j, _ = _nearest_index(pit, mb.x.to_numpy(float), mb.y.to_numpy(float))
        mb["_edge"] = fields["edge"][j, i]
    else:
        mb["_edge"] = []
    H = design.bench_height
    ore_t = float(mb.ore_t.sum()) if len(mb) else 0.0
    revenue = float(mb.revenue.sum()) if len(mb) else 0.0
    waste_by_edge: dict[int, tuple[float, float]] = {}
    if cfg.block_model_type == "ore_only":
        waste_t, depth_cost = _ore_only_waste(pit, topo, mb, None, cfg)
        sub_t = float(mb.waste_t.sum()) if len(mb) else 0.0
        waste_t += sub_t
        depth_cost = depth_cost / H
        for e in np.unique(fields["edge"][fields["in_pit"]]):
            sel = mb[mb["_edge"] == e] if len(mb) else mb
            wt, dc = _ore_only_waste(pit, topo, sel, fields["in_pit"] & (fields["edge"] == e), cfg)
            waste_by_edge[int(e)] = (wt + (float(sel.waste_t.sum()) if len(sel) else 0.0), dc / H)
        depth_cost += float((mb.ore_t * mb.depth_m / H * cfg.mining_cost_per_bench).sum()) if len(mb) else 0.0
    else:
        waste_t = float(mb.waste_t.sum()) if len(mb) else 0.0
        depth_cost = float(((mb.ore_t + mb.waste_t) * mb.depth_m / H * cfg.mining_cost_per_bench).sum()) if len(mb) else 0.0
    eco = _economics(ore_t, waste_t, revenue, depth_cost, cfg)
    main = cfg.commodities[0]
    ore = mb[mb.is_ore] if len(mb) else mb
    grade = float((ore.ore_t * ore[main.column] / (1 + cfg.dilution)).sum() / ore_t) if ore_t > 0 else 0.0
    metal = ore_t * grade / OZ if main.unit == "g/t" else ore_t * grade / 100.0
    walls = _wall_rows(design, pit, full_topo, fields, mb, cfg, waste_by_edge)
    floor = _floor_checks(design, cfg)
    edge = _edge_check(fields_full["in_pit"], full_topo.z)
    if edge is not None:
        floor = pd.concat([floor, pd.DataFrame([edge])], ignore_index=True)
    statuses = list(walls.status) + list(floor.status)
    benches = _bench_table(design, pit, topo, mb, cfg)
    summary: dict[str, float | str] = {
        "design": design.name, "floor_rl": design.floor_rl,
        "pit_depth_m": float(np.nanmax(topo.z[fields["in_pit"]]) - design.floor_rl) if fields["in_pit"].any() else 0.0,
        "ore_t": ore_t, "grade": grade, "grade_unit": main.unit, "metal": metal,
        "metal_unit": "oz" if main.unit == "g/t" else "t",
        "recovered_metal": metal * main.recovery, "waste_t": waste_t,
        "strip_ratio": waste_t / ore_t if ore_t > 0 else float("inf"),
        **eco, **ebitda_lines(eco["margin"], eco["revenue"], ore_t, cfg), "currency": cfg.currency,
        "cost_per_t_ore": eco["total_cost"] / ore_t if ore_t > 0 else float("nan"),
        "walls_red": int((walls.status == "red").sum()), "walls_yellow": int((walls.status == "yellow").sum()),
        "walls_green": int((walls.status == "green").sum()),
        "overall_status": _worst(*statuses) if statuses else "green",
    }
    return Evaluation(design, pit_full, fields_full, summary, benches, walls, floor,
                      mb.drop(columns=["_edge"], errors="ignore"))


def _crop_to_pit(pit: Grid, topo: Grid, fields: dict[str, np.ndarray]) -> tuple[Grid, Grid, dict[str, np.ndarray]]:
    """Pit, topography and fields cut to the bounding box of the pit cells (one cell of margin)."""
    m = fields["in_pit"]
    if not m.any():
        return pit, topo, fields
    jj, ii = np.nonzero(m)
    j0, j1 = max(int(jj.min()) - 1, 0), min(int(jj.max()) + 2, m.shape[0])
    i0, i1 = max(int(ii.min()) - 1, 0), min(int(ii.max()) + 2, m.shape[1])
    win = (slice(j0, j1), slice(i0, i1))
    x0, y0 = topo.x0 + i0 * topo.cell, topo.y0 + j0 * topo.cell
    return (Grid(x0, y0, pit.cell, pit.z[win]), Grid(x0, y0, topo.cell, topo.z[win]),
            {k: v[win] for k, v in fields.items()})


def _bench_table(design: PitDesign, pit: Grid, topo: Grid, mb: pd.DataFrame, cfg: PlanConfig) -> pd.DataFrame:
    H = design.bench_height
    zt, zp = topo.z, pit.z
    top = np.nanmax(zt[zp < zt - 1e-6]) if np.any(zp < zt - 1e-6) else design.floor_rl
    nb = int(np.ceil((top - design.floor_rl) / H))
    rows = []
    main = cfg.commodities[0]
    for b in range(nb):
        lo, hi = design.floor_rl + b * H, design.floor_rl + (b + 1) * H
        thick = np.nan_to_num(np.clip(np.minimum(zt, hi) - np.maximum(zp, lo), 0.0, None))
        vol = float(thick.sum() * pit.cell ** 2)
        sel = mb[(mb.z >= lo) & (mb.z < hi)] if len(mb) else mb
        ore_t = float(sel.ore_t.sum()) if len(sel) else 0.0
        if cfg.block_model_type == "ore_only":
            shell_vol = float(sel.tonnes.sum() / cfg.ore_density) if len(sel) else 0.0
            waste_t = max(vol - shell_vol, 0.0) * cfg.waste_density + (float(sel.waste_t.sum()) if len(sel) else 0.0)
        else:
            waste_t = float(sel.waste_t.sum()) if len(sel) else 0.0
        ore = sel[sel.is_ore] if len(sel) else sel
        grade = float((ore.ore_t * ore[main.column] / (1 + cfg.dilution)).sum() / ore_t) if ore_t > 0 else 0.0
        rev = float(sel.revenue.sum()) if len(sel) else 0.0
        eco = _economics(ore_t, waste_t, rev, 0.0, cfg)
        rows.append({"bench": b + 1, "from_rl": lo, "to_rl": hi, "volume_m3": vol, "ore_t": ore_t, "grade": grade,
                     "waste_t": waste_t, "strip_ratio": waste_t / ore_t if ore_t > 0 else float("inf"),
                     "revenue": rev, "cost": eco["total_cost"], "margin": eco["margin"]})
    return pd.DataFrame(rows)


def evaluate_surface(surface: Grid, topo: Grid, blocks: pd.DataFrame, cfg: PlanConfig,
                     bench_height: float = 10.0, exclude_mined: str | None = None) -> dict[str, float | str]:
    """Tonnes and economics between topography and any pit surface (e.g. an optimiser shell or a survey).

    Args:
        surface: pit surface on any grid; resampled to the topography grid; NaN = not mined.
        topo: topography grid.
        blocks: block model (as for :func:`evaluate`).
        cfg: planning parameters.
        bench_height: bench height for the depth-dependent mining cost (m).
        exclude_mined: optional block-model column; blocks with a value >= 0.5 are already mined and skipped.

    Returns:
        Summary totals like :attr:`Evaluation.summary` (no wall checks).
    """
    gx, gy = topo.mesh()
    s = surface.sample(gx.ravel(), gy.ravel()).reshape(gx.shape)
    pit = topo.like(np.where(np.isnan(s), topo.z, np.fmin(s, topo.z)))
    b = blocks if exclude_mined is None else blocks[blocks[exclude_mined] < 0.5]
    mb = mined_blocks(b, pit, topo, cfg)
    mb = _block_classes(mb, cfg) if len(mb) else mb.assign(ore_t=[], waste_t=[], revenue=[], is_ore=[], revenue_t=[])
    ore_t = float(mb.ore_t.sum()) if len(mb) else 0.0
    revenue = float(mb.revenue.sum()) if len(mb) else 0.0
    if cfg.block_model_type == "ore_only":
        waste_t, dc = _ore_only_waste(pit, topo, mb, None, cfg)
        waste_t += float(mb.waste_t.sum()) if len(mb) else 0.0
        depth_cost = dc / bench_height
    else:
        waste_t = float(mb.waste_t.sum()) if len(mb) else 0.0
        depth_cost = float(((mb.ore_t + mb.waste_t) * mb.depth_m / bench_height * cfg.mining_cost_per_bench).sum()) if len(mb) else 0.0
    eco = _economics(ore_t, waste_t, revenue, depth_cost, cfg)
    main = cfg.commodities[0]
    ore = mb[mb.is_ore] if len(mb) else mb
    grade = float((ore.ore_t * ore[main.column] / (1 + cfg.dilution)).sum() / ore_t) if ore_t > 0 else 0.0
    metal = ore_t * grade / OZ if main.unit == "g/t" else ore_t * grade / 100.0
    return {"ore_t": ore_t, "grade": grade, "metal": metal, "recovered_metal": metal * main.recovery,
            "waste_t": waste_t, "strip_ratio": waste_t / ore_t if ore_t > 0 else float("inf"), **eco,
            **ebitda_lines(eco["margin"], eco["revenue"], ore_t, cfg)}


def evaluate_pits(designs: list[PitDesign], topo: Grid, blocks: pd.DataFrame, cfg: PlanConfig, selected: int = 0,
                  cache: dict | None = None) -> tuple[Evaluation, list[Evaluation]]:
    """Evaluate several pits of one project together.

    Every pit is evaluated on its own (walls, floor checks, its own tonnes); the totals come from the combined pit
    surface (the lowest of all pits in every cell), so ground shared by two pits that overlap is counted once.

    Args:
        designs: the pit designs (at least one).
        topo, blocks, cfg: as for :func:`evaluate`.
        selected: index of the pit whose walls, floor checks and benches go into the result.
        cache: optional dict kept between calls; pits whose design and parameters did not change are reused.

    Returns:
        ``(combined, per_pit)``: ``combined`` is the selected pit's :class:`Evaluation` with the combined pit
        surface and totals in ``summary`` (plus ``summary["pits"]``, one row per pit); ``per_pit`` holds each
        pit's own evaluation. With one pit, ``combined`` is simply that pit's evaluation.
    """
    import json
    from dataclasses import asdict

    if not designs:
        raise ValueError("a project needs at least one pit")
    selected = min(max(int(selected), 0), len(designs) - 1)
    evs = []
    ckey = json.dumps(asdict(cfg), sort_keys=True, default=str)
    for d in designs:
        key = (json.dumps(asdict(d), sort_keys=True, default=str), ckey, id(blocks), id(topo))
        ev = cache.get(key) if cache is not None else None
        if ev is None:
            ev = evaluate(d, topo, blocks, cfg)
            if cache is not None:
                if len(cache) > 4 * len(designs) + 8:
                    cache.clear()
                cache[key] = ev
        evs.append(ev)
    if len(evs) == 1:                      # a copy: callers may add checks to it, the cached one stays as it is
        e = evs[0]
        return Evaluation(e.design, e.pit, e.fields, dict(e.summary), e.benches, e.walls, e.floor_checks.copy(), e.blocks), evs
    z = evs[0].pit.z.copy()
    for ev in evs[1:]:
        z = np.fmin(z, ev.pit.z)
    pit = topo.like(z)
    sel = evs[selected]
    tot = evaluate_surface(pit, topo, blocks, cfg, designs[selected].bench_height)
    rows = []
    for d, ev in zip(designs, evs, strict=True):
        s = ev.summary
        rows.append({"name": d.name, "floor_rl": d.floor_rl, "ore_t": s["ore_t"], "grade": s["grade"],
                     "waste_t": s["waste_t"], "strip_ratio": s["strip_ratio"], "margin": s["margin"],
                     "ebitda": s["ebitda"], "overall_status": s["overall_status"]})
    summary = dict(sel.summary)
    summary.update({k: v for k, v in tot.items() if k in summary or k in ("ebitda", "ebitda_margin_pct")})
    ore_t = summary["ore_t"]
    summary["cost_per_t_ore"] = summary["total_cost"] / ore_t if ore_t > 0 else float("nan")
    summary["pit_depth_m"] = max(float(ev.summary["pit_depth_m"]) for ev in evs)
    for c in ("walls_red", "walls_yellow", "walls_green"):
        summary[c] = int(sum(int(ev.summary[c]) for ev in evs))
    summary["overall_status"] = _worst(*(ev.summary["overall_status"] for ev in evs))
    summary["pits"] = rows
    summary["selected"] = selected
    combined = Evaluation(sel.design, pit, sel.fields, summary, sel.benches, sel.walls, sel.floor_checks.copy(), sel.blocks)
    return combined, evs
