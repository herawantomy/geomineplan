"""Underground stopes: geometry, tonnes and grade, Mathews stability, pillars and money, per stope.

A stope is a box that leans with the orebody (a sheared prism), set by its centre, strike, dip, strike length,
vertical height and true width:

* ``s`` runs along strike (azimuth ``strike``, degrees clockwise from north);
* the stope dips at ``dip`` towards ``strike + 90`` (right-hand rule); the hanging wall (HW) is on that side;
* the HW and footwall (FW) faces are parallel planes ``width`` apart (true thickness, normal to the faces);
* the back (roof) and floor are horizontal, ``height`` apart.

Material in a stope: the design shape plus overbreak (ELOS, equivalent linear overbreak/slough) on the HW and FW,
times mining recovery. All of it goes to the mill (non-selective). For ore-only block models the stope volume not
filled by ore shells is waste at ``waste_density`` and zero grade.

Stability uses the Mathews stability graph: for each surface the hydraulic radius HR = area / perimeter is
compared with limits that depend on the stability number N' = Q' x A x B x C (C = 8 - 6 cos(surface dip); 2 for
the back). The default limit lines are power-law fits read off the extended Mathews graph - approximate; replace
them with your site's calibrated lines.
"""

from __future__ import annotations

import copy
from dataclasses import asdict, dataclass, field
from typing import Any

import numpy as np
import pandas as pd

from .config import PlanConfig
from .evaluate import OZ, STATUS_ORDER, ebitda_lines, margin_status, revenue_per_tonne, split_royalty
from .grid import Grid

SURFACES = ("hw", "fw", "end", "back")


def _worst(*s: str) -> str:
    return max(s, key=lambda v: STATUS_ORDER[v]) if s else "green"


@dataclass
class StopeConfig:
    """Underground parameters (the economics also use the plan's prices, recoveries, processing and G&A).

    Attributes:
        stoping_cost: drill, blast, load and haul cost per tonne mined.
        dev_cost_per_m: lateral development cost per metre.
        drives_per_stope: development drives along the stope's strike length (e.g. 2 = undercut + overcut).
        access_m_per_stope: extra access development per stope (crosscut, drawpoints), metres.
        backfill_cost_m3: backfill cost per cubic metre of stope void (0 = left open).
        elos_hw: hanging-wall overbreak (ELOS), metres.
        elos_fw: footwall overbreak (ELOS), metres.
        q_prime: modified rock-mass quality Q' of the walls.
        factor_a: Mathews rock stress factor A (0.1-1).
        factor_b: Mathews joint orientation factor B per surface (``hw``, ``fw``, ``end``, ``back``).
        stable_k, stable_exp: stable limit HR = stable_k x N'^stable_exp.
        cave_k, cave_exp: caving limit HR = cave_k x N'^cave_exp (between the two = yellow, needs support).
        crown_pillar_min: minimum rock between a stope back and the pit or topography above, metres.
        pillar_min: minimum rock pillar between two stopes, metres.
        min_width: minimum stope true width, metres.
        min_dip: minimum dip for broken ore to flow to the drawpoints, degrees.
        dip_tolerance: dips up to this much below ``min_dip`` are yellow, degrees.
        pillar_tolerance: crown and rib pillars up to this fraction below their minimum are yellow.
        level_interval: sublevel spacing used to snap new stopes, metres.
    """

    stoping_cost: float = 40.0
    dev_cost_per_m: float = 4000.0
    drives_per_stope: float = 2.0
    access_m_per_stope: float = 40.0
    backfill_cost_m3: float = 0.0
    elos_hw: float = 0.5
    elos_fw: float = 0.3
    q_prime: float = 10.0
    factor_a: float = 1.0
    factor_b: dict[str, float] = field(default_factory=lambda: {"hw": 0.3, "fw": 0.3, "end": 0.5, "back": 0.5})
    stable_k: float = 3.5
    stable_exp: float = 0.26
    cave_k: float = 7.0
    cave_exp: float = 0.23
    crown_pillar_min: float = 20.0
    pillar_min: float = 6.0
    min_width: float = 3.0
    min_dip: float = 50.0
    dip_tolerance: float = 5.0
    pillar_tolerance: float = 0.10
    level_interval: float = 20.0


def stope_config_from_dict(d: dict[str, Any] | None) -> StopeConfig:
    """Build a :class:`StopeConfig` from a mapping; unknown keys raise ``ValueError``."""
    cfg = StopeConfig()
    for k, v in (d or {}).items():
        if not hasattr(cfg, k):
            raise ValueError(f"unknown underground key {k!r}")
        if k == "factor_b":
            cfg.factor_b = {**cfg.factor_b, **{str(a): float(b) for a, b in v.items()}}
        else:
            setattr(cfg, k, float(v))
    return cfg


@dataclass
class Stope:
    """One stope (see the module docstring for the frame)."""

    x: float
    y: float
    z: float
    strike: float = 0.0
    dip: float = 70.0
    length: float = 20.0
    height: float = 20.0
    width: float = 5.0
    name: str = ""

    # -- frame -------------------------------------------------------------------------------------
    def axes(self) -> tuple[np.ndarray, np.ndarray, np.ndarray, float, float]:
        """Strike unit vector, horizontal dip-direction unit vector, HW normal, sin(dip), 1/tan(dip)."""
        t, d = np.radians(self.strike), np.radians(np.clip(self.dip, 1.0, 90.0))
        s_hat = np.array([np.sin(t), np.cos(t), 0.0])
        d_hat = np.array([np.cos(t), -np.sin(t), 0.0])  # strike + 90
        n_hat = np.sin(d) * d_hat + np.array([0.0, 0.0, np.cos(d)])
        return s_hat, d_hat, n_hat, float(np.sin(d)), float(np.cos(d) / np.sin(d))

    def local(self, x: np.ndarray, y: np.ndarray, z: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """Along-strike ``s``, vertical ``v`` and true across-dip ``a`` (HW positive) of points."""
        s_hat, d_hat, _, sd, cot = self.axes()
        dx, dy, dz = x - self.x, y - self.y, z - self.z
        s = dx * s_hat[0] + dy * s_hat[1]
        h = dx * d_hat[0] + dy * d_hat[1]
        return s, dz, (h + dz * cot) * sd

    def contains(self, x, y, z, grow_hw: float = 0.0, grow_fw: float = 0.0, shrink: float = 0.0) -> np.ndarray:
        """True for points inside (optionally with HW / FW overbreak added, or every face pulled in by ``shrink``)."""
        s, v, a = self.local(np.asarray(x, float), np.asarray(y, float), np.asarray(z, float))
        w = self.width / 2 - shrink
        return ((np.abs(s) <= self.length / 2 - shrink) & (np.abs(v) <= self.height / 2 - shrink)
                & (a <= w + grow_hw) & (a >= -w - grow_fw))

    def volume(self, grow_hw: float = 0.0, grow_fw: float = 0.0) -> float:
        """Volume (m3)."""
        sd = self.axes()[3]
        return self.length * self.height * (self.width + grow_hw + grow_fw) / sd

    def corners(self) -> np.ndarray:
        """8 corners, order: (s-,v-,a-), (s+,v-,a-), (s+,v+,a-), (s-,v+,a-), then the same with a+ (HW)."""
        s_hat, d_hat, _, sd, cot = self.axes()
        out = []
        for a in (-1, 1):
            for s, v in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
                S, V, A = s * self.length / 2, v * self.height / 2, a * self.width / 2
                h = A / sd - V * cot
                out.append([self.x + S * s_hat[0] + h * d_hat[0], self.y + S * s_hat[1] + h * d_hat[1], self.z + V])
        return np.array(out)

    def surface_points(self, n: int = 7) -> np.ndarray:
        """Points spread over all six faces (for pillar distances)."""
        g = np.linspace(-0.5, 0.5, n)
        A, B = np.meshgrid(g, g)
        A, B = A.ravel(), B.ravel()
        pts = []
        for fs, fv, fa in ((None, None, 0.5), (None, None, -0.5), (0.5, None, None), (-0.5, None, None),
                           (None, 0.5, None), (None, -0.5, None)):
            if fa is not None:
                S, V, Aa = A, B, np.full_like(A, fa)
            elif fs is not None:
                S, V, Aa = np.full_like(A, fs), A, B
            else:
                S, V, Aa = A, np.full_like(A, fv), B
            pts.append(self._from_unit(S, V, Aa))
        return np.vstack(pts)

    def _from_unit(self, S, V, A) -> np.ndarray:
        s_hat, d_hat, _, sd, cot = self.axes()
        S, V, A = S * self.length, V * self.height, A * self.width
        h = A / sd - V * cot
        return np.column_stack([self.x + S * s_hat[0] + h * d_hat[0], self.y + S * s_hat[1] + h * d_hat[1], self.z + V])

    def surfaces(self) -> dict[str, dict[str, float]]:
        """Area, hydraulic radius and dip of the HW, FW, end walls and back."""
        sd = self.axes()[3]
        dip_len = self.height / sd
        wh = self.width / sd
        out = {}
        for k, (p, q, dip) in {"hw": (self.length, dip_len, self.dip), "fw": (self.length, dip_len, self.dip),
                               "end": (self.width, dip_len, 90.0), "back": (self.length, wh, 0.0)}.items():
            area = self.height * wh if k == "end" else p * q
            out[k] = {"area_m2": area, "hr": area / (2 * (p + q)), "dip": dip}
        return out


def stope_from_dict(d: dict[str, Any]) -> Stope:
    d = dict(d)
    name = str(d.pop("name", ""))
    return Stope(name=name, **{k: float(v) for k, v in d.items() if k in Stope.__dataclass_fields__})


def stope_to_dict(s: Stope) -> dict[str, Any]:
    return {k: (round(v, 3) if isinstance(v, float) else v) for k, v in asdict(s).items()}


# --------------------------------------------------------------------------------------- stability


def mathews(stope: Stope, ug: StopeConfig) -> pd.DataFrame:
    """Mathews stability per surface: HR, N', stable and caving HR limits and status."""
    rows = []
    for k, sf in stope.surfaces().items():
        c = 2.0 if k == "back" else 8.0 - 6.0 * np.cos(np.radians(sf["dip"]))
        n = ug.q_prime * ug.factor_a * ug.factor_b.get(k, 0.5) * c
        stable = ug.stable_k * max(n, 1e-6) ** ug.stable_exp
        cave = ug.cave_k * max(n, 1e-6) ** ug.cave_exp
        hr = sf["hr"]
        status = "green" if hr <= stable else ("yellow" if hr <= cave else "red")
        rows.append({"surface": k, "area_m2": sf["area_m2"], "hr": hr, "n_prime": n, "c": c,
                     "hr_stable": stable, "hr_cave": cave, "status": status})
    return pd.DataFrame(rows)


# --------------------------------------------------------------------------------------- evaluation


@dataclass
class StopeEvaluation:
    """Result of :func:`evaluate_stopes`."""

    summary: dict[str, Any]
    stopes: pd.DataFrame
    surfaces: pd.DataFrame
    checks: pd.DataFrame


def surface_above(topo: Grid, pit: Grid | None = None) -> Grid:
    """Ground surface the crown pillar is measured to: topography, or the lower of topography and a pit."""
    if pit is None:
        return topo
    return topo.like(np.fmin(topo.z, pit.z))


def _stope_material(st: Stope, blocks: pd.DataFrame, cfg: PlanConfig, ug: StopeConfig, top: Grid,
                    sub: int = 2) -> dict[str, float]:
    """Tonnes and grade in the stope (with overbreak), using ``sub``^3 points per block."""
    main = cfg.commodities[0]
    corners = st.corners()
    reach = ug.elos_hw + ug.elos_fw + 5.0
    lo, hi = corners.min(0) - reach, corners.max(0) + reach
    b = blocks
    m = ((b.x.to_numpy() >= lo[0]) & (b.x.to_numpy() <= hi[0]) & (b.y.to_numpy() >= lo[1])
         & (b.y.to_numpy() <= hi[1]) & (b.z.to_numpy() >= lo[2]) & (b.z.to_numpy() <= hi[2]))
    b = b.loc[m]
    vol_total = st.volume(ug.elos_hw, ug.elos_fw)
    vol_plan = st.volume()
    res = {"volume_m3": vol_plan, "volume_mined_m3": vol_total}
    if len(b):
        off = (np.arange(sub) + 0.5) / sub - 0.5
        ox, oy, oz = (g.ravel() for g in np.meshgrid(off, off, off))
        x = b.x.to_numpy()[:, None] + ox[None] * b.dx.to_numpy()[:, None]
        y = b.y.to_numpy()[:, None] + oy[None] * b.dy.to_numpy()[:, None]
        z = b.z.to_numpy()[:, None] + oz[None] * b.dz.to_numpy()[:, None]
        f_all = st.contains(x, y, z, ug.elos_hw, ug.elos_fw).mean(1)
        f_plan = st.contains(x, y, z).mean(1)
        # material above the ground surface (pit / air) is not there to mine
        zs = top.sample(b.x.to_numpy(), b.y.to_numpy())
        below = np.where(np.isfinite(zs), b.z.to_numpy() < zs, True)
        f_all, f_plan = f_all * below, f_plan * below
        bvol = (b.dx * b.dy * b.dz).to_numpy(float)
        t_blk = bvol * b[cfg.density_column].to_numpy(float)
        g = b[main.column].to_numpy(float)
        rev_t = revenue_per_tonne(b, cfg)
        if cfg.block_model_type == "ore_only":
            occ = t_blk / cfg.ore_density
        else:
            occ = bvol
        for tag, f, vol in (("plan", f_plan, vol_plan), ("all", f_all, vol_total)):
            ore_t = float((f * t_blk).sum())
            res[f"ore_t_{tag}"] = ore_t
            res[f"metal_{tag}"] = float((f * t_blk * g).sum())
            res[f"rev_{tag}"] = float((f * t_blk * rev_t).sum())
            res[f"waste_t_{tag}"] = max(vol - float((f * occ).sum()), 0.0) * cfg.waste_density
    for tag in ("plan", "all"):
        res.setdefault(f"ore_t_{tag}", 0.0)
        res.setdefault(f"metal_{tag}", 0.0)
        res.setdefault(f"rev_{tag}", 0.0)
        res.setdefault(f"waste_t_{tag}", (vol_plan if tag == "plan" else vol_total) * cfg.waste_density)
    return res


def _pillar_distance(stopes: list[Stope]) -> tuple[np.ndarray, np.ndarray]:
    """Smallest gap from each stope to any other (negative = overlap) and the index of that neighbour."""
    from scipy.spatial import cKDTree

    n = len(stopes)
    gap, near = np.full(n, np.inf), np.full(n, -1)
    pts = [s.surface_points() for s in stopes]
    trees = [cKDTree(p) for p in pts]
    for i in range(n):
        for j in range(n):
            if i == j:
                continue
            if stopes[j].contains(*pts[i].T, shrink=0.05).any() or stopes[i].contains(*pts[j].T, shrink=0.05).any():
                d = -1.0
            else:
                d = float(trees[j].query(pts[i])[0].min())
            if d < gap[i]:
                gap[i], near[i] = d, j
    return gap, near


def _limit_status(value: float, minimum: float, tol: float) -> str:
    if not np.isfinite(value):
        return "green"
    return "green" if value >= minimum else ("yellow" if value >= minimum * (1 - tol) else "red")


def evaluate_stopes(stopes: list[Stope], blocks: pd.DataFrame, cfg: PlanConfig, ug: StopeConfig,
                    topo: Grid, pit: Grid | None = None) -> StopeEvaluation:
    """Tonnes, grade, money, stability and pillar checks for every stope.

    Args:
        stopes: the stopes.
        blocks: block model (``x, y, z, dx, dy, dz``, density and grade columns; optional ``mined``).
        cfg: plan parameters (prices, recoveries, processing, G&A, mining recovery, densities).
        ug: underground parameters.
        topo: topography.
        pit: optional pit surface above (the crown pillar is measured to the lower of the two).

    Returns:
        The :class:`StopeEvaluation`.
    """
    b = blocks
    if "mined" in b.columns:
        b = b[b["mined"] < 0.5]
    top = surface_above(topo, pit)
    main = cfg.commodities[0]
    gaps, near = _pillar_distance(stopes) if len(stopes) > 1 else (np.full(len(stopes), np.inf), np.full(len(stopes), -1))
    rows, srows, crows = [], [], []
    for i, st in enumerate(stopes):
        label = st.name or f"S{i + 1}"
        mat = _stope_material(st, b, cfg, ug, top)
        rec = cfg.mining_recovery
        ore_t, waste_t = mat["ore_t_all"] * rec, mat["waste_t_all"] * rec
        mined_t = ore_t + waste_t
        plan_t = mat["ore_t_plan"] + mat["waste_t_plan"]
        grade = mat["metal_all"] / (mat["ore_t_all"] + mat["waste_t_all"]) if mined_t > 0 else 0.0
        plan_grade = mat["metal_plan"] / plan_t if plan_t > 0 else 0.0
        metal = mined_t * grade / OZ if main.unit == "g/t" else mined_t * grade / 100.0
        revenue = mat["rev_all"] * rec
        dev_m = st.length * ug.drives_per_stope + ug.access_m_per_stope
        cost_stoping = mined_t * ug.stoping_cost
        cost_proc = mined_t * cfg.ore_cost()
        cost_dev = dev_m * ug.dev_cost_per_m
        cost_fill = mat["volume_mined_m3"] * ug.backfill_cost_m3
        cost = cost_stoping + cost_proc + cost_dev + cost_fill
        margin = revenue - cost
        # checks
        mt = mathews(st, ug)
        for r in mt.to_dict("records"):
            srows.append({"stope": label, **r})
        corners = st.corners()
        topz = corners[:, 2].max()
        sp = st.surface_points(5)
        sp = sp[sp[:, 2] >= topz - 1e-6] if (sp[:, 2] >= topz - 1e-6).any() else sp
        zs = top.sample(sp[:, 0], sp[:, 1])
        crown = float(np.nanmin(zs - sp[:, 2])) if np.isfinite(zs).any() else float("inf")
        checks = {
            "crown pillar": (_limit_status(crown, ug.crown_pillar_min, ug.pillar_tolerance) if crown >= 0 else "red",
                             f"{crown:.1f} m" if np.isfinite(crown) else "-", f"min {ug.crown_pillar_min:g} m to pit/topography"),
            "rib pillar": ("red" if gaps[i] < 0 else _limit_status(round(gaps[i], 1), ug.pillar_min, ug.pillar_tolerance),
                           "overlap" if gaps[i] < 0 else (f"{gaps[i]:.1f} m" if np.isfinite(gaps[i]) else "-"),
                           f"min {ug.pillar_min:g} m" + (f" to {stopes[near[i]].name or f'S{near[i] + 1}'}" if near[i] >= 0 else "")),
            "width": ("green" if st.width >= ug.min_width else "red", f"{st.width:.1f} m", f"min {ug.min_width:g} m"),
            "dip": ("green" if st.dip >= ug.min_dip else ("yellow" if st.dip >= ug.min_dip - ug.dip_tolerance else "red"),
                    f"{st.dip:.0f} deg", f"min {ug.min_dip:g} deg for ore flow"),
        }
        for k, (s, v, note) in checks.items():
            crows.append({"stope": label, "check": k, "value": v, "status": s, "note": note})
        safety = _worst(*mt.status, *(c[0] for c in checks.values()))
        econ = margin_status(margin, revenue, cfg.margin_yellow)
        rows.append({
            "stope": label, "x": st.x, "y": st.y, "z": st.z, "strike": st.strike, "dip": st.dip,
            "length": st.length, "height": st.height, "width": st.width,
            "volume_m3": mat["volume_m3"], "plan_t": plan_t, "plan_grade": plan_grade,
            "mined_t": mined_t, "ore_t": ore_t, "waste_t": waste_t, "grade": grade, "metal": metal,
            "dilution_pct": 100 * (1 - mat["ore_t_all"] / (mat["ore_t_all"] + mat["waste_t_all"])) if mined_t > 0 else 0.0,
            "dev_m": dev_m, "revenue": revenue, "cost_stoping": cost_stoping, "cost_processing": cost_proc,
            "cost_development": cost_dev, "cost_backfill": cost_fill, "cost": cost, "margin": margin,
            "crown_m": crown, "pillar_m": gaps[i] if np.isfinite(gaps[i]) else None,
            "safety": safety, "economics": econ, "status": _worst(safety, econ),
        })
    df = pd.DataFrame(rows)
    tot_t = float(df.mined_t.sum()) if len(df) else 0.0
    g = float((df.mined_t * df.grade).sum() / tot_t) if tot_t > 0 else 0.0
    rev = float(df.revenue.sum()) if len(df) else 0.0
    cost = float(df.cost.sum()) if len(df) else 0.0
    summary = {
        "stopes": len(df), "mined_t": tot_t, "grade": g, "grade_unit": main.unit,
        "metal": tot_t * g / OZ if main.unit == "g/t" else tot_t * g / 100.0,
        "metal_unit": "oz" if main.unit == "g/t" else "t",
        "ore_t": float(df.ore_t.sum()) if len(df) else 0.0, "waste_t": float(df.waste_t.sum()) if len(df) else 0.0,
        "dev_m": float(df.dev_m.sum()) if len(df) else 0.0,
        "revenue": split_royalty(rev, cfg)[0], "royalty": split_royalty(rev, cfg)[1], "cost": cost, "margin": rev - cost,
        **ebitda_lines(rev - cost, split_royalty(rev, cfg)[0], cfg),   # drawn development is capital, not in EBITDA
        "currency": cfg.currency,
        "cost_per_t": cost / tot_t if tot_t > 0 else None,
        "red": int((df.status == "red").sum()) if len(df) else 0,
        "yellow": int((df.status == "yellow").sum()) if len(df) else 0,
        "green": int((df.status == "green").sum()) if len(df) else 0,
        "overall_status": _worst(*df.status) if len(df) else "green",
    }
    return StopeEvaluation(summary, df, pd.DataFrame(srows), pd.DataFrame(crows))


# --------------------------------------------------------------------------------------- starting stopes


def seed_stopes(blocks: pd.DataFrame, cfg: PlanConfig, ug: StopeConfig, topo: Grid, pit: Grid | None = None,
                max_stopes: int = 8, length: float = 20.0,
                focus_xy: tuple[float, float] | None = None, search_radius: float = 150.0) -> list[Stope]:
    """Starting stopes below the pit or topography, on the richest ore lens, along its strike and dip.

    Ore below the crown pillar that pays underground costs is found. The richest 25 m column (within
    ``search_radius`` of ``focus_xy`` if given, e.g. the pit floor) picks the lens: its geological domain (if the
    model has one) within 120 m. A plane fitted to that lens (principal axes) gives strike and dip. The lens is cut
    into panels along strike and down dip, ``pillar_min`` apart (rib and sill pillars); each panel's stope width and
    position across the lens are fitted to its own ore, and the ``max_stopes`` panels with the best margin are kept.
    """
    b = blocks
    if "mined" in b.columns:
        b = b[b["mined"] < 0.5]
    top = surface_above(topo, pit)
    zs = top.sample(b.x.to_numpy(), b.y.to_numpy())
    cut = ug.stoping_cost + cfg.ore_cost()
    rev = revenue_per_tonne(b, cfg)
    t = (b.dx * b.dy * b.dz).to_numpy(float) * b[cfg.density_column].to_numpy(float)
    ok = np.isfinite(zs) & (b.z.to_numpy() < zs - ug.crown_pillar_min - 2) & (rev > cut) & (t > 0)
    c = b.loc[ok].assign(t=t[ok], v=(t * rev)[ok])
    if len(c) < 20:
        return []
    cand = c
    if focus_xy is not None:
        cand = c[np.hypot(c.x - focus_xy[0], c.y - focus_xy[1]) < search_radius]
        if len(cand) < 20:
            cand = c
    key = (np.floor(cand.x / 25).astype(int).astype(str) + "_" + np.floor(cand.y / 25).astype(int).astype(str))
    best = cand.groupby(key).v.sum().idxmax()
    cx0, cy0 = (float(v) * 25 + 12.5 for v in best.split("_"))
    lens = c[np.hypot(c.x - cx0, c.y - cy0) < 80]
    if cfg.domain_column in c.columns:
        col = cand[key == best]
        dom = col.groupby(cfg.domain_column).v.sum().idxmax()
        lens = c[c[cfg.domain_column] == dom]
        lens = lens[np.hypot(lens.x - cx0, lens.y - cy0) < 120]
    w = lens.v.to_numpy()
    P = lens[["x", "y", "z"]].to_numpy(float)
    mu = (P * w[:, None]).sum(0) / w.sum()
    cov = ((P - mu).T * w) @ (P - mu) / w.sum()
    _, vec = np.linalg.eigh(cov)
    nrm = vec[:, 0] * (1 if vec[2, 0] >= 0 else -1)          # thinnest direction, pointing up
    dip = float(np.degrees(np.arccos(np.clip(abs(nrm[2]), 0, 1))))
    strike = (float(np.degrees(np.arctan2(nrm[0], nrm[1]))) - 90) % 360
    if dip < 1:
        strike, dip = float(np.degrees(np.arctan2(vec[0, 2], vec[1, 2])) % 360), 90.0
    probe = Stope(mu[0], mu[1], mu[2], strike, dip, length, ug.level_interval, 5.0)
    s, _, a = probe.local(lens.x.to_numpy(), lens.y.to_numpy(), lens.z.to_numpy())
    near = np.abs(a) < 25
    lz = lens.z.to_numpy()
    lt = lens.t.to_numpy()
    if near.sum() < 10:
        return []
    smin, smax = np.percentile(s[near], [2, 98])
    zmin, zmax = np.percentile(lz[near], [1, 99])
    H = ug.level_interval
    s_hat, d_hat, _, sd, cot = probe.axes()
    stepz = H + ug.pillar_min
    step = length + ug.pillar_min
    zcs = np.arange(zmax - H / 2, zmin - H / 2, -stepz)
    # candidate panels on a regular grid (so they never overlap), each fitted to its own ore
    cands: list[tuple[float, Stope]] = []
    one = stope_config_copy(ug, elos_hw=0.0, elos_fw=0.0)
    for shift in (0.0, step / 2):                         # two grid offsets, keep the better grid
        grid_c = []
        for zc in zcs:
            for sc in np.arange(smin + length / 2 + shift, smax, step):
                sel = near & (np.abs(s - sc) < length / 2) & (np.abs(lz - zc) < H / 2)
                if sel.sum() < 8:
                    continue
                q10, q50, q90 = (float(v) for v in _wquantile(a[sel], lt[sel], (0.1, 0.5, 0.9)))
                width = float(np.clip(q90 - q10 + 1.0, ug.min_width, 15.0))
                off = (q10 + q90) / 2 if width > ug.min_width else q50
                h = off / sd - (zc - mu[2]) * cot
                st = Stope(float(mu[0] + sc * s_hat[0] + h * d_hat[0]), float(mu[1] + sc * s_hat[1] + h * d_hat[1]),
                           float(zc), round(strike, 1), round(dip, 1), length, H, round(width, 1))
                cz = st.corners()
                zt = top.sample(cz[:, 0], cz[:, 1])
                if np.isfinite(zt).any() and cz[:, 2].max() > np.nanmin(zt) - ug.crown_pillar_min:
                    continue
                m = _stope_material(st, b, cfg, one, top)
                tt = m["ore_t_plan"] + m["waste_t_plan"]
                dev = (length * ug.drives_per_stope + ug.access_m_per_stope) * ug.dev_cost_per_m
                value = m["rev_plan"] - tt * cut - dev
                grid_c.append((value, st))
        best_grid = sorted(grid_c, key=lambda v: -v[0])[:max_stopes]
        if not cands or sum(v for v, _ in best_grid) > sum(v for v, _ in cands):
            cands = best_grid
    out = [st for v, st in sorted(cands, key=lambda v: (-v[1].z, v[1].x)) if v > 0] or [cands[0][1]] if cands else []
    for i, st in enumerate(out):
        st.name = f"S{i + 1}"
    return out


def _wquantile(x: np.ndarray, w: np.ndarray, q: tuple[float, ...]) -> np.ndarray:
    o = np.argsort(x)
    cw = np.cumsum(w[o])
    return np.interp(np.asarray(q) * cw[-1], cw, x[o])


def stope_config_copy(ug: StopeConfig, **changes: Any) -> StopeConfig:
    """Copy of ``ug`` with some fields replaced."""
    u = copy.deepcopy(ug)
    for k, v in changes.items():
        setattr(u, k, v)
    return u
