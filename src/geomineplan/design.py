"""Pit design: a floor polygon at a floor elevation, grown upward bench by bench to the topography.

Every cell outside the floor polygon gets its distance ``d`` to the polygon and the outward azimuth of that
direction. The wall sector of that azimuth gives bench height ``H``, batter (face) angle ``a`` and berm ``b``.
One bench takes ``H / tan(a) + b`` metres horizontally, so the designed surface is

``z = floor + k * H + min(r, H / tan(a)) * tan(a)`` with ``k = floor(d / (H / tan(a) + b))`` and ``r`` the rest.

Ramp: when the design has a ramp width and no sector carries the ramp, a **spiral road** is cut into the walls.
It leaves the floor at azimuth ``ramp_az`` (seen from the floor centroid) and climbs at ``ramp_grade`` %, turning
clockwise (``ramp_dir = 1``) or anticlockwise (``-1``) in plan, lap after lap, to the crest. Where the road passes,
every bench above it moves outward by the road width; the road itself is flat across and slopes along its length.
The lap length grows with height (perimeter of the floor plus 2 pi x the horizontal reach of the wall). With
sectors that carry the ramp, the older model applies: extra berm width on those walls. The pit surface is the lower
of the designed surface and the topography.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
from shapely.geometry import Polygon

from .grid import Grid


@dataclass
class Sector:
    """Wall parameters for outward azimuths from ``az_from`` to ``az_to`` (degrees clockwise from north).

    Attributes:
        az_from: start azimuth (degrees).
        az_to: end azimuth (degrees); may be smaller than ``az_from`` to wrap through north.
        batter: bench face angle (degrees).
        berm: berm width (m).
        ramp: whether a ramp runs on this wall.
        name: label in reports.
    """

    az_from: float
    az_to: float
    batter: float
    berm: float
    ramp: bool = False
    name: str = ""

    def contains(self, az: np.ndarray) -> np.ndarray:
        az = np.mod(az, 360.0)
        a0, a1 = self.az_from % 360.0, self.az_to % 360.0
        return (az >= a0) & (az < a1) if a0 <= a1 else (az >= a0) | (az < a1)


@dataclass
class PitDesign:
    """An editable pit design.

    Attributes:
        floor: floor polygon vertices ``[(x, y), ...]`` (m), in order, not closed.
        floor_rl: floor elevation (m).
        bench_height: bench height (m).
        batter: default bench face angle (degrees).
        berm: default berm width (m).
        ramp_width: ramp width (m); 0 for no ramp.
        ramp_grade: ramp grade (%).
        sectors: optional per-azimuth overrides of batter, berm and ramp.
        name: design label.
        ramp_az: azimuth (degrees, seen from the floor centroid) where the spiral road reaches the floor.
        ramp_dir: 1 = the road climbs clockwise in plan, -1 = anticlockwise.
    """

    floor: list[tuple[float, float]]
    floor_rl: float
    bench_height: float = 15.0
    batter: float = 75.0
    berm: float = 6.0
    ramp_width: float = 0.0
    ramp_grade: float = 10.0
    sectors: list[Sector] = field(default_factory=list)
    name: str = "design"
    ramp_az: float = 180.0
    ramp_dir: float = 1.0

    def polygon(self) -> Polygon:
        """The floor as a shapely polygon (validated)."""
        if len(self.floor) < 3:
            raise ValueError("the floor needs at least 3 vertices")
        poly = Polygon(self.floor)
        if not poly.is_valid or poly.area <= 0:
            raise ValueError("the floor polygon is invalid (self-intersecting or zero area)")
        return poly

    def wall_parameters(self, az: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """Batter angle, berm and ramp flag for outward azimuths ``az``."""
        batter = np.full(az.shape, float(self.batter))
        berm = np.full(az.shape, float(self.berm))
        ramp = np.zeros(az.shape, bool)
        for s in self.sectors:
            m = s.contains(az)
            batter[m], berm[m], ramp[m] = s.batter, s.berm, s.ramp
        if self.ramp_width > 0 and not self.sectors:
            ramp[:] = False
        return batter, berm, ramp

    def bench_width(self, batter: np.ndarray, berm: np.ndarray, ramp: np.ndarray) -> np.ndarray:
        """Horizontal width of one bench (face + berm, plus ramp where it runs) (m)."""
        return self.bench_height / np.tan(np.radians(batter)) + berm + np.where(ramp, self.ramp_width, 0.0)

    def inter_ramp_angle(self, batter: float, berm: float) -> float:
        """Inter-ramp angle for a batter and berm (degrees)."""
        return float(np.degrees(np.arctan(self.bench_height / (self.bench_height / np.tan(np.radians(batter)) + berm))))


def distance_to_polygon(x: np.ndarray, y: np.ndarray, poly: Polygon) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Distance from points to a polygon boundary, outward azimuth and index of the nearest edge.

    Returns:
        ``(distance, azimuth, edge_index)``; points inside the polygon have distance 0.
    """
    ring = np.asarray(poly.exterior.coords)
    p0, p1 = ring[:-1], ring[1:]
    px, py = x.ravel()[:, None], y.ravel()[:, None]
    ex, ey = (p1 - p0)[:, 0][None, :], (p1 - p0)[:, 1][None, :]
    seg2 = np.maximum(ex ** 2 + ey ** 2, 1e-12)
    t = np.clip(((px - p0[:, 0]) * ex + (py - p0[:, 1]) * ey) / seg2, 0.0, 1.0)
    nx_, ny_ = p0[:, 0] + t * ex, p0[:, 1] + t * ey
    d2 = (px - nx_) ** 2 + (py - ny_) ** 2
    k = np.argmin(d2, axis=1)
    rows = np.arange(len(k))
    dist = np.sqrt(d2[rows, k])
    dx, dy = px[:, 0] - nx_[rows, k], py[:, 0] - ny_[rows, k]
    az = np.mod(np.degrees(np.arctan2(dx, dy)), 360.0)
    from shapely import contains_xy

    inside = contains_xy(poly, x.ravel(), y.ravel())
    dist[inside] = 0.0
    return dist.reshape(x.shape), az.reshape(x.shape), k.reshape(x.shape)


def build_pit_surface(design: PitDesign, topo: Grid) -> tuple[Grid, dict[str, np.ndarray]]:
    """Designed pit surface clipped to topography.

    Args:
        design: the pit design.
        topo: topography grid (defines the output grid).

    Returns:
        ``(pit, fields)``: the pit surface grid (= topography outside the pit) and per-cell arrays
        ``distance``, ``azimuth``, ``edge`` (nearest floor edge), ``design_z`` (unclipped design) and
        ``in_pit`` (cells where the pit is below topography).
    """
    poly = design.polygon()
    H = design.bench_height
    ny, nx = topo.shape
    # only cells the pit can reach: floor outline + (benches up to the highest ground) x the widest bench
    az_all = np.arange(0.0, 360.0, 1.0)
    w_max = float(np.max(design.bench_width(*design.wall_parameters(az_all))))
    top = float(np.nanmax(topo.z)) if np.isfinite(topo.z).any() else design.floor_rl
    reach = (np.ceil(max(top - design.floor_rl, 0.0) / H) + 1) * w_max + topo.cell
    if design.ramp_width > 0 and not any(s.ramp for s in design.sectors):
        # every lap of the spiral road pushes the wall out by one road width
        laps = max(top - design.floor_rl, 0.0) / (max(design.ramp_grade, 0.1) / 100.0 * max(poly.length, 1.0))
        reach += design.ramp_width * (min(np.ceil(laps), 50) + 2)
    bx0, by0, bx1, by1 = poly.bounds
    i0 = int(np.clip(np.floor((bx0 - reach - topo.x0) / topo.cell), 0, nx))
    i1 = int(np.clip(np.ceil((bx1 + reach - topo.x0) / topo.cell) + 1, 0, nx))
    j0 = int(np.clip(np.floor((by0 - reach - topo.y0) / topo.cell), 0, ny))
    j1 = int(np.clip(np.ceil((by1 + reach - topo.y0) / topo.cell) + 1, 0, ny))
    gx, gy = topo.mesh()
    gx, gy, tz = gx[j0:j1, i0:i1], gy[j0:j1, i0:i1], topo.z[j0:j1, i0:i1]
    d_, az_, edge_ = distance_to_polygon(gx, gy, poly)
    batter_, berm_, ramp_ = design.wall_parameters(az_)
    spiral = design.ramp_width > 0 and not any(s.ramp for s in design.sectors)
    if spiral:
        ramp_ = np.zeros_like(ramp_)
    face = H / np.tan(np.radians(batter_))
    w = design.bench_width(batter_, berm_, ramp_)
    tanb = np.tan(np.radians(batter_))

    def invdist(dd):          # bench profile: height above the floor at horizontal distance dd
        k = np.floor(dd / w)
        r = dd - k * w
        return k * H + np.minimum(r, face) * tanb

    road_ = np.zeros(d_.shape, bool)
    if spiral:
        z_rel, road_ = _spiral_ramp(design, poly, gx, gy, d_, w, face, tanb, invdist,
                                    float(np.nanmax(tz)) - design.floor_rl if np.isfinite(tz).any() else 0.0)
    else:
        z_rel = invdist(d_)
    z_ = design.floor_rl + z_rel
    # full-size fields; outside the reach the pit is the topography
    d = np.full(topo.shape, np.inf)
    az = np.zeros(topo.shape)
    edge = np.full(topo.shape, -1, dtype=int)
    z = np.full(topo.shape, np.inf)
    b0, m0, r0 = design.wall_parameters(np.zeros(1))
    batter, berm = np.full(topo.shape, float(b0[0])), np.full(topo.shape, float(m0[0]))
    ramp = np.full(topo.shape, bool(r0[0]))
    road = np.zeros(topo.shape, bool)
    win = (slice(j0, j1), slice(i0, i1))
    road[win] = road_
    d[win], az[win], edge[win], z[win] = d_, az_, edge_, z_
    batter[win], berm[win], ramp[win] = batter_, berm_, ramp_
    pit_z = topo.z.copy()
    pit_z[win] = np.where(np.isnan(tz), np.nan, np.minimum(z_, tz))
    in_pit = pit_z < topo.z - 1e-6
    road &= in_pit
    return topo.like(pit_z), {"distance": d, "azimuth": az, "edge": edge, "design_z": z, "in_pit": in_pit,
                              "batter": batter, "berm": berm, "ramp": ramp, "road": road}


def _floor_chainage(x: np.ndarray, y: np.ndarray, poly: Polygon) -> np.ndarray:
    """Distance along the floor outline (from its first vertex, in vertex order) of the nearest outline point."""
    ring = np.asarray(poly.exterior.coords)
    p0, p1 = ring[:-1], ring[1:]
    seg = p1 - p0
    seg_len = np.hypot(seg[:, 0], seg[:, 1])
    cum = np.concatenate([[0.0], np.cumsum(seg_len)[:-1]])
    px, py = x.ravel()[:, None], y.ravel()[:, None]
    seg2 = np.maximum(seg_len ** 2, 1e-12)
    t = np.clip(((px - p0[:, 0]) * seg[:, 0] + (py - p0[:, 1]) * seg[:, 1]) / seg2, 0.0, 1.0)
    d2 = (px - p0[:, 0] - t * seg[:, 0]) ** 2 + (py - p0[:, 1] - t * seg[:, 1]) ** 2
    k = np.argmin(d2, axis=1)
    rows = np.arange(len(k))
    return (cum[k] + t[rows, k] * seg_len[k]).reshape(x.shape)


def _ramp_start_chainage(design: PitDesign, poly: Polygon) -> float:
    """Chainage of the outline point in the ramp azimuth, seen from the floor centroid."""
    from shapely.geometry import LineString

    c = poly.centroid
    a = np.radians(design.ramp_az % 360.0)
    far = 10 * (poly.length + 1.0)
    hit = LineString([(c.x, c.y), (c.x + far * np.sin(a), c.y + far * np.cos(a))]).intersection(poly.exterior)
    pts = [hit] if hit.geom_type == "Point" else list(getattr(hit, "geoms", []))
    if not pts:
        return 0.0
    pt = max(pts, key=lambda q: q.distance(c))
    return float(poly.exterior.project(pt))


def _spiral_ramp(design: PitDesign, poly: Polygon, gx, gy, d, w, face, tanb, invdist, top: float):
    """Height above the floor with a spiral road cut into the walls, and the road cells.

    Every place on the wall belongs to the nearest point of the floor outline; its distance along the outline
    (chainage) says where it is on a lap. The road climbs ``grade`` per metre of outline, so one lap rises
    grade x floor perimeter and the road keeps the set grade along the walls (around the corners it stays level,
    as it swings round them). Going outward from the floor the wall follows the bench profile, but every road
    crossing below adds a flat strip of the road width (the road), pushing everything above it outward.
    """
    H, W, g = design.bench_height, design.ramp_width, max(design.ramp_grade, 0.1) / 100.0
    P0 = max(float(poly.length), 1e-6)
    lap_rise = g * P0
    n_laps = int(min(np.ceil(max(top, 0.0) / lap_rise), 50)) + 1
    s = _floor_chainage(gx, gy, poly)
    s0 = _ramp_start_chainage(design, poly)
    # going up "clockwise" (dir = 1) runs against the outline order when the outline is anticlockwise
    sgn = np.sign(design.ramp_dir or 1.0) * (-1.0 if poly.exterior.is_ccw else 1.0)
    frac = np.mod((s - s0) / P0 * sgn, 1.0)
    n = np.arange(n_laps)
    zr = (frac[..., None] + n) * lap_rise                    # road heights above the floor here, rising lap by lap
    k = np.floor(zr / H)
    base = k * w[..., None] + (zr - k * H) / tanb[..., None]   # inverse of the bench profile (rise on the face)
    start = base + n * W                                     # each earlier crossing has pushed the wall out by W
    end = start + W
    valid = zr <= top + H
    start, end = np.where(valid, start, np.inf), np.where(valid, end, np.inf)
    dd = d[..., None]
    on = (dd >= start) & (dd < end)
    road = on.any(-1)
    m = (end <= dd).sum(-1)
    z_off = invdist(np.maximum(d - m * W, 0.0))
    z_road = np.take_along_axis(zr, np.argmax(on, -1)[..., None], -1)[..., 0]
    return np.where(road, z_road, z_off), road
