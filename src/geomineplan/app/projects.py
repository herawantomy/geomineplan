"""Open / new project from the app: upload a block model and a topography, build the project, switch to it."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np

from ..newproject import (
    BLOCK_SUFFIXES,
    TOPO_SUFFIXES,
    create_project,
    inspect_blocks,
    list_projects,
    safe_name,
    write_demo_mine,
)
from ..project import load_project

UPLOADS = "_uploads"
CHUNK = 1 << 20


class ProjectsMixin:
    """Needs ``self.root`` (projects folder), ``self.project_file`` and ``self.switch(project, file)``."""

    root: Path

    def projects_payload(self) -> dict[str, Any]:
        cur = None
        if self.project_file is not None:
            try:
                cur = str(Path(self.project_file).resolve().relative_to(self.root.resolve())).replace("\\", "/")
            except ValueError:
                cur = str(self.project_file)
        return {"root": str(self.root.resolve()), "projects": list_projects(self.root), "current": cur}

    def open_payload(self, body: dict[str, Any]) -> dict[str, Any]:
        if body.get("demo"):
            f = write_demo_mine(self.root / "demo_mine")
        else:
            f = (self.root / str(body.get("file", ""))).resolve()
            if self.root.resolve() not in f.parents or not f.is_file():
                return {"error": "no such project in the projects folder"}
        self.switch(load_project(f), f)
        return {"opened": str(f)}

    def upload(self, kind: str, name: str, stream, length: int) -> dict[str, Any]:
        """Store one uploaded file in ``<root>/_uploads`` and describe it."""
        from ..importsurface import SURFACE_SUFFIXES

        ok = {"blocks": BLOCK_SUFFIXES, "topo": TOPO_SUFFIXES, "surface": SURFACE_SUFFIXES}.get(kind, ())
        suffix = Path(name).suffix.lower()
        if suffix not in ok:
            return {"error": f"{kind}: use a {' or '.join(ok)} file"}
        folder = self.root / UPLOADS
        folder.mkdir(parents=True, exist_ok=True)
        dst = folder / f"{kind}{suffix}"
        left = length
        with open(dst, "wb") as fh:
            while left > 0:
                buf = stream.read(min(CHUNK, left))
                if not buf:
                    break
                fh.write(buf)
                left -= len(buf)
        if left:
            return {"error": "upload interrupted"}
        out: dict[str, Any] = {"file": dst.name, "name": Path(name).name, "mb": round(length / 1e6, 1)}
        if kind == "blocks":
            out.update(inspect_blocks(dst))
        return out

    def import_surface_payload(self, body: dict[str, Any]) -> dict[str, Any]:
        """Show an existing pit (shell or design from another program) uploaded as ``surface.<ext>``."""
        from ..evaluate import evaluate_surface
        from ..importsurface import surface_from_file

        f = self.root / UPLOADS / Path(str(body.get("file", ""))).name
        if not f.is_file():
            return {"error": "choose a pit file first"}
        p = self.project
        try:
            surf, info = surface_from_file(f, p.topo, body.get("name") or None)
        except (ValueError, KeyError) as e:
            return {"error": str(e)}
        cfg = self.config_with(body.get("plan"))
        mined = "mined" if "mined" in p.blocks.columns else None
        tot = evaluate_surface(surf, p.topo, p.blocks, cfg, float(p.design.bench_height), exclude_mined=mined)
        self._imported = {"surface": surf, "info": info, "totals": tot}
        tz, z = self._sub(p.topo.z), self._sub(surf.z)
        idx = np.nonzero((z < tz - 0.5).ravel())[0]
        info["name"] = str(body.get("label") or info["file"])
        return {"idx": idx.tolist(), "z": self._round(z.ravel()[idx]), "totals": tot, "info": info}

    def needs_payload(self) -> dict[str, Any]:
        """What the open project needs from a replacement block model (for the column list)."""
        from ..newproject import project_needs

        if self.project_file is None:
            return {"error": "the demo cannot take other files - create a new project instead"}
        import yaml

        with open(self.project_file, encoding="utf-8") as fh:
            inputs = (yaml.safe_load(fh) or {}).get("inputs") or {}
        return {"project": self.project.name, "needs": project_needs(self.project_file),
                "files": {k: inputs.get(k) for k in ("blocks", "topography")}}

    def replace_payload(self, body: dict[str, Any]) -> dict[str, Any]:
        """Swap the block model and / or topography of the open project; design, costs and saves stay."""
        from ..newproject import replace_inputs

        if self.project_file is None:
            return {"error": "the demo cannot take other files - create a new project instead"}
        up = self.root / UPLOADS
        files = {}
        for k in ("blocks", "topo"):
            v = body.get(k)
            files[k] = up / Path(str(v)).name if v else None
            if files[k] is not None and not files[k].is_file():
                return {"error": f"the {k} upload is missing - choose it again"}
        size = body.get("block_size")
        try:
            out = replace_inputs(self.project_file, files["blocks"], files["topo"], columns=body.get("columns") or {},
                                 block_size=[float(v) for v in size] if size else None,
                                 density=float(body["density"]) if body.get("density") else None, move=True)
        except (ValueError, KeyError) as e:
            return {"error": str(e)}
        self.switch(load_project(self.project_file), self.project_file)
        return {"replaced": out}

    def create_payload(self, body: dict[str, Any]) -> dict[str, Any]:
        up = self.root / UPLOADS
        blocks = up / Path(str(body.get("blocks", ""))).name
        if not blocks.is_file():
            return {"error": "choose a block-model file first"}
        topo = body.get("topo")
        topo = up / Path(str(topo)).name if topo else None
        if topo is not None and not topo.is_file():
            return {"error": "the topography upload is missing - choose it again"}
        name = safe_name(body.get("name") or Path(str(body.get("blocks_name", "project"))).stem)
        folder = self.root / name
        if (folder / f"project_{name}.yaml").exists():
            return {"error": f"a project '{name}' already exists - pick another name or open it"}
        size = body.get("block_size")
        f = create_project(
            folder, blocks, topo, grade=str(body["grade"]), unit=str(body.get("unit", "g/t")),
            price=float(body.get("price", 2300)), recovery=float(body.get("recovery", 0.9)),
            columns=body.get("columns") or {}, block_size=[float(v) for v in size] if size else None,
            density=float(body["density"]) if body.get("density") else None,
            model_type=str(body.get("model_type", "full")), name=name, move=True)
        self.switch(load_project(f), f)
        return {"opened": str(f)}
