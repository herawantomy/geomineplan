"""GeoMinePlan app in the browser: the package's own API routing (``geomineplan.app.server.handle_api``) behind the
page's ``fetch('/api/...')`` calls, run by Pyodide in a Web Worker.

Projects live in ``/gmp/Input`` (kept in the browser's IndexedDB), exports are written to ``/gmp/Output`` and handed
to the page as downloads.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import shutil
import time
import zipfile
from pathlib import Path

import numpy as np

import geomineplan.app.server as server
from geomineplan.app.server import AppState, handle_api
from geomineplan.newproject import write_demo_mine
from geomineplan.optimize import nested_pits
from geomineplan.project import json_safe, load_project

ROOT = Path("/gmp/Input")
OUT = Path("/gmp/Output")
STATE: AppState | None = None
OPT_CACHE = Path("/gmp/cache/demo_opt.npz")     # Demo Mine shells solved at build time (default settings)


def _norm(v):
    if isinstance(v, dict):
        return {str(k): _norm(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_norm(x) for x in v]
    if isinstance(v, bool) or v is None or isinstance(v, str):
        return v
    try:
        return float(f"{float(v):.9g}")
    except (TypeError, ValueError):
        return str(v)


def opt_key(blocks, topo, cfg, rfs, cell, slope, max_levels, max_iterations) -> str:
    """Fingerprint of one optimiser run's inputs (the same in the build and in the browser)."""
    num = blocks.select_dtypes("number")
    parts = {"n": len(blocks), "cols": list(map(str, blocks.columns)),
             "sum": [float(f"{v:.6g}") for v in num.sum().to_numpy(float)],
             "topo": [list(topo.z.shape), topo.cell, float(f"{np.nansum(topo.z):.6g}")],
             "cfg": _norm(dataclasses.asdict(cfg)), "rfs": _norm(list(rfs)), "cell": _norm(list(cell)),
             "slope": _norm(slope), "levels": _norm(max_levels), "it": _norm(max_iterations)}
    return hashlib.sha256(json.dumps(parts, sort_keys=True, default=str).encode()).hexdigest()


def _cached_nested_pits(blocks, topo, cfg, rfs, cell=(10.0, 10.0, 10.0), slope_deg=None, max_levels=8, *a, **kw):
    """The package's nested_pits; shells already solved for exactly these inputs at build time are reused."""
    if OPT_CACHE.is_file() and "masks" not in kw:
        z = np.load(OPT_CACHE)
        if str(z["key"]) == opt_key(blocks, topo, cfg, rfs, cell, slope_deg, max_levels, kw.get("max_iterations")):
            n = int(z["size"])
            kw["masks"] = {float(r): np.unpackbits(z[f"m{k}"])[:n].astype(bool) for k, r in enumerate(z["rfs"])}
    return nested_pits(blocks, topo, cfg, rfs, cell, slope_deg, max_levels, *a, **kw)


server.nested_pits = _cached_nested_pits


def _rel(f: Path | None) -> str | None:
    if f is None:
        return None
    try:
        return str(Path(f).relative_to(ROOT)).replace("\\", "/")
    except ValueError:
        return None


def start(project: str | None = None, work: str | None = None) -> str:
    """Open the project the tab had open (or the Demo Mine) and restore the tab's working state."""
    global STATE
    ROOT.mkdir(parents=True, exist_ok=True)
    OUT.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    f = ROOT / project if project else None
    if f is None or not f.is_file():
        f = write_demo_mine(ROOT / "demo_mine")
        work = None
    STATE = AppState(load_project(f), OUT, f, ROOT)
    if work:
        try:
            w = json.loads(work)
            STATE.work.update({k: v for k, v in w.items() if k in STATE.work})
        except (ValueError, TypeError):
            pass
    return json.dumps({"project": _rel(f), "name": STATE.project.name, "seconds": round(time.time() - t0, 1)})


def _collect() -> tuple[str, bytes] | None:
    """Everything the request wrote to the output folder: one file as is, several as one zip."""
    files = sorted(p for p in OUT.rglob("*") if p.is_file())
    if not files:
        return None
    if len(files) == 1:
        return files[0].name, files[0].read_bytes()
    import os

    stem = os.path.commonprefix([p.name for p in files]).rstrip("_. -") or "geomineplan_export"
    zpath = Path("/tmp") / f"{stem}.zip"
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
        for p in files:
            z.write(p, p.relative_to(OUT).as_posix())
    data = zpath.read_bytes()
    zpath.unlink()
    return zpath.name, data


def request(method: str, path: str, body=None):
    """One API call; returns (JSON text of {code, body, project, work}, download name or None, download bytes)."""
    shutil.rmtree(OUT, ignore_errors=True)
    OUT.mkdir(parents=True, exist_ok=True)
    raw = bytes(body.to_py()) if body is not None and hasattr(body, "to_py") else body
    if isinstance(raw, str):
        raw = raw.encode()
    t0 = time.time()
    res = handle_api(STATE, method, path, raw)
    code, obj = res if res is not None else (404, {"error": "unknown endpoint"})
    got = _collect()
    if got is not None and isinstance(obj, dict) and "saved" in obj:
        n = len(list(OUT.rglob("*.*")))
        obj = {**obj, "saved": [f"downloaded {got[0]}" + (f" ({n} files)" if n > 1 else "")]}
    shutil.rmtree(OUT, ignore_errors=True)
    out = {"code": code, "body": obj, "project": _rel(STATE.project_file), "work": json_safe(STATE.work),
           "ms": round((time.time() - t0) * 1000)}
    return json.dumps(out, allow_nan=False), (got[0] if got else None), (got[1] if got else None)
