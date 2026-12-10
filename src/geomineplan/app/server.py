"""Local web app: drag the pit floor in 3D and see walls, tonnes, money and red / yellow / green walls update.

Standard-library HTTP server; the page uses the bundled three.js (no internet needed). Listens on 127.0.0.1.
"""

from __future__ import annotations

import copy
import json
import threading
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from ..development import (
    _BlockLookup,
    evaluate_development,
    export_development,
    item_from_dict,
    item_to_dict,
    seed_development,
)
from ..evaluate import evaluate, revenue_per_tonne
from ..export import export_all, export_stopes
from ..optimize import (
    BYTES_PER_CELL,
    MAX_CELLS,
    SECONDS_PER_CELL,
    classify_blocks,
    export_shell,
    floor_from_shell,
    grid_extent,
    ground_options,
    ground_topography,
    nested_pits,
    read_settings,
    revenue_factors,
    settings_from_dict,
    shell_attributes,
    write_results,
    write_settings,
)
from ..project import Project, design_from_dict, design_to_dict, json_safe, list_saves, read_saved, save_state
from ..stope import evaluate_stopes, seed_stopes, stope_from_dict, stope_to_dict, surface_above
from .projects import ProjectsMixin

STATIC = Path(__file__).parent / "static"
STATUS_CODE = {"green": 2, "yellow": 3, "red": 4}
EDITABLE = ("mining_cost_ore", "mining_cost_waste", "processing_cost", "ga_cost", "royalty", "other_cost_ore",
            "fixed_cost", "dilution", "mining_recovery",
            "min_mining_width", "truck_width", "ramp_grade_max")
MAX_DISPLAY = 260          # display grid cells per side
MAX_DETAIL = 300_000       # cells in the fine pit window sent with every evaluation (full model resolution if it fits)
DETAIL_PAD = 15.0          # m of ground shown around the pit in the fine window
MAX_ORE_POINTS = 25000
UG_EDITABLE = ("stoping_cost", "dev_cost_per_m", "backfill_cost_m3", "elos_hw", "elos_fw", "q_prime",
               "crown_pillar_min", "pillar_min", "min_width", "level_interval")
UG_PLAN = ("processing_cost", "ga_cost", "royalty", "other_cost_ore", "fixed_cost", "mining_recovery")
DEV_EDITABLE = ("max_ramp_grade", "max_drive_grade", "min_turn_radius", "truck_width", "truck_height",
                "ramp_standoff", "shaft_standoff", "shaft_cost_per_m")


class OptimiseMixin:
    """Pit optimiser endpoints: settings (stored in the project YAML), nested shells, shell -> starting pit."""

    def opt_settings_payload(self) -> dict[str, Any]:
        p = self.project
        bench = float(p.design.bench_height)
        if self.project_file is not None:
            st = read_settings(self.project_file, p.config, bench)
        else:
            st = settings_from_dict(None, p.config, bench)
        ext = grid_extent(p.blocks, ground_topography(p, st["ground"])[0], p.config, st["slope"])
        return {"settings": st, "file": self.project_file.name if self.project_file else None,
                "extent": ext, "bench": bench, "grounds": ground_options(p), "block": float(np.median(p.blocks.dx)) if "dx" in p.blocks else None,
                "limits": {"max_cells": MAX_CELLS, "bytes_per_cell": BYTES_PER_CELL, "seconds_per_cell": SECONDS_PER_CELL}}

    def opt_run_payload(self, body: dict[str, Any]) -> dict[str, Any]:
        p = self.project
        st = settings_from_dict(body.get("settings"), p.config, float(p.design.bench_height))
        cfg = self.config_with(body.get("plan"))
        if not self.opt_lock.acquire(blocking=False):
            return {"error": "the optimiser is already running"}
        try:
            t0 = datetime.now()
            topo, used = ground_topography(p, st["ground"])
            table, shells, m = nested_pits(p.blocks, topo, cfg, revenue_factors(st["rf"]), tuple(st["cell"]),
                                           st["slope"], st["max_levels"],
                                           max_iterations=st["max_iterations"] if st["cap_iterations"] else None,
                                           surface_topo=p.topo)  # shells on the display grid
        finally:
            self.opt_lock.release()
        table.insert(0, "shell", range(1, len(table) + 1))
        self._opt = {"table": table, "shells": list(shells.values()), "rfs": list(shells), "settings": st,
                     "model": m, "ground": topo, "cfg": cfg}
        tz = self._sub(p.topo.z)
        from ..evaluate import touches_edge

        out = []
        for g in shells.values():
            z = self._sub(g.z)
            idx = np.nonzero((z < tz - 0.5).ravel())[0]
            out.append({"idx": idx.tolist(), "z": self._round(z.ravel()[idx]),
                        "cut": touches_edge(g.z < p.topo.z - 0.5, p.topo.z)})
        best = int(table.value_base_price.idxmax())
        return json_safe({"table": table.to_dict("records"), "shells": out, "best": best,
                          "ground": {"key": used, "cell": topo.cell},
                          "grid": f"{m.shape[2]} x {m.shape[1]} x {m.shape[0]} cells of "
                                  f"{m.cell[0]:g} x {m.cell[1]:g} x {m.cell[2]:g} m",
                          "seconds": round((datetime.now() - t0).total_seconds(), 1), "settings": st})

    def opt_start_payload(self, body: dict[str, Any]) -> dict[str, Any]:
        if not self._opt:
            return {"error": "run the optimiser first"}
        n = int(body["shell"])
        near = body.get("near")
        floor, rl = floor_from_shell(self._opt["shells"][n], self.project.topo, tuple(near) if near else None)
        return {"floor": floor, "floor_rl": rl, "shell": n + 1, "rf": self._opt["rfs"][n]}

    def opt_classify_payload(self, body: dict[str, Any]) -> dict[str, Any]:
        """ORE / WASTE blocks inside one shell, for colouring in 3D."""
        if not self._opt:
            return {"error": "run the optimiser first"}
        n = int(body["shell"])
        o, p = self._opt, self.project
        rf = o["rfs"][n]
        cls = classify_blocks(p.blocks, o["model"], o["model"].masks[rf], o["cfg"], rf)
        b = p.blocks
        t = (b["dx"] * b["dy"] * b["dz"] * b[o["cfg"].density_column]).to_numpy(float)
        tonnes = {k: float(v) for k, v in pd.Series(t, index=b.index).groupby(cls).sum().items()}
        inside = b[cls.isin(["ORE", "WASTE"])]
        if len(inside) > 2 * MAX_ORE_POINTS:
            inside = inside.sample(2 * MAX_ORE_POINTS, random_state=1)
        ox, oy = self.origin
        code = (cls.loc[inside.index] == "ORE").map({True: 1, False: 2}).to_numpy()
        return json_safe({"shell": n + 1, "rf": rf, "counts": cls.value_counts().to_dict(), "tonnes": tonnes,
                          "x": self._round((inside.x - ox).to_numpy(), 1), "y": self._round((inside.y - oy).to_numpy(), 1),
                          "z": self._round(inside.z.to_numpy(), 1), "c": code.tolist(),
                          "size": float(np.median(b.dx)) if "dx" in b else 5.0})

    def opt_export_shell_payload(self, body: dict[str, Any]) -> dict[str, Any]:
        """Block model with pit class + shell as grid, DXF and OBJ for one shell."""
        if not self._opt:
            return {"error": "run the optimiser first"}
        n = int(body["shell"])
        o = self._opt
        stem = f"{datetime.now():%Y%m%d_%H%M%S}_{self.project.design.name}"
        r = export_shell(self.project.blocks, o["model"], o["rfs"][n], o["ground"], o["cfg"],
                         self.output / "optimize", stem, shell_attributes(o["table"].iloc[n], o["cfg"]))
        return json_safe({"saved": [str(x) for x in r["paths"]], "counts": r["counts"]})

    def opt_design_payload(self, body: dict[str, Any]) -> dict[str, Any]:
        """Pit design that follows one shell (benches, berms, roads, minimum width) on the display grid."""
        from ..evaluate import evaluate_surface
        from ..shelldesign import ShellDesignParams, design_from_shell

        if not self._opt:
            return {"error": "run the optimiser first"}
        n = int(body["shell"])
        o, p = self._opt, self.project
        d = body.get("design") or {}
        prm = ShellDesignParams(
            bench_height=float(d.get("bench_height", p.design.bench_height)), batter=float(d.get("batter", p.design.batter)),
            berm=float(d.get("berm", p.design.berm)), ramp_width=float(d.get("ramp_width", p.design.ramp_width)),
            ramp_grade=float(d.get("ramp_grade", p.design.ramp_grade)), min_width=float(o["cfg"].min_mining_width))
        t0 = datetime.now()
        surf, info = design_from_shell(o["shells"][n], p.topo, prm)
        mined = "mined" if "mined" in p.blocks.columns else None
        ev = evaluate_surface(surf, p.topo, p.blocks, o["cfg"], prm.bench_height, exclude_mined=mined)
        sh = evaluate_surface(o["shells"][n], p.topo, p.blocks, o["cfg"], prm.bench_height, exclude_mined=mined)
        self._design = {"surface": surf, "shell": n, "rf": o["rfs"][n], "params": vars(prm), "totals": ev, "info": info}
        tz = self._sub(p.topo.z)
        z = self._sub(surf.z)
        idx = np.nonzero((z < tz - 0.5).ravel())[0]
        return json_safe({"shell": n + 1, "rf": o["rfs"][n], "idx": idx.tolist(), "z": self._round(z.ravel()[idx]),
                          "design": ev, "shell_totals": sh, "info": info, "params": vars(prm),
                          "seconds": round((datetime.now() - t0).total_seconds(), 1)})

    def opt_export_design_payload(self) -> dict[str, Any]:
        from ..shelldesign import export_design

        if not getattr(self, "_design", None):
            return {"error": "design a pit from a shell first"}
        d = self._design
        stem = f"{datetime.now():%Y%m%d_%H%M%S}_{self.project.design.name}_rf{d['rf']:.2f}"
        ev = d["totals"]
        attrs = {"RevenueFactor": f"{d['rf']:g}", "OreTonnes": f"{ev['ore_t']:.0f}", "Grade": f"{ev['grade']:.3f}",
                 "WasteTonnes": f"{ev['waste_t']:.0f}", "Margin": f"{ev['margin']:.0f}",
                 **{k: f"{v:g}" for k, v in d["params"].items() if isinstance(v, (int, float)) and not isinstance(v, bool)}}
        paths = export_design(d["surface"], self.project.topo, self.output / "optimize", stem, attrs)
        return {"saved": [str(x) for x in paths]}

    def opt_save_settings_payload(self, body: dict[str, Any]) -> dict[str, Any]:
        p = self.project
        st = settings_from_dict(body.get("settings"), p.config, float(p.design.bench_height))
        if self.project_file is None:
            return {"error": "the demo has no project file - settings are kept for this session only"}
        write_settings(self.project_file, st)
        return {"saved": [str(self.project_file)], "settings": st}

    def opt_export_payload(self) -> dict[str, Any]:
        if not self._opt:
            return {"error": "run the optimiser first"}
        stem = f"{datetime.now():%Y%m%d_%H%M%S}_{self.project.design.name}"
        paths = write_results(self._opt["table"], dict(zip(self._opt["rfs"], self._opt["shells"], strict=True)),
                              self.project.topo, self.output / "optimize", stem)
        return {"saved": [str(paths[0]), f"+ {len(paths) - 1} shell files"]}


class AppState(OptimiseMixin, ProjectsMixin):
    """The loaded project plus the display grid and output folder."""

    def __init__(self, project: Project, output: Path, project_file: Path | None = None, root: Path | None = None):
        self.root = Path(root) if root is not None else Path("Input")
        self.project = project
        self.output = output
        self.project_file = project_file
        self.opt_lock = threading.Lock()
        self._opt: dict[str, Any] | None = None
        t = project.topo
        self.stride = max(1, int(np.ceil(max(t.shape) / MAX_DISPLAY)))
        self.origin = (float(np.round(t.x0 + t.cell * t.shape[1] / 2, -1)), float(np.round(t.y0 + t.cell * t.shape[0] / 2, -1)))
        self.lock = threading.Lock()
        self._seed: tuple | None = None
        self._pit: tuple[str, Any] | None = None
        # one working state shared by the pit and underground pages; "Save" writes it into the project file
        self.work: dict[str, Any] = {"design": None, "pits": None, "sel": 0, "plan": {}, "stopes": None,
                                     "development": None, "ug": {}, "dev_settings": None, "lands": None}
        self._ev_cache: dict = {}

    def switch(self, project: Project, project_file: Path | None) -> None:
        """Replace the open project (from the Open dialog); everything not saved is dropped."""
        if self.opt_lock.locked():
            raise ValueError("the optimiser is still running - wait for it to finish")
        for k in ("_lookup", "_last_stamp"):
            self.__dict__.pop(k, None)
        self.__init__(project, self.output, project_file, self.root)

    # -- helpers -----------------------------------------------------------------------------------
    def _sub(self, a: np.ndarray) -> np.ndarray:
        return a[:: self.stride, :: self.stride]

    def _round(self, a: np.ndarray, nd: int = 1) -> list:
        a = np.round(a.astype(float), nd)
        return [None if not np.isfinite(v) else float(v) for v in a.ravel()]

    def config_with(self, plan: dict[str, Any] | None):
        cfg = copy.deepcopy(self.project.config)
        plan = {**self.work["plan"], **(plan or {})}
        if not plan:
            return cfg
        for k in EDITABLE:
            if k in plan and plan[k] is not None:
                setattr(cfg, k, float(plan[k]))
        c0 = cfg.commodities[0]
        for k in ("price", "recovery"):
            if f"commodity_{k}" in plan and plan[f"commodity_{k}"] is not None:
                setattr(c0, k, float(plan[f"commodity_{k}"]))
        return cfg

    # -- API ---------------------------------------------------------------------------------------
    def init_payload(self) -> dict[str, Any]:
        p, t = self.project, self.project.topo
        sub = self._sub(t.z)
        ox, oy = self.origin
        b = p.blocks
        cfg = p.config
        main = cfg.commodities[0]
        if "mined" in b.columns:
            b = b[b["mined"] < 0.5]
        is_ore = revenue_per_tonne(b, cfg) > cfg.ore_cost()
        return json_safe({
            "name": p.name, "origin": [ox, oy],
            "grid": {"nx": sub.shape[1], "ny": sub.shape[0], "cell": t.cell * self.stride,
                     "x0": t.x0 - ox, "y0": t.y0 - oy},
            "topo": self._round(sub),
            "ore": self._block_layer(b, is_ore, main, MAX_ORE_POINTS),
            "design": design_to_dict(self.design_now()),
            "start_design": design_to_dict(p.design),
            **self.pits_payload(), "start_pits": [design_to_dict(d) for d in p.pits],
            "plan": self.plan_now(EDITABLE),
            "lands": self.lands_payload(), "land_defaults": self.land_defaults(),
            "geotech": {k: vars(v) for k, v in cfg.geotech.items()},
            "can_save": self.project_file is not None,
        })

    def _block_layer(self, b, is_ore, main, limit: int) -> dict[str, Any]:
        """Blocks for the 3D view: up to ``limit`` ore blocks and as many waste blocks (random samples when the
        model is larger), with an ore flag ``o`` and the model's code columns (domain, class...) for colouring."""
        ox, oy = self.origin
        mask = np.asarray(is_ore, bool)
        ore, waste = b[mask], b[~mask]
        if len(ore) > limit:
            ore = ore.sample(limit, random_state=1)
        if len(waste) > limit:
            waste = waste.sample(limit, random_state=1)
        both = pd.concat([ore, waste])
        cat = {}
        skip = {"x", "y", "z", "dx", "dy", "dz", "mined", main.column}
        for c in b.columns:
            if c in skip or len(cat) >= 6:
                continue
            col = both[c]
            if col.dtype.kind in "fc" and not np.allclose(col.dropna() % 1, 0):
                continue                                   # a real-valued column (grade, density): not a code
            labels = sorted(col.dropna().unique().tolist(), key=lambda v: (str(type(v)), v))
            if not 2 <= len(labels) <= 20:
                continue
            codes = col.map({v: i for i, v in enumerate(labels)}).fillna(len(labels)).astype(int)
            fmt = [str(int(v)) if isinstance(v, float) and v.is_integer() else str(v) for v in labels]
            cat[str(c)] = {"v": codes.tolist(), "labels": fmt + (["(none)"] if col.isna().any() else [])}
        return {"x": self._round((both.x - ox).to_numpy(), 1), "y": self._round((both.y - oy).to_numpy(), 1),
                "z": self._round(both.z.to_numpy(), 1), "g": self._round(both[main.column].to_numpy(), 2),
                "o": [1] * len(ore) + [0] * len(waste), "cat": cat,
                "size": float(np.median(ore.dx if len(ore) else both.dx)) if len(both) else 5.0,
                "unit": main.unit, "element": main.column, **self._block_sizes(both)}

    def _block_sizes(self, ore) -> dict[str, list]:
        """Block sizes for drawing blocks at their true size; left out when every block has the same size."""
        out = {}
        for c in ("dx", "dy", "dz"):
            v = ore[c].to_numpy(float) if c in ore.columns else np.zeros(0)
            if len(v) and np.ptp(v) > 1e-9:
                out[c] = self._round(v, 2)
            elif len(v):
                out[c + "_all"] = float(v[0])
        return out

    # -- shared working state -------------------------------------------------------------------------
    def design_now(self):
        """The selected pit (the one the page edits)."""
        ds = self.designs_now()
        return ds[min(self.work["sel"], len(ds) - 1)]

    def designs_now(self) -> list:
        """All pits of the working state (pit 1 first)."""
        w = self.work
        if w["pits"]:
            return [design_from_dict(d, f"pit {k + 1}") for k, d in enumerate(w["pits"])]
        ds = list(self.project.pits)
        if w["design"]:
            ds[0] = design_from_dict(w["design"], self.project.design.name)
        return ds

    def pits_payload(self) -> dict[str, Any]:
        return {"pits": [design_to_dict(d) for d in self.designs_now()], "sel": min(self.work["sel"], len(self.designs_now()) - 1)}

    def lands_now(self) -> list:
        """Waste dumps and stockpiles of the working state (the project's until a page sends its own)."""
        from ..landform import landform_from_dict

        w = self.work["lands"]
        if w is None:
            return list(self.project.landforms)
        return [landform_from_dict(d, f"{d.get('kind', 'dump')} {k + 1}") for k, d in enumerate(w)]

    def lands_payload(self) -> list:
        from ..landform import landform_to_dict

        return [landform_to_dict(x) for x in self.lands_now()]

    def land_defaults(self) -> dict[str, Any]:
        from ..landform import DEFAULTS

        cfg = self.project.config
        return {"dump": {**DEFAULTS["dump"], "density": cfg.waste_density},
                "stockpile": {**DEFAULTS["stockpile"], "density": cfg.ore_density}}

    def _land_builds(self, body: dict[str, Any]):
        """Build every landform on the ground with the pits cut out; returns (builts, evs, combined)."""
        from ..evaluate import evaluate_pits
        from ..landform import build

        p = self.project
        self._take(body)
        designs = self.designs_now()
        ev, evs = evaluate_pits(designs, p.topo, p.blocks, self.config_with(None), self.work["sel"], self._ev_cache)
        ground = p.topo.like(np.fmin(p.topo.z, ev.pit.z))
        return [build(lf, ground, p.topo) for lf in self.lands_now()], evs, ev, ground

    def lands_eval_payload(self, body: dict[str, Any]) -> dict[str, Any]:
        """Build the dumps and stockpiles: volumes, tonnes, haul from every pit, waste balance and the surfaces for
        the 3D view. ``body.fit = k`` first sets landform k's top RL so that the dumps hold all the pit waste."""
        from dataclasses import replace

        from ..landform import build, fit_top_rl, haul, landform_to_dict

        builts, evs, ev, ground = self._land_builds(body)
        msg = None
        fit = body.get("fit")
        if fit is not None and 0 <= int(fit) < len(builts):
            k = int(fit)
            lf = builts[k].landform
            if body.get("target_t"):
                target = float(body["target_t"])
            else:              # the waste the other dumps do not hold yet
                other = sum(b.info["capacity_t"] for j, b in enumerate(builts) if j != k and b.landform.kind == "dump")
                target = max(0.0, float(ev.summary.get("waste_t", 0)) - other)
            top, ok = fit_top_rl(lf, ground, target, self.project.topo)
            lands = self.lands_payload()
            lands[k]["top_rl"] = top
            self.work["lands"] = lands
            builts[k] = build(replace(lf, top_rl=top), ground, self.project.topo)
            msg = (f"{lf.name}: top RL {top:.1f} m holds {target / 1e6:.2f} Mt" if ok else
                   f"{lf.name} is full at top RL {top:.1f} m: it holds {builts[k].info['capacity_t'] / 1e6:.2f} Mt of "
                   f"{target / 1e6:.2f} Mt - make the footprint bigger or add a dump")
        t, st = self.project.topo, self.stride
        ny, nx = self._sub(t.z).shape
        gx, gy = t.mesh()
        centres = [(e, (float(gx[f].mean()), float(gy[f].mean()))) for e in evs
                   if (f := e.fields["in_pit"]).any()]
        items = []
        for b in builts:
            hz = b.z.shape
            J = np.arange(ny)
            I = np.arange(nx)  # noqa: E741
            r = np.rint((J * st - b.j0) / b.step).astype(int)
            c = np.rint((I * st - b.i0) / b.step).astype(int)
            jr, ic = (r >= 0) & (r < hz[0]), (c >= 0) & (c < hz[1])
            JJ, II = np.meshgrid(J[jr], I[ic], indexing="ij")
            zz = b.z[np.ix_(r[jr], c[ic])]
            gg = b.ground[np.ix_(r[jr], c[ic])]
            on = np.isfinite(zz) & (zz > gg + 0.05)
            hauls = []
            for e, xy in centres:
                hauls.append({"pit": e.design.name, **haul(xy, e.design.floor_rl, b, e.design.ramp_grade)})
            items.append({"info": b.info, "idx": (JJ[on] * nx + II[on]).tolist(), "z": self._round(zz[on]),
                          "haul": hauls})
        s = ev.summary
        dump_t = sum(b.info["capacity_t"] for b in builts if b.landform.kind == "dump")
        stock_t = sum(b.info["capacity_t"] for b in builts if b.landform.kind == "stockpile")
        return json_safe({"lands": [landform_to_dict(b.landform) for b in builts], "items": items, "msg": msg,
                          "balance": {"waste_t": s.get("waste_t", 0), "ore_t": s.get("ore_t", 0),
                                      "dump_t": dump_t, "stock_t": stock_t}})

    def lands_export_payload(self, body: dict[str, Any]) -> dict[str, Any]:
        from ..landform import export_landforms

        builts, _, _, ground = self._land_builds(body)
        if not builts:
            return {"error": "No dumps or stockpiles to export - draw one first."}
        paths = export_landforms(builts, ground, self.output, f"{datetime.now():%Y%m%d_%H%M%S}")
        return {"saved": [str(x) for x in paths]}

    def plan_now(self, keys) -> dict[str, Any]:
        cfg = self.config_with(None)
        main = cfg.commodities[0]
        return {**{k: getattr(cfg, k) for k in keys}, "commodity_price": main.price,
                "commodity_recovery": main.recovery, "currency": cfg.currency}

    def pit_now(self):
        """Pit surface of all the current pits together (cached until a design changes)."""
        from ..evaluate import evaluate_pits

        key = json.dumps([design_to_dict(d) for d in self.designs_now()], sort_keys=True)
        if self._pit is None or self._pit[0] != key:
            p = self.project
            try:
                pit = evaluate_pits(self.designs_now(), p.topo, p.blocks, self.config_with(None), 0, self._ev_cache)[0].pit
            except ValueError:
                pit = None
            self._pit = (key, pit)
        return self._pit[1]

    def stopes_now(self):
        w = self.work["stopes"]
        return [stope_from_dict(s) for s in w] if w is not None else self.seed()[0]

    def dev_now(self):
        w = self.work["development"]
        return [item_from_dict(x) for x in w] if w is not None else self.seed()[1]

    def underground_payload(self) -> dict[str, Any]:
        """Stopes (corners) and tunnels (triangle meshes) for drawing on the pit page."""
        from ..development import Profile, tube_mesh

        ox, oy = self.origin
        stopes = [{"name": s.name or f"S{k + 1}", "corners": np.round(s.corners() - [ox, oy, 0], 2).tolist()}
                  for k, s in enumerate(self.stopes_now())]
        dcfg = self.dev_config(None)
        tunnels = []
        for it in self.dev_now():
            path = it.path(10.0)
            prof = Profile(it.diameter, 0, 0, 0, "round") if it.kind == "shaft" else dcfg.profiles.get(it.profile, Profile())
            if it.kind == "shaft":
                path = path - np.array([0.0, it.diameter / 2, 0.0])
            V, T = tube_mesh(path, Profile(prof.width, prof.wall_height, prof.arch_rise, 0, prof.shape))
            tunnels.append({"name": it.name, "kind": it.kind, "v": np.round(V - [ox, oy, 0], 2).ravel().tolist(),
                            "t": T.ravel().tolist()})
        return {"stopes": stopes, "tunnels": tunnels}

    def state_save_payload(self, body: dict[str, Any]) -> dict[str, Any]:
        """Take the page's state into the working state and write it all into the project file."""
        self._take(body)
        if self.project_file is None:
            return {"error": "The demo has no project file to save into - open a project YAML to use Save."}
        w = self.work
        pits = [design_to_dict(d) for d in self.designs_now()]
        self._last_stamp = save_state(self.project_file,
                   design=pits[0], more_pits=pits[1:], landforms=self.lands_payload(),
                   stopes=[stope_to_dict(s) for s in self.stopes_now()],
                   development=[item_to_dict(i) for i in self.dev_now()],
                   plan={**{k: v for k, v in w["plan"].items() if k in EDITABLE},
                         **({"price": w["plan"]["commodity_price"]} if "commodity_price" in w["plan"] else {}),
                         **({"recovery": w["plan"]["commodity_recovery"]} if "commodity_recovery" in w["plan"] else {})},
                   underground={k: v for k, v in w["ug"].items() if k in UG_EDITABLE},
                   development_settings=w["dev_settings"])
        stamp = self._last_stamp
        return {"saved": [str(self.project_file)], "version": stamp.name if stamp else None}

    def saves_payload(self) -> dict[str, Any]:
        if self.project_file is None:
            return {"saves": [], "error": "The demo has no project file."}
        return {"saves": list_saves(self.project_file)}

    def load_save_payload(self, body: dict[str, Any]) -> dict[str, Any]:
        """Make one saved version the working state of both pages (the project file itself is not changed)."""
        if self.project_file is None:
            return {"error": "The demo has no project file."}
        d = read_saved(self.project_file, str(body.get("file", "")))
        w = self.work
        if d.get("design"):
            w["design"] = d["design"]
            w["pits"] = [d["design"], *(d.get("more_pits") or [])]
            w["sel"] = 0
        w["lands"] = list(d.get("landforms") or [])
        plan = d.get("plan") or {}
        w["plan"] = {k: float(plan[k]) for k in EDITABLE if k in plan}
        com = (plan.get("commodities") or [{}])[0]
        if "price" in com:
            w["plan"]["commodity_price"] = float(com["price"])
        if "recovery" in com:
            w["plan"]["commodity_recovery"] = float(com["recovery"])
        w["stopes"] = d.get("stopes") if d.get("stopes") is not None else None
        w["development"] = d.get("development") if d.get("development") is not None else None
        ugd = d.get("underground") or {}
        w["ug"] = {k: float(ugd[k]) for k in UG_EDITABLE if k in ugd}
        ds = d.get("development_settings")
        w["dev_settings"] = None
        if ds:
            from ..development import dev_config_from_dict
            w["dev_settings"] = self._dev_settings_dict(dev_config_from_dict(ds))
        return {"loaded": body.get("file")}

    @staticmethod
    def _pit_code(evs) -> np.ndarray:
        """Colour code of every cell (wall status, floor 1, road 5); where pits overlap the lowest one counts."""
        codes = []
        for e in evs:
            f = e.fields
            code = np.zeros(e.pit.z.shape, np.int8)
            wall = f["in_pit"] & (f["distance"] > 0)
            for r in e.walls.itertuples():
                code[wall & (f["edge"] == int(r.wall) - 1)] = STATUS_CODE[r.status]
            code[f["in_pit"] & (f["distance"] == 0)] = 1
            code[f["road"]] = 5                  # spiral ramp road
            codes.append(code)
        if len(codes) == 1:
            return codes[0]
        z = np.stack([np.where(e.fields["in_pit"], e.pit.z, np.inf) for e in evs])
        k = np.argmin(z, axis=0)
        return np.take_along_axis(np.stack(codes), k[None], axis=0)[0]

    def _take(self, body: dict[str, Any]) -> None:
        """Keep what a page sent as the shared working state."""
        w = self.work
        if body.get("pits"):
            w["pits"] = list(body["pits"])
            w["sel"] = min(max(int(body.get("sel") or 0), 0), len(w["pits"]) - 1)
            if body.get("design") is not None:
                w["pits"][w["sel"]] = body["design"]
            w["design"] = w["pits"][w["sel"]]
        elif body.get("design") is not None:
            w["design"] = body["design"]
            if w["pits"]:
                w["pits"][min(w["sel"], len(w["pits"]) - 1)] = body["design"]
        if body.get("plan"):
            w["plan"].update({k: v for k, v in body["plan"].items() if v is not None and k != "currency"})
        if body.get("lands") is not None:
            w["lands"] = list(body["lands"])
        if body.get("stopes") is not None:
            w["stopes"] = body["stopes"]
        if body.get("development") is not None:
            w["development"] = body["development"]
        if body.get("ug"):
            w["ug"].update({k: v for k, v in body["ug"].items() if v is not None})
        if body.get("dev_settings") is not None:
            w["dev_settings"] = body["dev_settings"]

    def evaluate_payload(self, body: dict[str, Any]) -> dict[str, Any]:
        from ..evaluate import evaluate_pits

        p = self.project
        cfg = self.config_with(body.get("plan"))
        self._take({"design": body["design"], "plan": body.get("plan"), "pits": body.get("pits"), "sel": body.get("sel")})
        designs, sel = self.designs_now(), min(self.work["sel"], len(self.designs_now()) - 1)
        ev, evs = evaluate_pits(designs, p.topo, p.blocks, cfg, sel, self._ev_cache)
        crown = self._crown_check(ev.pit)
        if crown is not None:
            import pandas as pd

            ev.floor_checks = pd.concat([ev.floor_checks, pd.DataFrame([crown])], ignore_index=True)
            if crown["status"] != "green":
                order = {"green": 0, "yellow": 1, "red": 2}
                ev.summary["overall_status"] = max(ev.summary["overall_status"], crown["status"], key=order.get)
        code = self._pit_code(evs)
        self.last = (ev, body)
        out = json_safe({
            "pit": self._round(self._sub(ev.pit.z)), "code": self._sub(code).ravel().tolist(),
            "summary": ev.summary, "walls": ev.walls.to_dict("records"), "benches": ev.benches.to_dict("records"),
            "floor_checks": ev.floor_checks.to_dict("records"),
        })
        in_pit = np.logical_or.reduce([e.fields["in_pit"] for e in evs])
        out["detail"] = self._detail(ev.pit.z, code, in_pit)
        return out

    def _crown_check(self, pit) -> dict[str, Any] | None:
        """Rock left between this pit and the stopes below it, against the underground crown-pillar minimum."""
        stopes = self.stopes_now() if (self.work["stopes"] is not None or self._seed is not None) else []
        if not stopes:
            return None
        ug = self.ug_configs(None)[1]
        gap = float("inf")
        for s in stopes:
            pts = s.surface_points(5)
            pts = pts[pts[:, 2] >= pts[:, 2].max() - 1e-6]
            zs = pit.sample(pts[:, 0], pts[:, 1])
            if np.isfinite(zs).any():
                gap = min(gap, float(np.nanmin(zs - pts[:, 2])))
        if not np.isfinite(gap):
            return None
        need = ug.crown_pillar_min
        st = "green" if gap >= need else ("yellow" if gap >= need * (1 - ug.pillar_tolerance) and gap >= 0 else "red")
        return {"check": "crown pillar to stopes", "value": f"{gap:.1f} m", "status": st,
                "note": f"rock between the pit and the highest stope; min {need:g} m (underground settings)"}

    def _detail(self, z: np.ndarray, code: np.ndarray, in_pit: np.ndarray) -> dict[str, Any] | None:
        """The pit and a margin around it at full model resolution (or as fine as MAX_DETAIL allows), so benches,
        berms and ramps show; the coarse display grid stays for the surroundings."""
        if not in_pit.any():
            return None
        t = self.project.topo
        pad = int(np.ceil(DETAIL_PAD / t.cell))
        jj, ii = np.nonzero(in_pit)
        j0, j1 = max(int(jj.min()) - pad, 0), min(int(jj.max()) + pad + 1, z.shape[0])
        i0, i1 = max(int(ii.min()) - pad, 0), min(int(ii.max()) + pad + 1, z.shape[1])
        step = max(1, int(np.ceil(np.sqrt((j1 - j0) * (i1 - i0) / MAX_DETAIL))))
        zs = np.round(z[j0:j1:step, i0:i1:step].astype(float), 2)
        cs = code[j0:j1:step, i0:i1:step]
        ox, oy = self.origin
        return {"nx": int(zs.shape[1]), "ny": int(zs.shape[0]), "cell": float(t.cell * step),
                "x0": float(t.x0 + i0 * t.cell - ox), "y0": float(t.y0 + j0 * t.cell - oy),
                "z": [None if not np.isfinite(v) else float(v) for v in zs.ravel()],
                "code": cs.ravel().astype(int).tolist()}

    # -- underground --------------------------------------------------------------------------------
    def seed(self):
        """Starting stopes and development, made once (from the project's own pit), so they never jump."""
        if self._seed is None:
            p = self.project
            pit = None
            try:
                pit = evaluate(p.design, p.topo, p.blocks, p.config).pit
            except ValueError:
                pass
            cx = float(np.mean([q[0] for q in p.design.floor]))
            cy = float(np.mean([q[1] for q in p.design.floor]))
            stopes = list(p.stopes) or seed_stopes(p.blocks, p.config, p.underground, p.topo, pit, focus_xy=(cx, cy))
            dev = list(p.development) or seed_development(stopes, surface_above(p.topo, pit), p.dev_config, (cx, cy))
            self._seed = (stopes, dev)
        return self._seed

    def ug_base(self):
        """Current pit surface (follows the pit page), current stopes and development."""
        if not hasattr(self, "_lookup"):
            b = self.project.blocks
            self._lookup = _BlockLookup(b[b["mined"] < 0.5] if "mined" in b.columns else b)
        return self.pit_now(), self.stopes_now(), self.dev_now()

    def dev_config(self, body: dict[str, Any] | None):
        d = copy.deepcopy(self.project.dev_config)
        src = (body or {}).get("dev_settings") or self.work["dev_settings"] or {}
        for k in DEV_EDITABLE:
            if src.get(k) is not None:
                setattr(d, k, float(src[k]))
        for name, pr in (src.get("profiles") or {}).items():
            base = d.profiles.get(name)
            if base is not None:
                for k in ("width", "wall_height", "arch_rise", "cost_per_m"):
                    if pr.get(k) is not None:
                        setattr(base, k, float(pr[k]))
        return d

    def _evaluate_all(self, body: dict[str, Any]):
        p = self.project
        pit = self.ug_base()[0]
        cfg, ug = self.ug_configs(body)
        items = [item_from_dict(x) for x in body.get("development", [])]
        if items:                       # development is drawn: no per-stope allowance, or it would count twice
            ug.drives_per_stope = 0.0
            ug.access_m_per_stope = 0.0
        stopes = [stope_from_dict(s) for s in body.get("stopes", [])]
        ev = evaluate_stopes(stopes, p.blocks, cfg, ug, p.topo, pit)
        dcfg = self.dev_config(body)
        dv = evaluate_development(items, cfg, dcfg, p.blocks, stopes, self._lookup)
        return ev, dv, stopes, items, dcfg

    def ug_configs(self, body: dict[str, Any] | None):
        cfg = self.config_with((body or {}).get("plan"))
        ug = copy.deepcopy(self.project.underground)
        src = {**self.work["ug"], **((body or {}).get("ug") or {})}
        for k in UG_EDITABLE:
            v = src.get(k)
            if v is not None:
                setattr(ug, k, float(v))
        return cfg, ug

    def ug_init_payload(self) -> dict[str, Any]:
        p, t = self.project, self.project.topo
        pit, stopes, dev = self.ug_base()
        top = surface_above(t, pit)
        ox, oy = self.origin
        cfg, ug = self.ug_configs(None)
        main = cfg.commodities[0]
        b = p.blocks
        if "mined" in b.columns:
            b = b[b["mined"] < 0.5]
        zs = top.sample(b.x.to_numpy(), b.y.to_numpy())
        b = b[b.z.to_numpy() < np.nan_to_num(zs, nan=np.inf)]
        is_ore = revenue_per_tonne(b, cfg) > cfg.ore_cost()
        return json_safe({
            "name": p.name, "origin": [ox, oy],
            "grid": {"nx": self._sub(t.z).shape[1], "ny": self._sub(t.z).shape[0], "cell": t.cell * self.stride,
                     "x0": t.x0 - ox, "y0": t.y0 - oy},
            "topo": self._round(self._sub(t.z)), "surface": self._round(self._sub(top.z)),
            "ore": self._block_layer(b, is_ore, main, MAX_ORE_POINTS * 2),
            "stopes": [stope_to_dict(s) for s in stopes],
            "development": [item_to_dict(i) for i in dev],
            "start_stopes": [stope_to_dict(s) for s in self.seed()[0]],
            "start_development": [item_to_dict(i) for i in self.seed()[1]],
            "dev_settings": self.work["dev_settings"] or self._dev_settings_dict(self.dev_config(None)),
            "ug": {k: getattr(ug, k) for k in UG_EDITABLE},
            "plan": self.plan_now(UG_PLAN),
            "can_save": self.project_file is not None,
            "limits": {"min_dip": ug.min_dip, "q_prime": ug.q_prime, "factor_b": ug.factor_b},
        })

    def _dev_settings_dict(self, d) -> dict[str, Any]:
        return {**{k: getattr(d, k) for k in DEV_EDITABLE},
                "side_clearance": d.side_clearance, "head_clearance": d.head_clearance, "access_reach": d.access_reach,
                "profiles": {k: {"width": v.width, "wall_height": v.wall_height, "arch_rise": v.arch_rise,
                                 "cost_per_m": v.cost_per_m, "shape": v.shape} for k, v in d.profiles.items()}}

    def ug_evaluate_payload(self, body: dict[str, Any]) -> dict[str, Any]:
        ev, dv, *_ = self._evaluate_all(body)          # keep the edit as shared state only once it evaluates
        self._take({k: body.get(k) for k in ("stopes", "development", "ug", "dev_settings", "plan")})
        return json_safe({"summary": ev.summary, "stopes": ev.stopes.to_dict("records"),
                          "surfaces": ev.surfaces.to_dict("records"), "checks": ev.checks.to_dict("records"),
                          "dev": {"summary": dv.summary, "items": dv.items.to_dict("records"),
                                  "legs": dv.legs.to_dict("records"), "access": dv.access.to_dict("records")}})

    def ug_save_payload(self, body: dict[str, Any]) -> dict[str, Any]:
        ev, dv, stopes, items, dcfg = self._evaluate_all(body)
        stem = f"{datetime.now():%Y%m%d_%H%M%S}_{self.project.design.name}"
        paths = export_stopes(ev, stopes, self.output, stem)
        if items:
            paths += export_development(dv, items, dcfg, self.output, stem)
        return {"saved": [str(x) for x in paths]}

    def save_payload(self, body: dict[str, Any]) -> dict[str, Any]:
        p = self.project
        from ..evaluate import evaluate_pits

        self._take({"design": body.get("design"), "pits": body.get("pits"), "sel": body.get("sel")})
        designs = self.designs_now()
        ev, _ = evaluate_pits(designs, p.topo, p.blocks, self.config_with(body.get("plan")), self.work["sel"], self._ev_cache)
        name = designs[0].name if len(designs) == 1 else f"{len(designs)}_pits"
        stem = f"{datetime.now():%Y%m%d_%H%M%S}_{name}"
        paths = export_all(ev, self.output, stem, p.topo)
        return {"saved": [str(x) for x in paths]}


def make_handler(state: AppState):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):  # quiet
            pass

        def _send(self, code: int, body: bytes, ctype: str) -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, obj: Any, code: int = 200) -> None:
            self._send(code, json.dumps(obj, allow_nan=False).encode(), "application/json")

        def do_GET(self) -> None:
            path = self.path.split("?")[0]
            if path == "/api/init":
                return self._json(state.init_payload())
            if path == "/api/optimize/settings":
                return self._json(state.opt_settings_payload())
            if path == "/api/saves":
                return self._json(state.saves_payload())
            if path == "/api/underground":
                with state.lock:
                    return self._json(json_safe(state.underground_payload()))
            if path == "/api/projects":
                return self._json(state.projects_payload())
            if path == "/api/projects/needs":
                return self._json(json_safe(state.needs_payload()))
            if path == "/api/ug/init":
                with state.lock:
                    return self._json(state.ug_init_payload())
            name = "index.html" if path in ("/", "") else path.lstrip("/")
            f = (STATIC / name).resolve()
            if STATIC.resolve() not in f.parents and f != STATIC.resolve() or not f.is_file():
                return self._send(404, b"not found", "text/plain")
            ctype = {".html": "text/html; charset=utf-8", ".js": "text/javascript", ".css": "text/css"}.get(
                f.suffix, "application/octet-stream")
            self._send(200, f.read_bytes(), ctype)

        def do_POST(self) -> None:
            n = int(self.headers.get("Content-Length", 0))
            try:
                if self.path.startswith("/api/upload"):   # raw file body, not JSON
                    from urllib.parse import parse_qs, urlsplit

                    q = parse_qs(urlsplit(self.path).query)
                    with state.lock:
                        return self._json(json_safe(state.upload(q.get("kind", [""])[0], q.get("name", [""])[0],
                                                                  self.rfile, n)))
                body = json.loads(self.rfile.read(n) or b"{}")
                if self.path == "/api/optimize/run":     # long run: outside the evaluate lock
                    return self._json(state.opt_run_payload(body))
                with state.lock:
                    if self.path == "/api/optimize/start":
                        return self._json(state.opt_start_payload(body))
                    if self.path == "/api/optimize/save-settings":
                        return self._json(state.opt_save_settings_payload(body))
                    if self.path == "/api/optimize/classify":
                        return self._json(state.opt_classify_payload(body))
                    if self.path == "/api/optimize/export-shell":
                        return self._json(state.opt_export_shell_payload(body))
                    if self.path == "/api/optimize/design":
                        return self._json(state.opt_design_payload(body))
                    if self.path == "/api/optimize/export-design":
                        return self._json(state.opt_export_design_payload())
                    if self.path == "/api/optimize/export":
                        return self._json(state.opt_export_payload())
                    if self.path == "/api/evaluate":
                        return self._json(state.evaluate_payload(body))
                    if self.path == "/api/save":
                        return self._json(state.save_payload(body))
                    if self.path == "/api/saves/load":
                        return self._json(state.load_save_payload(body))
                    if self.path == "/api/state/save":
                        return self._json(state.state_save_payload(body))
                    if self.path == "/api/ug/evaluate":
                        return self._json(state.ug_evaluate_payload(body))
                    if self.path == "/api/projects/open":
                        return self._json(state.open_payload(body))
                    if self.path == "/api/landforms":
                        return self._json(state.lands_eval_payload(body))
                    if self.path == "/api/landforms/export":
                        return self._json(state.lands_export_payload(body))
                    if self.path == "/api/import-surface":
                        return self._json(json_safe(state.import_surface_payload(body)))
                    if self.path == "/api/projects/replace":
                        return self._json(json_safe(state.replace_payload(body)))
                    if self.path == "/api/projects/create":
                        return self._json(state.create_payload(body))
                    if self.path == "/api/ug/save":
                        return self._json(state.ug_save_payload(body))
                self._json({"error": "unknown endpoint"}, 404)
            except Exception as exc:  # report to the page, keep serving
                self._json({"error": f"{type(exc).__name__}: {exc}"}, 400)

    return Handler


def serve(project: Project, output: str | Path, port: int = 8570, open_browser: bool = True,
          project_file: str | Path | None = None, root: str | Path = "Input") -> None:
    """Run the app until Ctrl+C.

    Args:
        project: loaded project (see :func:`geomineplan.project.load_project`).
        output: folder for saved designs and reports.
        port: local port.
        open_browser: open the page in the default browser.
        project_file: the project YAML (the Optimise panel stores its settings there); ``None`` for an unsaved demo.
        root: projects folder for the Open dialog (one sub-folder per project; new projects are made there).
    """
    state = AppState(project, Path(output), Path(project_file) if project_file else None, Path(root))
    httpd = ThreadingHTTPServer(("127.0.0.1", port), make_handler(state))
    url = f"http://127.0.0.1:{port}/"
    print(f"GeoMinePlan running at {url}  (Ctrl+C to stop)")
    if open_browser:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
