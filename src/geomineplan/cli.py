"""Command line: ``geomineplan app | demo | new | check | stopes | optimize``."""

from __future__ import annotations

import argparse
from pathlib import Path

from .project import demo_project, load_project


def _project(path: str | None):
    return demo_project() if path in (None, "demo") else load_project(path)


def main(argv: list[str] | None = None) -> int:
    from . import __version__

    ap = argparse.ArgumentParser(prog="geomineplan", description="Interactive open-pit and underground mine design.")
    ap.add_argument("--version", action="version", version=f"geomineplan {__version__}")
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("app", help="open the 3D drag-and-edit app")
    a.add_argument("project", nargs="?", default="demo", help="project YAML, or 'demo' (written to <projects>/demo)")
    a.add_argument("--projects", default="Input", help="projects folder for the Open dialog (default Input)")
    a.add_argument("--output", default="Output", help="folder for saved designs and reports")
    a.add_argument("--port", type=int, default=8570)
    a.add_argument("--no-browser", action="store_true")
    d = sub.add_parser("demo", help="write the synthetic demo project (block model, topography, YAML) to a folder")
    d.add_argument("folder", nargs="?", default="Input/demo_mine")
    d.add_argument("--small", action="store_true", help="the small synthetic demo instead of the Demo Mine")
    n = sub.add_parser("new", help="make a project folder from a block-model file and a topography file")
    n.add_argument("folder", help="new project folder, e.g. Input/PIT1")
    n.add_argument("--blocks", required=True, help="block model: CSV (one row per block) or .DAT")
    n.add_argument("--topo", help="topography: CSV of x, y, z grid points, .asc, .dxf or .tridb (default: top of the block model)")
    n.add_argument("--grade", required=True, help="grade column, e.g. AU")
    n.add_argument("--unit", default="g/t", choices=["g/t", "%"])
    n.add_argument("--price", type=float, default=2300.0, help="per troy ounce (g/t) or per tonne of metal (%%)")
    n.add_argument("--recovery", type=float, default=0.9)
    n.add_argument("--column", action="append", default=[], metavar="STD=YOURS",
                   help="column name where yours differs: x, y, z, dx, dy, dz, density, domain (repeatable)")
    n.add_argument("--block-size", type=float, nargs=3, metavar=("DX", "DY", "DZ"))
    n.add_argument("--density", type=float, help="one density when the model has no density column")
    n.add_argument("--ore-only", action="store_true", help="the model holds ore blocks only")
    c = sub.add_parser("check", help="evaluate the project's design and write the report")
    c.add_argument("project", nargs="?", default="demo")
    c.add_argument("--output", default="Output")
    u = sub.add_parser("stopes", help="evaluate the project's stopes and development (seeded below the pit if none) "
                                      "and write the reports")
    u.add_argument("project", nargs="?", default="demo")
    u.add_argument("--output", default="Output")
    o = sub.add_parser("optimize", help="nested optimal pits by revenue factor (exact min-cut); settings from the "
                                        "project's optimize: section", add_help=False)
    o.add_argument("rest", nargs=argparse.REMAINDER)
    args = ap.parse_args(argv)
    if args.cmd == "optimize":
        from .optimize import main as optimize_main

        optimize_main(args.rest)
        return 0
    if args.cmd == "demo":
        from .newproject import write_demo, write_demo_mine

        print("wrote", (write_demo if args.small else write_demo_mine)(args.folder))
        return 0
    if args.cmd == "new":
        from .newproject import create_project

        cols = dict(c.split("=", 1) for c in args.column)
        f = create_project(args.folder, args.blocks, args.topo, grade=args.grade, unit=args.unit, price=args.price,
                           recovery=args.recovery, columns=cols, block_size=args.block_size, density=args.density,
                           model_type="ore_only" if args.ore_only else "full")
        print("wrote", f, "- open it with: geomineplan app", f)
        return 0
    if args.cmd == "app" and args.project in (None, "demo"):
        from .newproject import write_demo_mine

        args.project = str(write_demo_mine(Path(args.projects) / "demo_mine"))
    proj = _project(args.project)
    if args.cmd == "app":
        from .app import serve

        pfile = None if args.project in (None, "demo") else Path(args.project)
        serve(proj, Path(args.output), args.port, not args.no_browser, pfile, args.projects)
        return 0
    from .evaluate import evaluate
    from .export import export_all, export_stopes

    if args.cmd == "stopes":
        import numpy as np

        from .development import evaluate_development, export_development, seed_development
        from .stope import evaluate_stopes, seed_stopes, surface_above

        try:
            pit = evaluate(proj.design, proj.topo, proj.blocks, proj.config).pit
        except ValueError:
            pit = None
        focus = tuple(np.mean(proj.design.floor, axis=0))
        stopes = proj.stopes or seed_stopes(proj.blocks, proj.config, proj.underground, proj.topo, pit, focus_xy=focus)
        items = proj.development or seed_development(stopes, surface_above(proj.topo, pit), proj.dev_config, focus)
        ug = proj.underground
        if items:                      # drawn development replaces the per-stope allowance
            ug.drives_per_stope, ug.access_m_per_stope = 0.0, 0.0
        ev = evaluate_stopes(stopes, proj.blocks, proj.config, ug, proj.topo, pit)
        dv = evaluate_development(items, proj.config, proj.dev_config, proj.blocks, stopes)
        for k, v in ev.summary.items():
            print(f"{k:>14}: {v:,.2f}" if isinstance(v, float) else f"{k:>14}: {v}")
        if len(ev.stopes):
            print(ev.stopes[["stope", "mined_t", "grade", "dilution_pct", "margin", "safety", "economics", "status"]]
                  .round(2).to_string(index=False))
        print(dv.items[["item", "kind", "length_m", "cost", "status"]].round(1).to_string(index=False))
        print(f"EBITDA {ev.summary['ebitda']:,.0f} {proj.config.currency}; development (capital) "
              f"{dv.summary['total_m']:,.0f} m, net cost {dv.summary['net_cost']:,.0f}; after development "
              f"{ev.summary['ebitda'] - dv.summary['net_cost']:,.0f} {proj.config.currency}")
        paths = export_stopes(ev, stopes, args.output, f"{proj.design.name}_stopes")
        if items:
            paths += export_development(dv, items, proj.dev_config, args.output, f"{proj.design.name}_stopes")
        for p in paths:
            print("wrote", p)
        return 0

    ev = evaluate(proj.design, proj.topo, proj.blocks, proj.config)
    for k, v in ev.summary.items():
        print(f"{k:>16}: {v:,.2f}" if isinstance(v, float) else f"{k:>16}: {v}")
    print(ev.walls[["wall", "azimuth", "ira", "overall", "margin", "safety", "productivity", "status"]].round(1).to_string(index=False))
    for p in export_all(ev, args.output, proj.design.name, proj.topo):
        print("wrote", p)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
