"""Build the static GeoMinePlan atlas (``site/``) from real package runs on the synthetic Demo Mine.

Every number on the site comes from this script: it opens the packaged Demo Mine, runs the pit optimiser, designs
pits from a shell, evaluates the drag design (walls, money) and the stopes below the pit for a set of cases, and
writes compact data (``site/data/atlas.json`` + ``site/data/grids.bin``) next to the page. The phone page only
switches between these precomputed cases.

Usage (from the repository root)::

    python tools/build_site.py            # writes site/
    python tools/build_site.py --app-only # refreshes site/app/ only
    python -m http.server 8782 --directory site --bind 127.0.0.1

The full app also goes on the site (``site/app/``): the package's own pages, with its ``/api/...`` calls answered
by the package's Python running in the browser (Pyodide in a Web Worker, self-hosted from ``site/app/pyodide/``;
the runtime is fetched once into ``tools/_pyodide_cache/`` by ``tools/fetch_pyodide.py``).

No private data is read: only ``src/geomineplan/demo_mine`` (synthetic).
"""

from __future__ import annotations

import dataclasses
import json
import math
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import date
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))  # build from the clone, no install needed

import geomineplan  # noqa: E402
from geomineplan.development import evaluate_development, seed_development  # noqa: E402
from geomineplan.evaluate import evaluate, evaluate_surface, revenue_per_tonne  # noqa: E402
from geomineplan.newproject import write_demo_mine  # noqa: E402
from geomineplan.optimize import nested_pits, revenue_factors, settings_from_dict  # noqa: E402
from geomineplan.project import load_project  # noqa: E402
from geomineplan.shelldesign import ShellDesignParams, design_from_shell  # noqa: E402
from geomineplan.stope import evaluate_stopes, seed_stopes, surface_above  # noqa: E402

SITE = ROOT / "site"
STATIC = ROOT / "src" / "geomineplan" / "app" / "static"
SRC_WEB = Path(__file__).resolve().parent / "site_src"   # index.html, atlas.js, atlas.css, app/ (browser glue)
BRIDGE_TAG = '<script src="./gmp-bridge.js"></script>'


def demo_opt_cache(path: Path) -> float:
    """Solve the Demo Mine shells once with the app's default optimiser settings and store the masks, so the
    browser (no numba, slower phones) shows them at once; any other settings or costs are solved in the browser."""
    import importlib.util

    from geomineplan.app.server import EDITABLE, AppState
    from geomineplan.optimize import ground_topography

    spec = importlib.util.spec_from_file_location("gmp_web_build", SRC_WEB / "app" / "gmp_web.py")
    gw = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gw)
    tmp = Path(tempfile.mkdtemp(prefix="gmp_opt_"))
    f = write_demo_mine(tmp / "demo_mine")
    state = AppState(load_project(f), tmp / "out", f, tmp)
    p = state.project
    st = settings_from_dict(state.opt_settings_payload()["settings"], p.config, float(p.design.bench_height))
    cfg = state.config_with(state.plan_now(EDITABLE))           # what the page sends with "Run"
    topo, _ = ground_topography(p, st["ground"])
    rfs = revenue_factors(st["rf"])
    it = st["max_iterations"] if st["cap_iterations"] else None
    key = gw.opt_key(p.blocks, topo, cfg, rfs, tuple(st["cell"]), st["slope"], st["max_levels"], it)
    t0 = time.time()
    _, _, m = nested_pits(p.blocks, topo, cfg, rfs, tuple(st["cell"]), st["slope"], st["max_levels"],
                          max_iterations=it, surface_topo=p.topo)
    np.savez_compressed(path, key=np.array(key), size=np.array(m.size), rfs=np.array(rfs, float),
                        **{f"m{k}": np.packbits(m.masks[rf]) for k, rf in enumerate(rfs)})
    shutil.rmtree(tmp, ignore_errors=True)
    return time.time() - t0


def build_app() -> dict:
    """``site/app/``: the app's static pages + the browser glue + Pyodide + the geomineplan wheel built from src."""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import fetch_pyodide as fp

    cache = fp.CACHE
    if not (cache / "manifest.json").is_file():
        fp.main()
    man = json.loads((cache / "manifest.json").read_text(encoding="utf-8"))
    app = SITE / "app"
    shutil.rmtree(app, ignore_errors=True)
    shutil.copytree(STATIC, app, ignore=shutil.ignore_patterns("__pycache__"))
    for f in ("index.html", "stope.html"):          # the bridge runs before the app's own modules
        html = (app / f).read_text(encoding="utf-8")
        assert BRIDGE_TAG not in html
        html = html.replace('<meta name="viewport" content="width=device-width, initial-scale=1">',
                            '<meta name="viewport" content="width=device-width, initial-scale=1">\n' + BRIDGE_TAG, 1)
        assert BRIDGE_TAG in html, f"no viewport tag in {f}"
        (app / f).write_text(html, encoding="utf-8")
    for f in ("gmp-bridge.js", "gmp-worker.js", "gmp_web.py"):
        shutil.copyfile(SRC_WEB / "app" / f, app / f)
    secs = demo_opt_cache(app / "demo_opt.npz")
    print(f"app: Demo Mine shells pre-solved in {secs:.0f} s ({(app / 'demo_opt.npz').stat().st_size / 1e3:.0f} kB)")
    pyo = app / "pyodide"
    pyo.mkdir()
    for f in man["core"] + man["packages"] + man["pypi"]:
        shutil.copyfile(cache / f, pyo / f)
    whl_dir = Path(tempfile.mkdtemp(prefix="gmp_whl_"))
    subprocess.run([sys.executable, "-m", "pip", "wheel", "--no-deps", "--no-build-isolation", "-q", "-w",
                    str(whl_dir), str(ROOT)], check=True)
    whl = next(whl_dir.glob("geomineplan-*.whl"))
    shutil.copyfile(whl, pyo / whl.name)
    shutil.rmtree(whl_dir, ignore_errors=True)
    shutil.rmtree(ROOT / "build", ignore_errors=True)
    lock = json.loads((cache / "pyodide-lock.json").read_text(encoding="utf-8"))["packages"]
    by_file = {v["file_name"]: k for k, v in lock.items()}
    mb = lambda f: round((pyo / f).stat().st_size / 1e6, 2)  # noqa: E731
    sizes = {by_file[f]: mb(f) for f in man["packages"]}
    load = [by_file[f] for f in man["packages"]]
    for f in [*man["pypi"], whl.name]:
        sizes[f.split("-")[0]] = mb(f)
        load.append(f)
    core = round(sum(mb(f) for f in man["core"]), 2)
    site_man = {"pyodide": man["version"], "core_mb": core, "total_mb": round(core + sum(sizes.values()), 1),
                "load": load, "sizes": sizes, "wheel": whl.name}
    (pyo / "site-manifest.json").write_text(json.dumps(site_man, indent=1), encoding="utf-8")
    (pyo / "NOTICE.txt").write_text(
        f"Pyodide {man['version']} (https://pyodide.org, Mozilla Public License 2.0) and the wheels of numpy, pandas,"
        " scipy, shapely, pyyaml, python-dateutil, pytz, six, openpyxl and et-xmlfile, each under its own licence"
        " (see the wheel's metadata). Unchanged copies, served from this folder so the app needs no CDN.\n",
        encoding="utf-8")
    return site_man


def rnd(v, nd=3):
    """JSON-friendly rounding (NaN / inf -> None)."""
    if isinstance(v, dict):
        return {k: rnd(x, nd) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [rnd(x, nd) for x in v]
    if isinstance(v, (np.integer,)):
        return int(v)
    if isinstance(v, (bool, np.bool_)):
        return bool(v)
    if isinstance(v, (float, np.floating)):
        f = float(v)
        if not math.isfinite(f):
            return None
        if abs(f) >= 1000:
            return round(f)
        return round(f, nd)
    return v


class Bin:
    """Concatenated little-endian typed arrays; returns [offset, length, dtype] references."""

    def __init__(self):
        self.parts: list[bytes] = []
        self.size = 0

    def add(self, a: np.ndarray, dtype: str) -> list:
        a = np.ascontiguousarray(a.astype(dtype).ravel())
        pad = (-self.size) % 4
        if pad:
            self.parts.append(b"\0" * pad)
            self.size += pad
        off = self.size
        b = a.tobytes()
        self.parts.append(b)
        self.size += len(b)
        return [off, int(a.size), dtype]

    def write(self, path: Path) -> None:
        path.write_bytes(b"".join(self.parts))


def pit_patch(binf: Bin, z: np.ndarray, tz: np.ndarray, extra: np.ndarray | None = None) -> dict:
    """Pit surface as a patch over the topography: the cells below the ground (+1 cell), RL in decimetres."""
    inpit = np.isfinite(z) & (z < tz - 0.05)
    if not inpit.any():
        return {"i0": 0, "j0": 0, "nx": 0, "ny": 0, "z": None}
    jj, ii = np.nonzero(inpit)
    j0, j1 = max(int(jj.min()) - 1, 0), min(int(jj.max()) + 2, z.shape[0])
    i0, i1 = max(int(ii.min()) - 1, 0), min(int(ii.max()) + 2, z.shape[1])
    win = np.where(np.isfinite(z[j0:j1, i0:i1]), z[j0:j1, i0:i1], tz[j0:j1, i0:i1])
    out = {"i0": i0, "j0": j0, "nx": i1 - i0, "ny": j1 - j0, "z": binf.add(np.round(win * 10), "<i2")}
    if extra is not None:
        out["edge"] = binf.add(extra[j0:j1, i0:i1], "<i1")
    return out


def maintainer() -> str:
    """Maintainer shown on the page: first and last name from pyproject.toml ``maintainers``."""
    import tomllib

    with open(ROOT / "pyproject.toml", "rb") as fh:
        name = tomllib.load(fh)["project"]["maintainers"][0]["name"].split()
    return " ".join([name[0], name[-1]]) if len(name) > 1 else name[0]


def with_price(cfg, price: float):
    c = dataclasses.replace(cfg)
    c.commodities = [dataclasses.replace(cfg.commodities[0], price=float(price)), *cfg.commodities[1:]]
    return c


def summary_keys(s: dict) -> dict:
    keep = ("ore_t", "grade", "metal", "recovered_metal", "waste_t", "strip_ratio", "revenue", "processing_cost",
            "ga_cost", "mining_cost", "total_cost", "margin", "ebitda", "ebitda_margin_pct", "pit_depth_m",
            "cost_per_t_ore", "walls_red", "walls_yellow", "walls_green", "overall_status")
    return {k: s[k] for k in keep if k in s}


def main() -> None:
    t_start = time.time()
    tmp = Path(tempfile.mkdtemp(prefix="gmp_site_"))
    pfile = write_demo_mine(tmp / "demo_mine")
    p = load_project(pfile)
    cfg, topo, blocks = p.config, p.topo, p.blocks
    tz = topo.z
    ny, nx = tz.shape
    binf = Bin()
    data: dict = {
        "version": geomineplan.__version__, "built": date.today().isoformat(), "project": p.name,
        "currency": cfg.currency, "grade_unit": cfg.commodities[0].unit, "price": cfg.commodities[0].price,
        "grid": {"x0": topo.x0, "y0": topo.y0, "cell": topo.cell, "nx": nx, "ny": ny},
        "topo": binf.add(np.round(tz * 10), "<i2"),
        "plan": rnd({k: getattr(cfg, k) for k in ("mining_cost_ore", "mining_cost_waste", "mining_cost_per_bench",
                                                  "processing_cost", "ga_cost", "dilution", "mining_recovery",
                                                  "min_mining_width")}),
        "commodity": rnd(dataclasses.asdict(cfg.commodities[0])),
        "geotech": {k: rnd(dataclasses.asdict(v)) for k, v in cfg.geotech.items()},
    }
    print(f"Demo Mine: {len(blocks):,} blocks, topography {nx} x {ny} at {topo.cell:g} m")

    # ---------------------------------------------------------------- 1 block model
    bx, by, bz = (blocks[c].to_numpy(float) for c in ("x", "y", "z"))
    ground = topo.sample(bx, by)
    below = np.isfinite(ground) & (bz < ground)
    au = blocks["au"].to_numpy(float)
    t_blk = (blocks.dx * blocks.dy * blocks.dz * blocks[cfg.density_column]).to_numpy(float)
    one = blocks.iloc[:1].copy()
    one["au"] = 1.0
    if "ag" in one:
        one["ag"] = 0.0
    rev_per_gram = float(revenue_per_tonne(one, cfg)[0])     # net revenue of 1 t at 1 g/t (package function)
    breakeven = cfg.ore_cost() / rev_per_gram
    show_min = 0.2
    sel = below & (au >= show_min)
    bxs, bys, bzs = bx[sel], by[sel], bz[sel]
    ox, oy, oz = float(bxs.min()), float(bys.min()), float(bzs.min())
    size = float(np.median(blocks.dx))
    flags = (blocks["domain"].astype(str).to_numpy()[sel] == "east").astype(int) \
        + 2 * (blocks["geology"].astype(str).to_numpy()[sel] == "LENS").astype(int)
    data["blocks"] = {
        "count": int(sel.sum()), "origin": [ox, oy, oz], "size": size, "min_grade": show_min,
        "i": binf.add(np.round((bxs - ox) / size), "<u1"), "j": binf.add(np.round((bys - oy) / size), "<u1"),
        "k": binf.add(np.round((bzs - oz) / float(np.median(blocks.dz))), "<u1"),
        "dz": float(np.median(blocks.dz)),
        "au": binf.add(np.round(au[sel] * 1000), "<u2"), "flags": binf.add(flags, "<u1"),
        "total_blocks": len(blocks), "blocks_below_ground": int(below.sum()),
    }
    cuts = [round(c, 2) for c in np.arange(0.2, 3.01, 0.1)]
    gt = []
    for c in cuts:
        m = below & (au >= c)
        t = float(t_blk[m].sum())
        g = float((t_blk[m] * au[m]).sum() / t) if t > 0 else 0.0
        gt.append({"cutoff": c, "tonnes": t, "grade": g, "oz": t * g / 31.1035, "blocks": int(m.sum())})
    data["grade_tonnage"] = rnd(gt)
    data["breakeven_cutoff"] = round(breakeven, 3)
    data["revenue_per_gram"] = round(rev_per_gram, 3)
    print(f"blocks shown: {sel.sum():,}; break-even cut-off {breakeven:.3f} g/t")

    # ---------------------------------------------------------------- 2 pit optimiser
    st = settings_from_dict(None, cfg, float(p.design.bench_height))
    rfs = revenue_factors(st["rf"])
    t0 = time.time()
    table, shells, model = nested_pits(blocks, topo, cfg, rfs, tuple(st["cell"]), st["slope"], st["max_levels"],
                                       surface_topo=topo)
    print(f"optimiser: {len(rfs)} shells in {time.time() - t0:.0f} s")
    best = int(table.value_base_price.idxmax())
    rows = []
    for k, rf in enumerate(rfs):
        r = table.iloc[k]
        rows.append(rnd({"rf": rf, "price": r.price, "ore_t": r.ore_t, "waste_t": r.waste_t,
                         "strip_ratio": r.strip_ratio, "grade": r.grade_au, "metal_oz": r.metal_au,
                         "value": r.value_base_price, "value_at_rf": r.value_at_rf,
                         "finished": bool(r.finished), "patch": pit_patch(binf, shells[rf].z, tz)}))
    data["optimiser"] = {"settings": rnd(st), "best": best, "shells": rows,
                         "grid": f"{model.shape[2]} x {model.shape[1]} x {model.shape[0]} cells of "
                                 f"{model.cell[0]:g} x {model.cell[1]:g} x {model.cell[2]:g} m"}

    # ---------------------------------------------------------------- 3 design from shell
    rf_design = 1.0
    shell = shells[rf_design]
    sh_tot = evaluate_surface(shell, topo, blocks, cfg, float(p.design.bench_height))
    cases = []
    for batter in (55, 65, 75):
        for berm in (4, 6, 8):
            for ramp in (0, 20):
                prm = ShellDesignParams(bench_height=float(p.design.bench_height), batter=float(batter),
                                        berm=float(berm), ramp_width=float(ramp),
                                        ramp_grade=float(p.design.ramp_grade), min_width=float(cfg.min_mining_width))
                surf, info = design_from_shell(shell, topo, prm)
                tot = evaluate_surface(surf, topo, blocks, cfg, prm.bench_height)
                cases.append({"batter": batter, "berm": berm, "ramp": ramp, "info": rnd(info),
                              "totals": rnd(summary_keys(tot)), "patch": pit_patch(binf, surf.z, tz)})
    data["shell_design"] = {"rf": rf_design, "shell_index": rfs.index(rf_design), "shell_totals": rnd(summary_keys(sh_tot)),
                            "bench_height": float(p.design.bench_height), "ramp_grade": float(p.design.ramp_grade),
                            "min_width": float(cfg.min_mining_width), "cases": cases}
    print(f"shell designs: {len(cases)}")

    # ---------------------------------------------------------------- 4 wall flags (drag design)
    base = p.design
    wall_cases = []
    for batter in (55, 60, 65, 70, 75, 80):
        for berm in (4, 5, 6, 8):
            d = dataclasses.replace(base, batter=float(batter), berm=float(berm))
            ev = evaluate(d, topo, blocks, cfg)
            w = ev.walls
            walls = [rnd({k: r[k] for k in ("wall", "x0", "y0", "x1", "y1", "azimuth", "domain", "batter", "berm",
                                             "ira", "overall", "batter_max", "ira_max", "overall_max", "berm_min",
                                             "ore_t", "waste_t", "margin", "safety", "productivity", "status",
                                             "safety_reason")}) for r in w.to_dict("records")]
            edge = np.where(ev.fields["in_pit"], ev.fields["edge"], -1)
            wall_cases.append({"batter": batter, "berm": berm, "ira": round(d.inter_ramp_angle(batter, berm), 2),
                               "summary": rnd(summary_keys(ev.summary)), "walls": walls,
                               "floor_checks": ev.floor_checks.to_dict("records"),
                               "patch": pit_patch(binf, ev.pit.z, tz, edge)})
    data["walls"] = {"floor": [list(map(float, xy)) for xy in base.floor], "floor_rl": base.floor_rl,
                     "bench_height": base.bench_height, "ramp_width": base.ramp_width,
                     "tolerance_deg": cfg.tolerance_deg, "tolerance_berm": cfg.tolerance_berm,
                     "margin_yellow": cfg.margin_yellow, "cases": wall_cases}
    print(f"wall cases: {len(wall_cases)}")

    # ---------------------------------------------------------------- 6 money (floor RL x price)
    floors = list(range(220, 381, 20))
    prices = [1700, 2000, 2300, 2600, 2900]
    money = {"floors": floors, "prices": prices, "geometry": [], "cases": []}
    for f in floors:
        d = dataclasses.replace(base, floor_rl=float(f))
        ev0 = evaluate(d, topo, blocks, cfg)
        money["geometry"].append(pit_patch(binf, ev0.pit.z, tz))
        row = []
        for pr in prices:
            c = with_price(cfg, pr)
            ev = evaluate(d, topo, blocks, c)
            b = ev.benches
            row.append({"summary": rnd(summary_keys(ev.summary)),
                        # per bench in kt and M (short numbers; full tonnes in long lists look like coordinates)
                        "benches": {"from_rl": rnd(b.from_rl.tolist()),
                                    "ore_kt": [round(v / 1e3, 1) for v in b.ore_t], "waste_kt": [round(v / 1e3, 1) for v in b.waste_t],
                                    "margin_m": [round(v / 1e6, 3) for v in b.margin]}})
        money["cases"].append(row)
    data["money"] = money
    print(f"money cases: {len(floors) * len(prices)}")

    # ---------------------------------------------------------------- 5 underground
    ev_pit = evaluate(base, topo, blocks, cfg)
    pit = ev_pit.pit
    focus = tuple(np.mean(base.floor, axis=0))
    stopes0 = seed_stopes(blocks, cfg, p.underground, topo, pit, focus_xy=focus)
    items = seed_development(stopes0, surface_above(topo, pit), p.dev_config, focus)
    ug0 = dataclasses.replace(p.underground, drives_per_stope=0.0, access_m_per_stope=0.0)  # drawn development
    lengths = [15, 20, 30, 40]
    qps = [1, 2, 5, 10, 20]
    ug_cases = []
    for L in lengths:
        stopes = [dataclasses.replace(s, length=float(L)) for s in stopes0]
        dv = evaluate_development(items, cfg, p.dev_config, blocks, stopes)
        row = []
        for q in qps:
            ug = dataclasses.replace(ug0, q_prime=float(q))
            se = evaluate_stopes(stopes, blocks, cfg, ug, topo, pit)
            srf = {}
            for r in se.surfaces.to_dict("records"):
                srf.setdefault(r["stope"], {})[r["surface"]] = rnd(
                    {k: r[k] for k in ("hr", "n_prime", "hr_stable", "hr_cave", "status")})
            chk = {}
            for r in se.checks.to_dict("records"):
                chk.setdefault(r["stope"], []).append({k: r[k] for k in ("check", "value", "status", "note")})
            srows = [rnd({k: r[k] for k in ("stope", "mined_t", "grade", "dilution_pct", "margin", "crown_m",
                                             "pillar_m", "safety", "economics", "status")}) for r in se.stopes.to_dict("records")]
            row.append({"summary": rnd({k: se.summary[k] for k in ("stopes", "mined_t", "grade", "metal", "revenue",
                                                                   "cost", "margin", "ebitda", "red", "yellow",
                                                                   "green", "overall_status")}),
                        "stopes": srows, "surfaces": srf, "checks": chk})
        ug_cases.append({"length": L, "corners": [rnd(s.corners().tolist(), 2) for s in stopes],
                         "dev_summary": rnd({k: dv.summary[k] for k in ("total_m", "ramp_m", "drive_m", "shaft_m",
                                                                        "cost", "net_cost", "overall_status")}),
                         "dev_status": dv.items.status.tolist(), "by_q": row})
    nn = np.logspace(-1, 3, 41)
    data["underground"] = {
        "lengths": lengths, "q_primes": qps, "default_length": 20, "default_q": float(p.underground.q_prime),
        "stopes": [rnd(dataclasses.asdict(s), 2) for s in stopes0],
        "pit_patch": pit_patch(binf, pit.z, tz),
        "dev": [{"name": it.name, "kind": it.kind, "profile": it.profile, "path": rnd(it.path(10.0).tolist(), 1)}
                for it in items],
        "params": rnd({k: getattr(ug0, k) for k in ("stoping_cost", "elos_hw", "elos_fw", "factor_a", "stable_k",
                                                    "stable_exp", "cave_k", "cave_exp", "crown_pillar_min",
                                                    "pillar_min", "min_width", "min_dip")}),
        "factor_b": ug0.factor_b,
        "mathews_lines": {"n": rnd(nn.tolist(), 4),
                          "stable": rnd((ug0.stable_k * nn ** ug0.stable_exp).tolist(), 3),
                          "cave": rnd((ug0.cave_k * nn ** ug0.cave_exp).tolist(), 3)},
        "cases": ug_cases,
    }
    print(f"underground cases: {len(lengths) * len(qps)}")

    # ---------------------------------------------------------------- write
    if SITE.exists():
        for f in ("index.html", "atlas.js", "atlas.css", ".nojekyll"):
            (SITE / f).unlink(missing_ok=True)
        shutil.rmtree(SITE / "data", ignore_errors=True)
        shutil.rmtree(SITE / "vendor", ignore_errors=True)
        shutil.rmtree(SITE / "app", ignore_errors=True)
    (SITE / "data").mkdir(parents=True, exist_ok=True)
    (SITE / "vendor").mkdir(exist_ok=True)
    binf.write(SITE / "data" / "grids.bin")
    data["bin_bytes"] = binf.size
    (SITE / "data" / "atlas.json").write_text(json.dumps(data, separators=(",", ":"), allow_nan=False), encoding="utf-8")
    for f in ("three.module.min.js", "OrbitControls.js", "LICENSE"):
        shutil.copyfile(STATIC / "vendor" / f, SITE / "vendor" / f)
    for f in ("index.html", "atlas.js", "atlas.css"):
        text = (SRC_WEB / f).read_text(encoding="utf-8").replace("{{VERSION}}", geomineplan.__version__)
        text = text.replace("{{MAINTAINER}}", maintainer())
        (SITE / f).write_text(text, encoding="utf-8")
    (SITE / ".nojekyll").write_text("", encoding="utf-8")
    shutil.rmtree(tmp, ignore_errors=True)
    am = build_app()
    print(f"app: Pyodide {am['pyodide']}, {am['total_mb']} MB to load ({am['wheel']})")
    total = sum(f.stat().st_size for f in SITE.rglob("*") if f.is_file())
    print(f"wrote {SITE} ({total / 1e6:.2f} MB) in {time.time() - t_start:.0f} s")


if __name__ == "__main__":
    if "--app-only" in sys.argv:   # refresh site/app/ only (the atlas data stays)
        print(build_app())
    else:
        main()
