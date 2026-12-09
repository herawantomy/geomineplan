"""Write an evaluation to files: Excel report, design YAML, pit surface CSV and OBJ mesh."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import yaml

from .evaluate import Evaluation
from .project import design_to_dict, json_safe


def export_all(ev: Evaluation, folder: str | Path, stem: str | None = None, topo=None) -> list[Path]:
    """Write ``<stem>_report.xlsx``, ``<stem>_design.yaml``, ``<stem>_pit.csv``, ``<stem>_pit.obj`` and, with
    ``topo``, ``<stem>_pit.tridb`` (the pit as a Micromine wireframe: pit cells only, totals as attributes).

    Returns:
        The written paths.
    """
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    stem = stem or ev.design.name
    out = []
    p = folder / f"{stem}_report.xlsx"
    with pd.ExcelWriter(p) as xw:
        pd.DataFrame([json_safe(ev.summary)]).T.rename(columns={0: "value"}).to_excel(xw, sheet_name="Summary")
        ev.walls.to_excel(xw, sheet_name="Walls", index=False)
        ev.benches.to_excel(xw, sheet_name="Benches", index=False)
        ev.floor_checks.to_excel(xw, sheet_name="Floor_Ramp", index=False)
    out.append(p)
    p = folder / f"{stem}_design.yaml"
    p.write_text(yaml.safe_dump({"design": design_to_dict(ev.design)}, sort_keys=False), encoding="utf-8")
    out.append(p)
    p = folder / f"{stem}_pit.csv"
    ev.pit.to_points().to_csv(p, index=False, float_format="%.3f")
    out.append(p)
    p = folder / f"{stem}_pit.obj"
    write_obj(ev.pit, p)
    out.append(p)
    if topo is not None:
        from .io import write_tridb
        from .optimize import shell_mesh

        verts, tris = shell_mesh(ev.pit, topo)
        if len(tris):
            s = ev.summary
            attrs = {k: f"{s[k]:.4g}" if isinstance(s[k], float) else str(s[k]) for k in
                     ("floor_rl", "ore_t", "grade", "waste_t", "strip_ratio", "margin", "ebitda") if k in s}
            out.append(write_tridb(folder / f"{stem}_pit.tridb", [(f"Pit design {stem}", verts, tris, attrs)],
                                   code=stem[:60]))
    return out


def export_stopes(ev, stopes, folder: str | Path, stem: str) -> list[Path]:
    """Write ``<stem>_stopes_report.xlsx``, ``<stem>_stopes.yaml``, ``<stem>_stopes.obj`` and ``<stem>_stopes_corners.csv``.

    Args:
        ev: :class:`~geomineplan.stope.StopeEvaluation`.
        stopes: the evaluated stopes (same order).
        folder: output folder.
        stem: file-name stem.
    """
    from .stope import stope_to_dict

    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    out = []
    p = folder / f"{stem}_stopes_report.xlsx"
    with pd.ExcelWriter(p) as xw:
        pd.DataFrame([json_safe(ev.summary)]).T.rename(columns={0: "value"}).to_excel(xw, sheet_name="Summary")
        ev.stopes.to_excel(xw, sheet_name="Stopes", index=False)
        ev.surfaces.to_excel(xw, sheet_name="Stability", index=False)
        ev.checks.to_excel(xw, sheet_name="Checks", index=False)
    out.append(p)
    p = folder / f"{stem}_stopes.yaml"
    p.write_text(yaml.safe_dump({"stopes": [stope_to_dict(s) for s in stopes]}, sort_keys=False), encoding="utf-8")
    out.append(p)
    p = folder / f"{stem}_stopes.obj"
    faces = ((0, 1, 2, 3), (4, 7, 6, 5), (0, 4, 5, 1), (3, 2, 6, 7), (0, 3, 7, 4), (1, 5, 6, 2))
    lines, rows = [], []
    for k, st in enumerate(stopes):
        c = st.corners()
        lines.append(f"o {st.name or f'S{k + 1}'}")
        lines += [f"v {x:.3f} {y:.3f} {z:.3f}" for x, y, z in c]
        for f in faces:
            i = [8 * k + j + 1 for j in f]
            lines += [f"f {i[0]} {i[1]} {i[2]}", f"f {i[0]} {i[2]} {i[3]}"]
        rows += [{"stope": st.name or f"S{k + 1}", "corner": j + 1, "x": x, "y": y, "z": z} for j, (x, y, z) in enumerate(c)]
    p.write_text("\n".join(lines) + "\n", encoding="ascii")
    out.append(p)
    p = folder / f"{stem}_stopes_corners.csv"
    pd.DataFrame(rows).to_csv(p, index=False, float_format="%.3f")
    out.append(p)
    return out


def write_obj(grid, path: str | Path) -> None:
    """Grid surface as a Wavefront OBJ triangle mesh (NaN cells skipped)."""
    ny, nx = grid.shape
    gx, gy = grid.mesh()
    idx = -np.ones((ny, nx), int)
    ok = np.isfinite(grid.z)
    idx[ok] = np.arange(ok.sum()) + 1
    lines = [f"v {x:.3f} {y:.3f} {z:.3f}" for x, y, z in zip(gx[ok], gy[ok], grid.z[ok], strict=True)]
    a, b, c, d = idx[:-1, :-1], idx[:-1, 1:], idx[1:, 1:], idx[1:, :-1]
    for t in ((a, b, c), (a, c, d)):
        m = (t[0] > 0) & (t[1] > 0) & (t[2] > 0)
        lines += [f"f {i} {j} {k}" for i, j, k in zip(t[0][m], t[1][m], t[2][m], strict=True)]
    Path(path).write_text("\n".join(lines) + "\n", encoding="ascii")
