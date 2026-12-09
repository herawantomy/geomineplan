"""Underground development: declines (spiral ramps), drives / crosscuts and shafts, with arched tunnel profiles.

Three kinds of item:

* **ramp** - a decline from a portal: a straight leg that meets a circle tangentially, then a spiral down at a
  constant grade to a bottom RL (clockwise or anticlockwise in plan);
* **drive** - any drift, crosscut or level access: a polyline of 3D points;
* **shaft** - vertical, round, from a collar down to a bottom RL.

Tunnels have an arched (D-shaped) profile: flat floor, straight walls ``wall_height`` high and a circular arch
``arch_rise`` high across the full ``width``. Checks, red / yellow / green per leg or item:

* gradient - ramp legs against ``max_ramp_grade``, drives against ``max_drive_grade`` (+1 % = yellow);
* bend radius - plan radius at every bend against ``min_turn_radius`` (down to 80 % = yellow);
* clearance - profile width and height against the truck plus side and head clearance;
* standoff - ramps and shafts kept ``ramp_standoff`` / ``shaft_standoff`` from stopes (half of it = yellow);
* access - every stope has a drive or ramp within ``access_reach`` of its floor (else yellow).

Money: metres x cost per metre of the profile (shafts: depth x ``shaft_cost_per_m``); ore cut by development is
credited when it pays processing and G&A.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

import numpy as np
import pandas as pd

from .config import PlanConfig
from .evaluate import STATUS_ORDER, revenue_per_tonne
from .grid import Grid
from .stope import Stope


def _worst(*s: str) -> str:
    return max(s, key=lambda v: STATUS_ORDER[v]) if s else "green"


# --------------------------------------------------------------------------------------- profiles and settings


@dataclass
class Profile:
    """Tunnel cross-section: arched (``shape="arch"``) or round (``"round"``, ``width`` = diameter)."""

    width: float = 5.0
    wall_height: float = 4.0
    arch_rise: float = 1.2
    cost_per_m: float = 4000.0
    shape: str = "arch"

    @property
    def height(self) -> float:
        return self.width if self.shape == "round" else self.wall_height + self.arch_rise

    @property
    def area(self) -> float:
        """Cross-section area (m2)."""
        if self.shape == "round":
            return float(np.pi * self.width ** 2 / 4)
        w, h = self.width, max(self.arch_rise, 0.0)
        seg = 0.0
        if h > 0:
            r = (w * w / 4 + h * h) / (2 * h)
            seg = r * r * np.arccos((r - h) / r) - (r - h) * np.sqrt(max(2 * r * h - h * h, 0.0))
        return float(w * self.wall_height + seg)

    def outline(self, n_arch: int = 11) -> np.ndarray:
        """Profile points (side, up) from the left floor corner round to the right floor corner; floor at up = 0."""
        if self.shape == "round":
            t = np.linspace(-np.pi / 2, 3 * np.pi / 2, 4 * n_arch + 1)[:-1]
            r = self.width / 2
            return np.column_stack([r * np.cos(t), r + r * np.sin(t)])
        w, wall, h = self.width, self.wall_height, max(self.arch_rise, 1e-3)
        r = (w * w / 4 + h * h) / (2 * h)
        a0 = np.arcsin(np.clip(w / 2 / r, -1, 1))
        t = np.linspace(-a0, a0, n_arch)
        arch = np.column_stack([r * np.sin(t), wall + h - r + r * np.cos(t)])
        return np.vstack([[-w / 2, 0.0], arch, [w / 2, 0.0]])


def default_profiles() -> dict[str, Profile]:
    return {"decline": Profile(5.5, 4.5, 1.5, 5000.0), "drive": Profile(5.0, 4.0, 1.2, 4000.0),
            "crosscut": Profile(5.0, 4.0, 1.0, 3800.0), "raise": Profile(4.0, 4.0, 0.0, 6000.0, "round")}


@dataclass
class DevConfig:
    """Development settings.

    Attributes:
        profiles: tunnel profiles by name.
        max_ramp_grade: steepest ramp / decline grade (%), e.g. 1 in 7 = 14.3.
        max_drive_grade: steepest drive / crosscut grade (%), e.g. 2 for drainage.
        min_turn_radius: smallest bend radius in plan for trucks (m).
        truck_width, truck_height: underground truck size (m).
        side_clearance: clearance each side of the truck (m).
        head_clearance: clearance above the truck for services and ventilation duct (m).
        ramp_standoff: minimum distance from ramps to stopes (m).
        shaft_standoff: minimum distance from shafts to stopes (m).
        access_reach: a stope floor within this distance of a drive or ramp counts as accessed (m).
        shaft_cost_per_m: shaft sinking cost per metre of depth.
    """

    profiles: dict[str, Profile] = field(default_factory=default_profiles)
    max_ramp_grade: float = 14.3
    max_drive_grade: float = 2.0
    min_turn_radius: float = 15.0
    truck_width: float = 2.8
    truck_height: float = 3.0
    side_clearance: float = 1.0
    head_clearance: float = 1.0
    ramp_standoff: float = 30.0
    shaft_standoff: float = 40.0
    access_reach: float = 15.0
    shaft_cost_per_m: float = 15000.0


def dev_config_from_dict(d: dict[str, Any] | None) -> DevConfig:
    """Build a :class:`DevConfig` from a mapping (``profiles`` merged over the defaults)."""
    cfg = DevConfig()
    for k, v in (d or {}).items():
        if k == "profiles":
            for name, p in v.items():
                cfg.profiles[str(name)] = Profile(**{**asdict(cfg.profiles.get(str(name), Profile())), **p})
        elif hasattr(cfg, k):
            setattr(cfg, k, float(v))
        else:
            raise ValueError(f"unknown development key {k!r}")
    return cfg


# --------------------------------------------------------------------------------------- items


@dataclass
class Item:
    """One development item (see module docstring). Unused fields stay at their defaults."""

    kind: str                                   # "ramp" | "drive" | "shaft"
    name: str = ""
    profile: str = "drive"
    points: list[list[float]] = field(default_factory=list)          # drive
    portal: list[float] = field(default_factory=lambda: [0.0, 0.0, 0.0])   # ramp
    centre: list[float] = field(default_factory=lambda: [0.0, 0.0])        # ramp
    radius: float = 25.0
    grade: float = 14.0
    bottom: float = 0.0                         # ramp / shaft bottom RL
    clockwise: bool = True
    collar: list[float] = field(default_factory=lambda: [0.0, 0.0, 0.0])   # shaft
    diameter: float = 5.0

    def path(self, step: float = 10.0) -> np.ndarray:
        """Centreline points (floor centre for tunnels, axis for shafts)."""
        if self.kind == "drive":
            return np.asarray(self.points, float).reshape(-1, 3)
        if self.kind == "shaft":
            x, y, z = self.collar
            return np.array([[x, y, z], [x, y, self.bottom]], float)
        return ramp_path(self, step)


def ramp_path(it: Item, step: float = 10.0) -> np.ndarray:
    """Portal -> tangent straight leg -> spiral at ``grade`` % down to ``bottom``."""
    px, py, pz = (float(v) for v in it.portal)
    cx, cy = (float(v) for v in it.centre)
    R, g = max(float(it.radius), 1.0), max(float(it.grade), 0.1) / 100.0
    sgn = 1.0 if it.clockwise else -1.0
    vx, vy = px - cx, py - cy
    D = float(np.hypot(vx, vy))
    ang0 = float(np.arctan2(vx, vy))
    if D > R:                                     # tangent point, moving the spiral's way
        phi = float(np.arccos(R / D))
        best, th = -2.0, ang0
        for cand in (ang0 + phi, ang0 - phi):
            tx, ty = cx + R * np.sin(cand), cy + R * np.cos(cand)
            dx, dy = tx - px, ty - py
            n = np.hypot(dx, dy) or 1.0
            dot = (dx * sgn * np.cos(cand) - dy * sgn * np.sin(cand)) / n
            if dot > best:
                best, th = dot, cand
    else:
        th = ang0
    sx, sy = cx + R * np.sin(th), cy + R * np.cos(th)
    lead = float(np.hypot(sx - px, sy - py))
    pts = [[px, py, pz]]
    z = pz
    if lead > 0.5:
        n = max(1, int(np.ceil(lead / step)))
        for k in range(1, n + 1):
            f = k / n
            pts.append([px + (sx - px) * f, py + (sy - py) * f, pz - g * lead * f])
        z = pz - g * lead
    if z <= it.bottom:
        pts[-1][2] = max(pts[-1][2], it.bottom)
        return np.array(pts)
    dth = step / R
    chord = 2 * R * np.sin(dth / 2)               # grade is measured along the chord between points
    for _ in range(5000):
        th += sgn * dth
        zn = z - g * chord
        if zn <= it.bottom:
            frac = (z - it.bottom) / (g * chord)
            th -= sgn * dth * (1 - frac)
            pts.append([cx + R * np.sin(th), cy + R * np.cos(th), float(it.bottom)])
            break
        z = zn
        pts.append([cx + R * np.sin(th), cy + R * np.cos(th), z])
    return np.array(pts)


def item_from_dict(d: dict[str, Any]) -> Item:
    d = dict(d)
    known = Item.__dataclass_fields__
    return Item(**{k: v for k, v in d.items() if k in known})


def item_to_dict(it: Item) -> dict[str, Any]:
    d = asdict(it)
    keep = {"ramp": ("portal", "centre", "radius", "grade", "bottom", "clockwise"), "drive": ("points",),
            "shaft": ("collar", "bottom", "diameter")}[it.kind]
    return {"kind": it.kind, "name": it.name, "profile": it.profile, **{k: d[k] for k in keep}}


# --------------------------------------------------------------------------------------- evaluation


@dataclass
class DevEvaluation:
    summary: dict[str, Any]
    items: pd.DataFrame
    legs: pd.DataFrame
    access: pd.DataFrame


def _circum_radius(a: np.ndarray, b: np.ndarray, c: np.ndarray) -> float:
    """Plan radius through three points (inf when straight)."""
    a, b, c = a[:2], b[:2], c[:2]
    ab, bc, ca = np.linalg.norm(b - a), np.linalg.norm(c - b), np.linalg.norm(a - c)
    cross = abs((b - a)[0] * (c - a)[1] - (b - a)[1] * (c - a)[0])
    if cross < 1e-9 or min(ab, bc) < 1e-6:
        return float("inf")
    return float(ab * bc * ca / (2 * cross))


def _resample(path: np.ndarray, step: float) -> np.ndarray:
    if len(path) < 2:
        return path
    out = [path[0]]
    for a, b in zip(path[:-1], path[1:], strict=True):
        n = max(1, int(np.ceil(np.linalg.norm(b - a) / step)))
        out += [a + (b - a) * k / n for k in range(1, n + 1)]
    return np.array(out)


class _BlockLookup:
    """Which block holds a point (regular or irregular block sizes, via nearest centre + size test)."""

    def __init__(self, blocks: pd.DataFrame):
        from scipy.spatial import cKDTree

        self.b = blocks.reset_index(drop=True)
        self.tree = cKDTree(self.b[["x", "y", "z"]].to_numpy(float)) if len(self.b) else None
        self.half = (self.b[["dx", "dy", "dz"]].to_numpy(float) / 2) if len(self.b) else None

    def find(self, pts: np.ndarray) -> np.ndarray:
        if self.tree is None or not len(pts):
            return np.full(len(pts), -1)
        _, i = self.tree.query(pts)
        d = np.abs(self.b[["x", "y", "z"]].to_numpy(float)[i] - pts)
        return np.where((d <= self.half[i] + 1e-6).all(1), i, -1)


def evaluate_development(items: list[Item], cfg: PlanConfig, dev: DevConfig, blocks: pd.DataFrame,
                         stopes: list[Stope] | None = None, lookup: _BlockLookup | None = None) -> DevEvaluation:
    """Metres, volume, tonnes, cost, ore credit and checks for every development item.

    Args:
        items: development items.
        cfg: plan parameters (prices, recoveries, processing, G&A, densities).
        dev: development settings.
        blocks: block model (only used for ore cut by development).
        stopes: stopes, for standoff and access checks.
        lookup: optional cached block lookup (built from ``blocks`` if not given).
    """
    from scipy.spatial import cKDTree

    stopes = stopes or []
    b = blocks
    if "mined" in b.columns:
        b = b[b["mined"] < 0.5]
    lookup = lookup or _BlockLookup(b)
    main = cfg.commodities[0]
    rev_t_all = revenue_per_tonne(lookup.b, cfg) if len(lookup.b) else np.zeros(0)
    stope_pts = np.vstack([s.surface_points(9) for s in stopes]) if stopes else np.zeros((0, 3))
    stope_tree = cKDTree(stope_pts) if len(stope_pts) else None

    def stope_gap(pts: np.ndarray) -> float:
        if stope_tree is None or not len(pts):
            return float("inf")
        d = stope_tree.query(pts)[0]
        for s in stopes:
            if s.contains(*pts.T).any():
                return 0.0
        return float(d.min())

    rows, legs, all_paths = [], [], []
    for n, it in enumerate(items):
        name = it.name or f"{it.kind[0].upper()}{n + 1}"
        path = it.path()
        all_paths.append(path)
        prof = Profile(it.diameter, 0, 0, dev.shaft_cost_per_m, "round") if it.kind == "shaft" else \
            dev.profiles.get(it.profile, dev.profiles.get("drive", Profile()))
        seg = np.diff(path, axis=0) if len(path) > 1 else np.zeros((0, 3))
        seg_len = np.linalg.norm(seg, axis=1)
        length = float(seg_len.sum())
        vol = length * prof.area
        # ore cut (sample the profile centre, half its height above the floor)
        smp = _resample(path, 2.0)
        ore_t = metal = credit = 0.0
        if len(smp) > 1 and len(lookup.b):
            lift = np.array([0, 0, 0 if it.kind == "shaft" else prof.height / 2])
            idx = lookup.find(smp + lift)
            step = length / max(len(smp) - 1, 1)
            hit = idx[idx >= 0]
            if len(hit):
                dens = lookup.b[cfg.density_column].to_numpy(float)[hit]
                t = step * prof.area * dens
                pays = rev_t_all[hit] > cfg.processing_cost + cfg.ga_cost
                ore_t = float((t * pays).sum())
                metal = float((t * pays * lookup.b[main.column].to_numpy(float)[hit]).sum())
                credit = float((t * pays * (rev_t_all[hit] - cfg.processing_cost - cfg.ga_cost)).sum())
        rock_t = vol * cfg.waste_density
        cost = (abs(path[0, 2] - path[-1, 2]) * prof.cost_per_m) if it.kind == "shaft" else length * prof.cost_per_m
        # checks
        checks: dict[str, tuple[str, str]] = {}
        if it.kind != "shaft":
            need_w = dev.truck_width + 2 * dev.side_clearance
            need_h = dev.truck_height + dev.head_clearance
            okw, okh = prof.width >= need_w, prof.height >= need_h
            checks["clearance"] = ("green" if okw and okh else ("yellow" if prof.width >= dev.truck_width + dev.side_clearance
                                                                 and prof.height >= dev.truck_height else "red"),
                                   f"{prof.width:g} x {prof.height:g} m (needs {need_w:g} x {need_h:g})")
            limit = dev.max_ramp_grade if it.kind == "ramp" or it.profile == "decline" else dev.max_drive_grade
            leg_status = []
            for k in range(len(seg)):
                h = float(np.hypot(*seg[k, :2]))
                gr = abs(seg[k, 2]) / h * 100 if h > 1e-6 else float("inf")
                r_prev = _circum_radius(path[k - 1], path[k], path[k + 1]) if 0 < k < len(path) - 1 else float("inf")
                r_next = _circum_radius(path[k], path[k + 1], path[k + 2]) if k + 2 < len(path) else float("inf")
                rad = min(r_prev, r_next)
                s_g = "green" if gr <= limit else ("yellow" if gr <= limit + 1 else "red")
                s_r = "green" if rad >= dev.min_turn_radius else ("yellow" if rad >= 0.8 * dev.min_turn_radius else "red")
                st = _worst(s_g, s_r)
                leg_status.append(st)
                legs.append({"item": name, "leg": k + 1, "length_m": float(seg_len[k]), "grade_pct": gr,
                             "radius_m": rad, "grade_status": s_g, "radius_status": s_r, "status": st})
            bad = [s for s in leg_status if s != "green"]
            checks["gradient & bends"] = (_worst(*leg_status) if leg_status else "green",
                                          f"{len(bad)} of {len(leg_status)} legs flagged" if bad else "all legs ok")
        if it.kind in ("ramp", "shaft") and stopes:
            need = dev.ramp_standoff if it.kind == "ramp" else dev.shaft_standoff
            gap = stope_gap(_resample(path, 3.0))
            checks["standoff"] = ("green" if gap >= need else ("yellow" if gap >= need / 2 else "red"),
                                  f"{gap:.0f} m to stopes (min {need:g})")
        status = _worst(*(c[0] for c in checks.values()))
        rows.append({"item": name, "kind": it.kind, "profile": "shaft" if it.kind == "shaft" else it.profile,
                     "length_m": length, "area_m2": prof.area, "volume_m3": vol, "rock_t": rock_t,
                     "ore_t": ore_t, "ore_grade": metal / ore_t if ore_t > 0 else 0.0, "ore_credit": credit,
                     "cost": cost, "net_cost": cost - credit, "top_rl": float(path[:, 2].max()) if len(path) else None,
                     "bottom_rl": float(path[:, 2].min()) if len(path) else None, "status": status,
                     "checks": "; ".join(f"{k}: {v[1]} ({v[0]})" for k, v in checks.items())})
    # access per stope
    acc = []
    tunnels = [p for p, it in zip(all_paths, items, strict=True) if it.kind != "shaft" and len(p) > 1]
    tpts = np.vstack([_resample(p, 2.0) for p in tunnels]) if tunnels else np.zeros((0, 3))
    ttree = cKDTree(tpts) if len(tpts) else None
    for k, s in enumerate(stopes):
        c = s.corners()
        floor = c[[0, 1, 4, 5]].mean(0)
        d = float(ttree.query(floor)[0]) if ttree is not None else float("inf")
        acc.append({"stope": s.name or f"S{k + 1}", "distance_m": d,
                    "status": "green" if d <= dev.access_reach else "yellow"})
    df = pd.DataFrame(rows)
    lg = pd.DataFrame(legs)
    ac = pd.DataFrame(acc)
    tot = lambda col: float(df[col].sum()) if len(df) else 0.0  # noqa: E731
    by_kind = {k: float(df.loc[df.kind == k, "length_m"].sum()) if len(df) else 0.0 for k in ("ramp", "drive", "shaft")}
    summary = {
        "items": len(df), "ramp_m": by_kind["ramp"], "drive_m": by_kind["drive"], "shaft_m": by_kind["shaft"],
        "total_m": tot("length_m"), "volume_m3": tot("volume_m3"), "rock_t": tot("rock_t"), "ore_t": tot("ore_t"),
        "ore_credit": tot("ore_credit"), "cost": tot("cost"), "net_cost": tot("net_cost"), "currency": cfg.currency,
        "stopes_without_access": [r["stope"] for r in acc if r["status"] != "green"],
        "red": int((df.status == "red").sum()) if len(df) else 0,
        "yellow": int((df.status == "yellow").sum()) if len(df) else 0,
        "overall_status": _worst(*(list(df.status) if len(df) else []), *(r["status"] for r in acc)),
    }
    return DevEvaluation(summary, df, lg, ac)


# --------------------------------------------------------------------------------------- starting layout


def seed_development(stopes: list[Stope], surface: Grid, dev: DevConfig, portal_xy: tuple[float, float] | None = None
                     ) -> list[Item]:
    """A starting layout for the stopes: a footwall spiral decline, a footwall drive and crosscut per level, a raise.

    The decline spirals on the footwall side of the stopes, ``ramp_standoff`` plus its radius away; it starts at a
    portal on ``surface`` (e.g. the pit floor) at ``portal_xy`` (default: above the stopes) and runs down to the
    lowest stope floor. Each sublevel gets a drive along strike on the footwall of its stopes and a crosscut to
    the ramp. A ventilation raise is placed at the far end of the stopes.
    """
    if not stopes:
        return []
    st0 = stopes[0]
    s_hat, d_hat, _, sd, cot = st0.axes()
    cs = np.array([[s.x, s.y, s.z] for s in stopes])
    mid = cs.mean(0)
    floors = sorted({round(s.z - s.height / 2, 1) for s in stopes}, reverse=True)
    R = max(dev.min_turn_radius * 1.6, 25.0)
    off = dev.ramp_standoff + R + max(s.width for s in stopes) + 8.0
    centre = mid[:2] - d_hat[:2] * off                          # footwall side
    if portal_xy is None:
        portal_xy = (float(mid[0] - d_hat[0] * off * 0.3), float(mid[1] - d_hat[1] * off * 0.3))
    pz = float(surface.sample(np.array([portal_xy[0]]), np.array([portal_xy[1]]))[0])
    if not np.isfinite(pz):
        pz = float(mid[2] + 100)
    bottom = min(floors)
    items = [Item("ramp", "Decline", "decline", portal=[portal_xy[0], portal_xy[1], pz],
                  centre=[float(centre[0]), float(centre[1])], radius=R, grade=min(dev.max_ramp_grade - 0.3, 14.0),
                  bottom=bottom)]
    rp = ramp_path(items[0], 5.0)
    for lv, fz in enumerate(floors):
        on = [s for s in stopes if abs((s.z - s.height / 2) - fz) < 0.5]
        ss = np.array([np.dot([s.x - mid[0], s.y - mid[1]], s_hat[:2]) for s in on])
        fw_off = max(s.width / 2 / sd + 8.0 for s in on)               # 8 m into the footwall
        lo, hi = ss.min() - on[0].length / 2, ss.max() + on[0].length / 2
        # level centre point on the stope plane at this floor height, shifted into the footwall
        z = fz
        h_plane = -(z - mid[2]) * cot
        base = mid[:2] + d_hat[:2] * (h_plane - fw_off)
        a = base + s_hat[:2] * lo
        b_ = base + s_hat[:2] * hi
        items.append(Item("drive", f"L{lv + 1} FW drive", "drive", points=[[float(a[0]), float(a[1]), z],
                                                                           [float(b_[0]), float(b_[1]), z]]))
        k = int(np.argmin(np.abs(rp[:, 2] - z)))
        ramp_pt = rp[k]
        mid_drive = (a + b_) / 2
        items.append(Item("drive", f"L{lv + 1} crosscut", "crosscut",
                          points=[[float(ramp_pt[0]), float(ramp_pt[1]), float(z)], [float(mid_drive[0]), float(mid_drive[1]), z]]))
    reach = max(np.dot(cs[:, :2] - mid[:2], s_hat[:2])) + max(s.length for s in stopes) / 2
    end = mid[:2] + s_hat[:2] * (reach + dev.shaft_standoff * 0.9) - d_hat[:2] * dev.shaft_standoff * 0.9
    ez = float(surface.sample(np.array([end[0]]), np.array([end[1]]))[0])
    if np.isfinite(ez):
        items.append(Item("shaft", "Vent raise", "raise", collar=[float(end[0]), float(end[1]), ez], bottom=bottom, diameter=4.0))
    return items


# --------------------------------------------------------------------------------------- mesh export


def tube_mesh(path: np.ndarray, prof: Profile) -> tuple[np.ndarray, np.ndarray]:
    """Vertices and triangles of a tunnel swept along ``path`` (floor centre) with ``prof``; closed floor."""
    out = prof.outline()
    if len(path) < 2:
        return np.zeros((0, 3)), np.zeros((0, 3), int)
    z = np.array([0.0, 0.0, 1.0])
    verts = []
    for k in range(len(path)):
        a = path[max(k - 1, 0)]
        b = path[min(k + 1, len(path) - 1)]
        t = (b - a) / (np.linalg.norm(b - a) or 1.0)
        up = z - np.dot(z, t) * t
        if np.linalg.norm(up) < 1e-6:
            up = np.array([0.0, 1.0, 0.0])
        up /= np.linalg.norm(up)
        side = np.cross(t, up)
        verts.append(path[k] + out[:, :1] * side + out[:, 1:2] * up)
    V = np.vstack(verts)
    m = len(out)
    tris = []
    for k in range(len(path) - 1):
        for j in range(m):
            a, b = k * m + j, k * m + (j + 1) % m
            c, d = a + m, b + m
            tris += [(a, b, d), (a, d, c)]
    return V, np.array(tris, int)


def export_development(ev: DevEvaluation, items: list[Item], dev: DevConfig, folder, stem: str) -> list:
    """Write ``<stem>_development_report.xlsx``, ``_development.yaml``, ``_development.obj`` and ``_centrelines.csv``."""
    from pathlib import Path

    import yaml

    from .project import json_safe

    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    out = []
    p = folder / f"{stem}_development_report.xlsx"
    with pd.ExcelWriter(p) as xw:
        summ = {k: (", ".join(v) if isinstance(v, list) else v) for k, v in ev.summary.items()}
        pd.DataFrame([json_safe(summ)]).T.rename(columns={0: "value"}).to_excel(xw, sheet_name="Summary")
        ev.items.to_excel(xw, sheet_name="Development", index=False)
        ev.legs.to_excel(xw, sheet_name="Legs", index=False)
        ev.access.to_excel(xw, sheet_name="Stope_Access", index=False)
        pd.DataFrame([{"profile": k, **asdict(v), "area_m2": v.area} for k, v in dev.profiles.items()]).to_excel(
            xw, sheet_name="Profiles", index=False)
    out.append(p)
    p = folder / f"{stem}_development.yaml"
    p.write_text(yaml.safe_dump({"development": [item_to_dict(i) for i in items]}, sort_keys=False), encoding="utf-8")
    out.append(p)
    lines, rows, base = [], [], 1
    for n, it in enumerate(items):
        name = it.name or f"D{n + 1}"
        path = it.path(5.0)
        prof = Profile(it.diameter, 0, 0, 0, "round") if it.kind == "shaft" else dev.profiles.get(it.profile, Profile())
        if it.kind == "shaft":                     # round outline sits on its floor: centre it on the axis
            path = path - np.array([0.0, it.diameter / 2, 0.0])
        V, T = tube_mesh(path, prof)
        lines.append(f"o {name.replace(' ', '_')}")
        lines += [f"v {x:.3f} {y:.3f} {zz:.3f}" for x, y, zz in V]
        lines += [f"f {a + base} {b + base} {c + base}" for a, b, c in T]
        base += len(V)
        rows += [{"item": name, "kind": it.kind, "point": k + 1, "x": x, "y": y, "z": zz} for k, (x, y, zz) in enumerate(it.path())]
    p = folder / f"{stem}_development.obj"
    p.write_text("\n".join(lines) + "\n", encoding="ascii")
    out.append(p)
    p = folder / f"{stem}_centrelines.csv"
    pd.DataFrame(rows).to_csv(p, index=False, float_format="%.3f")
    out.append(p)
    return out
