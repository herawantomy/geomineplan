"""Read an existing pit (a shell or a pit design made in another program) as a surface on the topography grid.

Accepted files:

* **DXF** (ASCII): 3DFACE triangles and polyface meshes are used as the surface. A DXF with only strings
  (3D polylines, LWPOLYLINE contours at their elevation, e.g. bench crest and toe strings) is triangulated
  from the string points and clipped to the largest closed string (the pit crest).
* **.tridb** wireframe: all triangulations, or one by name; overlaps keep the lowest elevation (the pit floor
  of a closed shell solid).
* **CSV** of x, y, z grid points, or an ESRI ASCII grid (**.asc**), as for the topography.

The pit surface is never above the ground: where it is higher, or where the file has no data, the
topography is kept.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from .grid import Grid
from .io import Mesh, mesh_to_grid, read_asc, read_grid_csv, read_tridb

SURFACE_SUFFIXES = (".dxf", ".tridb", ".csv", ".asc")
MAX_TOPO_CELLS = 1_000_000        # a topography without a set cell size is made coarser above this


def _dxf_pairs(path: Path) -> list[tuple[int, str]]:
    raw = path.read_bytes()
    if raw[:22] == b"AutoCAD Binary DXF\r\n\x1a\x00":
        raise ValueError("binary DXF is not supported: save the DXF as ASCII")
    lines = raw.decode("utf-8", errors="replace").splitlines()
    out = []
    for i in range(0, len(lines) - 1, 2):
        try:
            out.append((int(lines[i].strip()), lines[i + 1].strip()))
        except ValueError:
            continue
    return out


def _entities(pairs: list[tuple[int, str]]) -> list[tuple[str, list[tuple[int, str]]]]:
    """Entities of the ENTITIES section as (type, group pairs)."""
    ents: list[tuple[str, list[tuple[int, str]]]] = []
    inside = False
    for k, (code, val) in enumerate(pairs):
        if code == 2 and k and pairs[k - 1] == (0, "SECTION"):
            inside = val.upper() == "ENTITIES"
            continue
        if not inside:
            continue
        if code == 0:
            if val == "ENDSEC":
                inside = False
                continue
            ents.append((val.upper(), []))
        elif ents:
            ents[-1][1].append((code, val))
    return ents


def _num(groups: list[tuple[int, str]], code: int, default: float = 0.0) -> float:
    for c, v in groups:
        if c == code:
            try:
                return float(v)
            except ValueError:
                return default
    return default


def read_dxf(path: str | Path) -> tuple[Mesh | None, list[np.ndarray]]:
    """Triangles (3DFACE, polyface mesh) and strings (3D polyline, LWPOLYLINE, LINE) of an ASCII DXF.

    Returns:
        ``(mesh or None, strings)``; each string is an (n, 3) array, closed strings repeat the first point.
    """
    ents = _entities(_dxf_pairs(Path(path)))
    verts: list[tuple[float, float, float]] = []
    tris: list[tuple[int, int, int]] = []
    strings: list[np.ndarray] = []

    def add_face(pts: list[tuple[float, float, float]]) -> None:
        b = len(verts)
        verts.extend(pts[:3])
        tris.append((b, b + 1, b + 2))
        if len(pts) == 4 and pts[3] != pts[2]:
            verts.append(pts[3])
            tris.append((b, b + 2, b + 3))

    i = 0
    while i < len(ents):
        kind, g = ents[i]
        if kind == "3DFACE":
            add_face([(_num(g, 10 + j), _num(g, 20 + j), _num(g, 30 + j)) for j in range(4)])
        elif kind == "LWPOLYLINE":
            elev = _num(g, 38)
            xs = [float(v) for c, v in g if c == 10]
            ys = [float(v) for c, v in g if c == 20]
            pts = np.column_stack([xs, ys, np.full(len(xs), elev)]) if xs else np.empty((0, 3))
            if int(_num(g, 70)) & 1 and len(pts):
                pts = np.vstack([pts, pts[:1]])
            if len(pts) >= 2:
                strings.append(pts)
        elif kind == "LINE":
            strings.append(np.array([[_num(g, 10), _num(g, 20), _num(g, 30)], [_num(g, 11), _num(g, 21), _num(g, 31)]]))
        elif kind == "POLYLINE":
            flag = int(_num(g, 70))
            elev = 0.0 if flag & (8 | 16 | 64) else _num(g, 30)      # a 2D polyline has its elevation here
            pv: list[tuple[float, float, float]] = []
            faces: list[list[int]] = []
            i += 1
            while i < len(ents) and ents[i][0] == "VERTEX":
                vg = ents[i][1]
                vf = int(_num(vg, 70))
                if flag & 64 and vf & 128 and not vf & 64:           # polyface face record
                    idx = [abs(int(_num(vg, c))) for c in (71, 72, 73, 74)]
                    faces.append([k for k in idx if k > 0])
                else:
                    pv.append((_num(vg, 10), _num(vg, 20), _num(vg, 30) or elev))
                i += 1
            if flag & 64:
                for f in faces:
                    if len(f) >= 3 and max(f) <= len(pv):
                        add_face([pv[k - 1] for k in f[:4]])
            elif len(pv) >= 2:
                pts = np.array(pv)
                if flag & 1:
                    pts = np.vstack([pts, pts[:1]])
                strings.append(pts)
            continue                                               # SEQEND (or next entity) is handled next
        i += 1
    mesh = Mesh(np.array(verts, float), np.array(tris, int), Path(path).stem) if tris else None
    return mesh, strings


def _area(pts: np.ndarray) -> float:
    x, y = pts[:, 0], pts[:, 1]
    return 0.5 * abs(float(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1))))


def _strings_surface(strings: list[np.ndarray], topo: Grid) -> Grid:
    """Surface from strings: triangulate all string points, clip to the largest closed string (the crest)."""
    from scipy.spatial import Delaunay
    from shapely import contains_xy
    from shapely.geometry import Polygon

    pts = np.vstack(strings)
    pts = np.unique(np.round(pts, 3), axis=0)
    if len(pts) < 3:
        raise ValueError("the DXF strings have fewer than 3 points")
    tri = Delaunay(pts[:, :2])
    g = mesh_to_grid(Mesh(pts, tri.simplices, "strings"), topo.cell, _bounds(topo), mode="min")
    closed = [s for s in strings if len(s) >= 4 and np.allclose(s[0, :2], s[-1, :2])]
    if closed:
        crest = max(closed, key=_area)
        gx, gy = g.mesh()
        inside = contains_xy(Polygon(crest[:, :2]).buffer(g.cell * 0.5), gx, gy)
        g = g.like(np.where(inside, g.z, np.nan))
    return g


def _densify(s: np.ndarray, step: float) -> np.ndarray:
    """String points with extra ones so that no gap is longer than ``step`` (long contour segments hold)."""
    n = np.maximum(np.ceil(np.hypot(*np.diff(s[:, :2], axis=0).T) / step).astype(int), 1)
    k = np.repeat(np.arange(len(n)), n)
    f = (np.arange(len(k)) - np.repeat(np.cumsum(n) - n, n)) / n[k]
    return np.vstack([s[k] + (s[k + 1] - s[k]) * f[:, None], s[-1:]])


def _topo_cell(dx: float, dy: float, start: float) -> float:
    """``start``, or the smallest multiple of it that keeps the grid within ``MAX_TOPO_CELLS``."""
    k = 1
    while (dx / (start * k) + 1) * (dy / (start * k) + 1) > MAX_TOPO_CELLS:
        k += 1
    return start * k


def topography_from_dxf(path: str | Path, cell: float | None = None) -> Grid:
    """Ground surface from a DXF: its triangles, or its contour / survey strings triangulated.

    Strings at elevation 0 are left out when all the others are far from 0 (map frames, title blocks).

    Args:
        path: ASCII DXF.
        cell: grid cell (m); ``None`` = 5 m, coarser when the area would need more than ``MAX_TOPO_CELLS`` cells.

    Raises:
        ValueError: nothing usable in the file, or strings without elevations.
    """
    mesh, strings = read_dxf(path)
    if mesh is not None:
        v = mesh.vertices
        size = np.ptp(v[:, :2], axis=0)
        return mesh_to_grid(mesh, cell or _topo_cell(*size, 5.0), mode="max")
    if not strings:
        raise ValueError("the DXF has no 3DFACE, polyface mesh or polyline")
    up = [s for s in strings if np.any(s[:, 2] != 0)]
    if up and min(float(np.abs(s[:, 2]).min()) for s in up) > 50:
        strings = up
    pts = np.vstack(strings)
    if np.ptp(pts[:, 2]) < 1e-6:
        raise ValueError("the DXF strings are all at one elevation: export the contours with their elevations (3D)")
    step = cell or _topo_cell(*np.ptp(pts[:, :2], axis=0), 5.0)
    pts = np.vstack([_densify(s, step) for s in strings])
    _, keep = np.unique(np.round(pts[:, :2], 3), axis=0, return_index=True)
    return Grid.from_points(pd.DataFrame(pts[keep], columns=["x", "y", "z"]), step)


def topography_from_asc(path: str | Path, cell: float | None = None) -> Grid:
    """Ground surface from an ESRI ASCII grid, keeping every n-th point when a coarser grid is wanted.

    Args:
        path: ``.asc`` file.
        cell: wanted cell (m), rounded to a multiple of the file's own (never finer); ``None`` = the file's own,
            coarser when the file has more than ``MAX_TOPO_CELLS`` cells.
    """
    g = read_asc(path)
    ny, nx = g.shape
    want = cell or _topo_cell((nx - 1) * g.cell, (ny - 1) * g.cell, g.cell)
    k = max(int(round(want / g.cell)), 1)
    return g if k == 1 else Grid(g.x0, g.y0, g.cell * k, g.z[::k, ::k].copy())


def _bounds(topo: Grid) -> tuple[float, float, float, float]:
    ny, nx = topo.shape
    return (topo.x0, topo.y0, topo.x0 + (nx - 1) * topo.cell, topo.y0 + (ny - 1) * topo.cell)


def surface_from_file(path: str | Path, topo: Grid, name: str | None = None) -> tuple[Grid, dict[str, Any]]:
    """Pit surface from a DXF, .tridb, grid CSV or .asc, on the topography grid and never above the ground.

    Args:
        path: the file.
        topo: topography grid (the result uses its cells).
        name: .tridb triangulation name; ``None`` uses all of them.

    Returns:
        ``(surface, info)``; info gives the source kind, triangles or strings read and the area cut below ground.
    """
    path = Path(path)
    suffix = path.suffix.lower()
    info: dict[str, Any] = {"file": path.name}
    if suffix == ".dxf":
        mesh, strings = read_dxf(path)
        if mesh is not None:
            g = mesh_to_grid(mesh, topo.cell, _bounds(topo), mode="min")
            info.update(source="DXF triangles", triangles=int(len(mesh.triangles)))
        elif strings:
            g = _strings_surface(strings, topo)
            info.update(source="DXF strings (triangulated)", strings=len(strings))
        else:
            raise ValueError("the DXF has no 3DFACE, polyface mesh or polyline")
    elif suffix == ".tridb":
        meshes = read_tridb(path, [name] if name else None)
        if not meshes:
            raise ValueError("the .tridb has no triangulation")
        v, t, off = [], [], 0
        for m in meshes.values():
            v.append(m.vertices)
            t.append(m.triangles + off)
            off += len(m.vertices)
        g = mesh_to_grid(Mesh(np.vstack(v), np.vstack(t), path.stem), topo.cell, _bounds(topo), mode="min")
        info.update(source="tridb", triangulations=list(meshes), triangles=int(sum(len(x) for x in t)))
    elif suffix in (".csv", ".asc"):
        src = read_grid_csv(path) if suffix == ".csv" else read_asc(path)
        di, dj = (src.x0 - topo.x0) / topo.cell, (src.y0 - topo.y0) / topo.cell
        if abs(src.cell - topo.cell) < 1e-6 and abs(di - round(di)) < 1e-3 and abs(dj - round(dj)) < 1e-3:
            z = np.full(topo.shape, np.nan)                     # same cells: copy, no interpolation at the edge
            i0, j0 = int(round(di)), int(round(dj))
            sj, si = src.shape
            a, b = max(j0, 0), min(j0 + sj, topo.shape[0])
            c, d = max(i0, 0), min(i0 + si, topo.shape[1])
            if a < b and c < d:
                z[a:b, c:d] = src.z[a - j0:b - j0, c - i0:d - i0]
            g = topo.like(z)
        else:
            gx, gy = topo.mesh()
            g = topo.like(src.sample(gx.ravel(), gy.ravel()).reshape(gx.shape))
        info.update(source="grid CSV" if suffix == ".csv" else "ASCII grid")
    else:
        raise ValueError(f"use a {' / '.join(SURFACE_SUFFIXES)} file")
    if g.z.shape != topo.shape:                                   # rounding in the cell count
        gx, gy = topo.mesh()
        g = topo.like(g.sample(gx.ravel(), gy.ravel()).reshape(gx.shape))
    z = np.where(np.isnan(g.z), topo.z, np.fmin(g.z, topo.z))
    below = (z < topo.z - 0.5)
    if not below.any():
        raise ValueError("the surface is nowhere below the topography: check the file is in the project coordinates")
    info.update(area_ha=round(float(below.sum()) * topo.cell ** 2 / 1e4, 2),
                floor_rl=round(float(np.nanmin(z[below])), 1))
    return topo.like(z), info
