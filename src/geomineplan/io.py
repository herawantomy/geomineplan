"""Readers for common mine-planning inputs.

* **Micromine extended data files** (``.DAT``, block models): a text banner, an XML metadata block (encoding,
  rotation, block dimensions), zero padding, then a field table (``N VARIABLES`` and one line per field:
  name, type, width, decimals) and fixed-length binary records ended by CR LF. Real fields are little-endian
  float64; character fields are fixed-width text. Layout found by inspecting files (clean-room).
* **.tridb wireframe databases** (SQLite): one geometry blob per triangulation (layout documented in
  :func:`_parse_tridb_blob`).
* Plain **CSV** block models and point surfaces.

Readers never write next to their input files.
"""

from __future__ import annotations

import re
import sqlite3
import struct
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from .grid import Grid

# ------------------------------------------------------------------------------------- Micromine .DAT


@dataclass
class Rotation:
    """Block-model rotation about a pivot (degrees, Micromine convention for the stored angle)."""

    angle_z: float = 0.0
    pivot_x: float = 0.0
    pivot_y: float = 0.0

    def to_world(self, x: np.ndarray, y: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """Rotate stored (model-frame) coordinates into real-world coordinates.

        The stored ``rotation-z`` is applied clockwise (negative mathematical angle) about the pivot.
        """
        if self.angle_z % 360 == 0:
            return np.asarray(x, float), np.asarray(y, float)
        a = np.radians(-self.angle_z)
        dx, dy = np.asarray(x, float) - self.pivot_x, np.asarray(y, float) - self.pivot_y
        return (self.pivot_x + dx * np.cos(a) - dy * np.sin(a),
                self.pivot_y + dx * np.sin(a) + dy * np.cos(a))


def _dat_rotation(xml: str) -> Rotation:
    try:
        root = ET.fromstring(xml)
    except ET.ParseError:
        return Rotation()
    for mo in root.iter("meta-object"):
        if mo.get("type") == "rotation":
            d = mo.find("data")
            if d is not None:
                return Rotation(float(d.get("rotation-z", 0)), float(d.get("pivot-x", 0)), float(d.get("pivot-y", 0)))
    return Rotation()


def read_micromine_dat(path: str | Path, world_coordinates: bool = True) -> pd.DataFrame:
    """Read a Micromine extended data file (block model or point file).

    Args:
        path: the ``.DAT`` file (read only).
        world_coordinates: if the file declares a rotation, rotate ``EAST``/``NORTH`` into real-world
            coordinates (columns are replaced; the model-frame values are kept as ``EAST_MODEL``/``NORTH_MODEL``).

    Returns:
        One row per record, one column per field (upper-case field names as in the file).

    Raises:
        ValueError: the file has no field table or a record length that does not match it.
    """
    raw = Path(path).read_bytes()
    m = re.search(rb"(\d+)\s*VARIABLES\r?\n", raw)
    if m is None:
        raise ValueError(f"{Path(path).name}: no 'N VARIABLES' field table found")
    n = int(m.group(1))
    pos = m.end()
    fields = []
    for _ in range(n):
        end = raw.index(b"\n", pos)
        parts = raw[pos:end].decode("ascii", "replace").split()
        if len(parts) < 3:
            raise ValueError(f"{Path(path).name}: bad field line {parts!r}")
        name, typ, width = parts[0], parts[1].upper(), int(parts[2])
        fields.append((name, typ, 8 if typ in ("R", "N") else width))
        pos = end + 1
    rec = sum(w for _, _, w in fields) + 2
    body = len(raw) - pos
    if body % rec:
        raise ValueError(f"{Path(path).name}: data length {body} is not a multiple of the record length {rec}")
    nrec = body // rec
    arr = np.frombuffer(raw, dtype=np.uint8, count=nrec * rec, offset=pos).reshape(nrec, rec)
    cols: dict[str, np.ndarray] = {}
    off = 0
    for name, typ, w in fields:
        chunk = np.ascontiguousarray(arr[:, off:off + w])
        if typ in ("R", "N"):
            cols[name] = chunk.view("<f8").ravel()
        else:
            cols[name] = np.array([bytes(r).decode("latin-1").strip() for r in chunk])
        off += w
    df = pd.DataFrame(cols)
    xml_m = re.search(rb"<\?xml.*?</metadata>", raw[:m.start()], re.S)
    rot = _dat_rotation(xml_m.group(0).decode("utf-8", "replace")) if xml_m else Rotation()
    if world_coordinates and rot.angle_z % 360 and {"EAST", "NORTH"} <= set(df.columns):
        df["EAST_MODEL"], df["NORTH_MODEL"] = df["EAST"].to_numpy(), df["NORTH"].to_numpy()
        df["EAST"], df["NORTH"] = rot.to_world(df["EAST_MODEL"].to_numpy(), df["NORTH_MODEL"].to_numpy())
    df.attrs["rotation_z"] = rot.angle_z
    return df


# ------------------------------------------------------------------------------------- .tridb


@dataclass
class Mesh:
    """A triangulation: ``vertices`` (n, 3) and ``triangles`` (m, 3) 0-based vertex indices."""

    vertices: np.ndarray
    triangles: np.ndarray
    name: str = ""


def _parse_tridb_blob(blob: bytes, name: str) -> Mesh:
    """Geometry blob, little-endian: header ``int32 -1, version, n_guid, 0, int32, int32`` + GUID text, then
    sections ``int64 size, int64 id`` + data (1/2/3 = x/y/z float64, 4 = int32 triangle triples)."""
    if len(blob) < 24 or struct.unpack_from("<i", blob, 0)[0] != -1:
        raise ValueError(f"triangulation {name!r}: unknown geometry layout")
    off = 24 + struct.unpack_from("<i", blob, 8)[0]
    sec: dict[int, bytes] = {}
    while off + 16 <= len(blob):
        size, sid = struct.unpack_from("<qq", blob, off)
        off += 16
        if size < 0 or off + size > len(blob):
            raise ValueError(f"triangulation {name!r}: section {sid} runs past the end of the blob")
        sec[sid] = blob[off:off + size]
        off += size
    if not all(k in sec for k in (1, 2, 3, 4)):
        raise ValueError(f"triangulation {name!r}: missing coordinate or triangle section")
    x, y, z = (np.frombuffer(sec[k], "<f8") for k in (1, 2, 3))
    tri = np.frombuffer(sec[4], "<i4").reshape(-1, 3)
    return Mesh(np.column_stack([x, y, z]), tri.copy(), name)


def read_tridb(path: str | Path, names: list[str] | None = None) -> dict[str, Mesh]:
    """Read triangulations from a ``.tridb`` file (opened read-only and immutable).

    Args:
        path: the ``.tridb`` file.
        names: triangulation names to read; ``None`` reads all non-empty ones.

    Returns:
        ``{name: Mesh}``.

    Raises:
        KeyError: a requested name is not in the file.
    """
    # absolute() keeps a mapped drive letter; resolve() would turn it into a UNC path that SQLite rejects
    uri = Path(path).absolute().as_uri() + "?mode=ro&immutable=1"
    con = sqlite3.connect(uri, uri=True)
    try:
        rows = con.execute("SELECT g.Name, m.Geometry FROM GeneralInformation g JOIN Geometry m ON m.ID = g.ID "
                           "ORDER BY g.ID").fetchall()
    finally:
        con.close()
    found = {n: b for n, b in rows}
    if names is not None:
        missing = [n for n in names if n not in found]
        if missing:
            raise KeyError(f"not in {Path(path).name}: {missing}")
        found = {n: found[n] for n in names}
    out = {}
    for n, b in found.items():
        mesh = _parse_tridb_blob(b, n)
        if len(mesh.triangles):
            out[n] = mesh
    return out


def mesh_to_grid(mesh: Mesh, cell: float, bounds: tuple[float, float, float, float] | None = None,
                 mode: str = "max") -> Grid:
    """Rasterise a surface triangulation to a grid by linear interpolation on its own triangles.

    Args:
        mesh: surface triangulation (one z per x, y; for closed solids use ``mode``).
        cell: grid cell size (m).
        bounds: ``(xmin, ymin, xmax, ymax)``; default the mesh extent.
        mode: for overlapping triangles keep the ``"max"`` (top) or ``"min"`` (bottom) elevation.

    Returns:
        Grid with NaN outside the mesh.
    """
    if mode not in ("max", "min"):
        raise ValueError("mode must be 'max' or 'min'")
    v = mesh.vertices
    xmin, ymin, xmax, ymax = bounds or (v[:, 0].min(), v[:, 1].min(), v[:, 0].max(), v[:, 1].max())
    nx = int(np.floor((xmax - xmin) / cell)) + 1
    ny = int(np.floor((ymax - ymin) / cell)) + 1
    z = np.full((ny, nx), np.nan)
    better = np.fmax if mode == "max" else np.fmin
    tri = v[mesh.triangles]                                   # (m, 3, 3)
    # per triangle: fill the cell centres inside it with the plane elevation (barycentric)
    for (x1, y1, z1), (x2, y2, z2), (x3, y3, z3) in tri:
        det = (y2 - y3) * (x1 - x3) + (x3 - x2) * (y1 - y3)
        if abs(det) < 1e-12:
            continue                                          # vertical or degenerate in plan
        i0 = max(int(np.ceil((min(x1, x2, x3) - xmin) / cell)), 0)
        i1 = min(int(np.floor((max(x1, x2, x3) - xmin) / cell)), nx - 1)
        j0 = max(int(np.ceil((min(y1, y2, y3) - ymin) / cell)), 0)
        j1 = min(int(np.floor((max(y1, y2, y3) - ymin) / cell)), ny - 1)
        if i0 > i1 or j0 > j1:
            continue
        gx, gy = np.meshgrid(xmin + cell * np.arange(i0, i1 + 1), ymin + cell * np.arange(j0, j1 + 1))
        a = ((y2 - y3) * (gx - x3) + (x3 - x2) * (gy - y3)) / det
        b = ((y3 - y1) * (gx - x3) + (x1 - x3) * (gy - y3)) / det
        c = 1.0 - a - b
        inside = (a >= -1e-9) & (b >= -1e-9) & (c >= -1e-9)
        if not inside.any():
            continue
        zz = np.where(inside, a * z1 + b * z2 + c * z3, np.nan)
        block = z[j0:j1 + 1, i0:i1 + 1]
        z[j0:j1 + 1, i0:i1 + 1] = better(block, zz)
    return Grid(float(xmin), float(ymin), float(cell), z)


# ------------------------------------------------------------------------------------- CSV


def read_block_csv(path: str | Path, columns: dict[str, str] | None = None) -> pd.DataFrame:
    """Read a CSV block model and rename columns to the standard names.

    Args:
        path: CSV file.
        columns: ``{standard_name: your_column}``, e.g. ``{"x": "XC", "au": "AU_FIN"}``.

    Returns:
        The block model with standard column names where mapped.
    """
    df = pd.read_csv(path)
    if columns:
        df = df.rename(columns={src: std for std, src in columns.items()})
    return df


def read_grid_csv(path: str | Path) -> Grid:
    """Read a surface saved as grid points (``x, y, z`` on a regular spacing, e.g. :meth:`Grid.to_points`).

    The cell size is the smallest x spacing; missing cells become NaN.
    """
    pts = pd.read_csv(path)
    xs, ys = np.unique(pts.x.to_numpy(float)), np.unique(pts.y.to_numpy(float))
    steps = np.diff(xs) if len(xs) > 1 else np.diff(ys)
    if not len(steps):
        raise ValueError(f"{Path(path).name}: needs at least two grid points")
    cell = float(np.round(steps.min(), 6))
    x0, y0 = float(xs.min()), float(ys.min())
    nx = int(round((xs.max() - x0) / cell)) + 1
    ny = int(round((ys.max() - y0) / cell)) + 1
    z = np.full((ny, nx), np.nan)
    i = np.round((pts.x.to_numpy(float) - x0) / cell).astype(int)
    j = np.round((pts.y.to_numpy(float) - y0) / cell).astype(int)
    z[j, i] = pts.z.to_numpy(float)
    return Grid(x0, y0, cell, z)


def read_asc(path: str | Path) -> Grid:
    """Read an ESRI ASCII grid (``.asc``: ncols, nrows, xllcorner or xllcenter, ..., cellsize, NODATA_value).

    The first data row is the northern edge. Corner coordinates are moved to cell centres; no-data cells become NaN.

    Raises:
        ValueError: not an ESRI ASCII grid, cells that are not square, or the wrong number of values.
    """
    name = Path(path).name
    text = Path(path).read_text(encoding="utf-8-sig", errors="replace")
    head: dict[str, float] = {}
    pos = 0
    while pos < len(text):
        end = text.find("\n", pos)
        end = len(text) if end < 0 else end
        parts = text[pos:end].split()
        if parts:
            if not parts[0][0].isalpha() or parts[0].lower() == "nan":
                break
            try:
                head[parts[0].lower()] = float(parts[1])
            except (IndexError, ValueError):
                raise ValueError(f"{name}: not an ESRI ASCII grid (header line {text[pos:end][:60]!r})") from None
        pos = end + 1
    if "cellsize" not in head and "dx" in head and "dy" in head:
        if abs(head["dx"] - head["dy"]) > 1e-6 * abs(head["dx"]):
            raise ValueError(f"{name}: the cells are not square (dx {head['dx']:g}, dy {head['dy']:g})")
        head["cellsize"] = head["dx"]
    missing = [k for k in ("ncols", "nrows", "cellsize") if k not in head]
    missing += [f"{a}llcorner" for a in "xy" if f"{a}llcorner" not in head and f"{a}llcenter" not in head]
    if missing:
        raise ValueError(f"{name}: not an ESRI ASCII grid (no {', '.join(missing)} in the header)")
    nx, ny, cell = int(head["ncols"]), int(head["nrows"]), head["cellsize"]
    if nx < 2 or ny < 2 or not cell > 0:
        raise ValueError(f"{name}: needs at least 2 x 2 cells and a cell size above 0")
    try:
        z = np.array(text[pos:].split(), dtype=float)
    except ValueError as e:
        raise ValueError(f"{name}: a grid value is not a number ({e})") from None
    if z.size != nx * ny:
        raise ValueError(f"{name}: {z.size:,} values, but the header says {ny:,} rows x {nx:,} columns = {nx * ny:,}")
    z[z == head.get("nodata_value", -9999.0)] = np.nan
    if np.isnan(z).all():
        raise ValueError(f"{name}: every cell is no-data")
    x0, y0 = (head[f"{a}llcenter"] if f"{a}llcenter" in head else head[f"{a}llcorner"] + cell / 2 for a in "xy")
    return Grid(float(x0), float(y0), float(cell), z.reshape(ny, nx)[::-1].copy())


# ---------------------------------------------------------------------------------------- tridb writer

_TRIDB_SCHEMA = [
    "CREATE TABLE DatabaseInformation (Version INTEGER, CreateDateTime INTEGER, OriginalProject TEXT)",
    "CREATE TABLE GeneralInformation (ID INTEGER, Name TEXT, Code TEXT, Title TEXT, Colour INTEGER, "
    "CreateDateTime INTEGER, CreateBy TEXT, CreateCompany TEXT, EditDateTime INTEGER, EditBy TEXT, EditCompany TEXT, "
    "MetaNotes TEXT, Accuracy INTEGER, XMinimum REAL, XMaximum REAL, YMinimum REAL, YMaximum REAL, ZMinimum REAL, "
    "ZMaximum REAL, DTMPlane INTEGER, Volume REAL, SurfaceArea REAL, Validated INTEGER, IsLocked INTEGER, LockBy TEXT, "
    "LockReason TEXT, LockDateTime INTEGER, PRIMARY KEY (ID), UNIQUE (NAME))",
    "CREATE TABLE Geometry (ID INTEGER, Geometry BLOB, PRIMARY KEY (ID))",
    "CREATE TABLE UserAttributeDefinition (ID INTEGER, Name TEXT, Type INTEGER, Precision INTEGER, "
    "DefaultValueText TEXT, DefaultValueInteger INTEGER, DefaultValueReal REAL, Properties, PRIMARY KEY (ID))",
    "CREATE TABLE UserAttributeValue (TriangulationID INTEGER, AttributeID INTEGER, ValueText TEXT, "
    "ValueInteger INTEGER, ValueReal REAL, PRIMARY KEY (TriangulationID, AttributeID), "
    "FOREIGN KEY (AttributeID) REFERENCES UserAttributeDefinition (ID) ON DELETE CASCADE)",
    "CREATE TABLE PointAttributeDefinition (ID INTEGER, Name TEXT, Type INTEGER, Precision INTEGER, "
    "DefaultValueText TEXT, DefaultValueInteger INTEGER, DefaultValueReal REAL, PRIMARY KEY (ID))",
    "CREATE TABLE PointAttributeValue (TriangulationID INTEGER, AttributeID INTEGER, AttributeValues BLOB, "
    "PRIMARY KEY (TriangulationID, AttributeID), FOREIGN KEY (AttributeID) REFERENCES PointAttributeDefinition (ID) "
    "ON DELETE CASCADE)",
    "CREATE TABLE TriangleAttributeDefinition (ID INTEGER, Name TEXT, Type INTEGER, Precision INTEGER, "
    "DefaultValueText TEXT, DefaultValueInteger INTEGER, DefaultValueReal REAL, PRIMARY KEY (ID))",
    "CREATE TABLE TriangleAttributeValue (TriangulationID INTEGER, AttributeID INTEGER, AttributeValues BLOB, "
    "PRIMARY KEY (TriangulationID, AttributeID), FOREIGN KEY (AttributeID) REFERENCES TriangleAttributeDefinition (ID) "
    "ON DELETE CASCADE)",
    "CREATE TABLE DisplayProperties (TriangulationID INTEGER, SliceHatch TEXT, SilhouetteHatch TEXT, "
    "LabelPosition INTEGER, LabelOffset REAL,PRIMARY KEY (TriangulationID), FOREIGN KEY (TriangulationID) "
    "REFERENCES GeneralInformation (ID) ON DELETE CASCADE)",
    "CREATE TABLE GeometryProperties (TriangulationID INTEGER, GUID TEXT, Property TEXT, TextValue TEXT, RealValue REAL)",
    "CREATE INDEX GeometryProperties_TriangulationId ON GeometryProperties (TriangulationID)",
]


def _tridb_blob(vertices: np.ndarray, triangles: np.ndarray, guid: str) -> bytes:
    g = guid.encode("ascii")
    out = [struct.pack("<6i", -1, 327680, len(g), 0, 9, 0), g]
    v = np.asarray(vertices, "<f8")
    for sid, data in ((1, v[:, 0].tobytes()), (2, v[:, 1].tobytes()), (3, v[:, 2].tobytes()),
                      (4, np.asarray(triangles, "<i4").tobytes())):
        out += [struct.pack("<qq", len(data), sid), data]
    return b"".join(out)


def write_tridb(path: str | Path, meshes: list[tuple[str, np.ndarray, np.ndarray, dict]], code: str = "",
                colour: int = 6553600, author: str = "GeoMinePlan") -> Path:
    """Write triangulations to a new Micromine-style ``.tridb`` wireframe database.

    Same SQLite tables and geometry blob layout as Micromine's own ``.tridb`` files (and what :func:`read_tridb`
    reads). Each item is ``(name, vertices (n, 3), triangles (m, 3) 0-based, attributes {name: value})``;
    attributes are stored as text user attributes. An existing file is replaced.
    """
    import time
    import uuid

    path = Path(path)
    if path.exists():
        path.unlink()
    con = sqlite3.connect(str(path))
    try:
        for sql in _TRIDB_SCHEMA:
            con.execute(sql)
        now = int(time.time())
        attr_ids: dict[str, int] = {}
        for k, (name, verts, tris, attrs) in enumerate(meshes, start=1):
            verts = np.asarray(verts, float)
            tris = np.asarray(tris, np.int64)
            guid = str(uuid.uuid1())
            lo, hi = verts.min(axis=0), verts.max(axis=0)
            con.execute("INSERT INTO GeneralInformation VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (k, f"{code or name}|{k}", code or name, name, colour, now, author, "", now, author, "", "", 0,
                         float(lo[0]), float(hi[0]), float(lo[1]), float(hi[1]), float(lo[2]), float(hi[2]), 0, None,
                         None, 0, 0, "", "", 0))
            con.execute("INSERT INTO Geometry VALUES (?,?)", (k, _tridb_blob(verts, tris, guid)))
            con.executemany("INSERT INTO GeometryProperties VALUES (?,?,?,?,?)",
                            [(k, guid, "PointCount", None, float(len(verts))),
                             (k, guid, "TriangleCount", None, float(len(tris)))])
            for an, av in (attrs or {}).items():
                if an not in attr_ids:
                    attr_ids[an] = len(attr_ids) + 1
                    con.execute("INSERT INTO UserAttributeDefinition VALUES (?,?,?,?,?,?,?,?)",
                                (attr_ids[an], an, 0, 0, "", 0, 0.0, None))
                con.execute("INSERT INTO UserAttributeValue VALUES (?,?,?,?,?)", (k, attr_ids[an], str(av), None, None))
        con.commit()
    finally:
        con.close()
    return path
