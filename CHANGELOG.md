# Changelog

All notable changes. Versions follow `MAJOR.MINOR.PATCH`; while the version is `0.x`, a minor release may change
the project file or the Python API, and each entry lists **Upgrade notes** when that happens.

## Unreleased

### Added
- **Existing pit** (Design panel): show a pit shell or pit design from another program - DXF (3DFACE, polyface
  mesh, or crest/toe strings triangulated and clipped to the crest), `.tridb` or `x, y, z` grid CSV - in purple
  with its ore, grade, waste, strip ratio and EBITDA. New module `geomineplan.importsurface`
  (`read_dxf`, `surface_from_file`), endpoint `/api/import-surface`, upload kind `surface`.
- Click the headline to switch between EBITDA and margin (remembered in the browser), on both pages.
- **Block model view**: colour by grade, ore / waste or any code column (domain, resource class...), with a
  legend; "waste blocks too" adds the blocks below the cut-off. The view payload `ore` now holds ore and waste
  blocks with an ore flag `o` and the code columns in `cat`.

- **Block model & topography** (side panel, both pages): a new block model and / or topography for the open project, with
  its columns matched to the ones the project uses; design, costs, EBITDA settings and saves stay, old files are
  kept. `newproject.replace_inputs`, `newproject.project_needs`, endpoints `/api/projects/needs` and
  `/api/projects/replace`.

### Changed
- Open dialog: the topography field is shown from the start, not only after a block model is chosen; the demo
  button is just "Demo".

### Fixed
- A topography in other coordinates than the block model (e.g. UTM against a local grid) made a project where
  every figure was 0 without a warning. Creating or replacing now stops with both extents
  (`newproject.check_overlap`), and the uploads stay for the next try.

## 0.8.0 - 2026-12-09

First public release.

### Added
- **EBITDA settings** on both pages (royalty as a fraction of revenue, other cost per tonne of ore, fixed opex;
  all 0 by default, saved in `plan:`). EBITDA = margin - royalty - other ore cost - fixed opex and is recalculated
  with every design change. They do not change the cut-off, the optimiser or the wall colours. On the
  underground page drawn development is shown as capital after EBITDA.
- **Save design + report** also writes the pit as a `.tridb` wireframe (pit cells only, totals as attributes).
- `geomineplan --version`.

### Changed
- `numba` is now a dependency: the optimiser's max-flow is compiled; the plain-Python fallback is very slow.

## 0.6.0 - 2026-12-09

### Added
- **Pit design from an optimiser shell** (`shelldesign.design_from_shell`, app button *Design pit from shell*,
  `geomineplan optimize ... --design-rf RF`): bench-by-bench design that follows the shell for any number of
  pits, with the minimum mining width, face + berm nesting (inter-ramp angle) and a road per pit that takes the
  berm's place; exported as grid CSV, `.tridb`, DXF and OBJ.

## 0.5.0 - 2026-12-09

### Added
- **Open dialog** (both pages): open a project from the projects folder, the demo, or make a new project from a
  block-model file (CSV or `.DAT`) and a topography (CSV grid or `.tridb`) chosen in the browser; columns are
  guessed and can be changed; block size and density can be numbers when the model has no column for them.
- `geomineplan demo` and `geomineplan new`; `geomineplan app` writes the demo to `Input/demo` so Save works on it.
- `inputs.block_size` and `inputs.density` in the project file.
- README sections on your own data, the optimiser and the limitations.

## 0.4.1 - 2026-12-09

### Added
- Every Save is kept with its time in `saves/`; **Load** opens any saved version.

### Fixed
- Road grade and reach checks; safer edits of the project file.

## 0.4.0 - 2026-12-09

### Added
- Pit: click a wall and drag its arrow to push it out or pull it in; a real spiral ramp road cut into the walls.
- Camera: zoom to the pointer, double-click to turn around a spot, view bar and keys.
- Underground: copy stopes and tunnels (next along strike, a level down) and Ctrl+C / Ctrl+V; Size / Rotate /
  Move modes.
- Optimiser: iteration cap (off by default), whole-area ground, cell-size buttons with a memory/time estimate,
  ORE / WASTE / OUT block field, shell export as grid, `.tridb`, DXF and OBJ.
- Block model shown as centroid dots or true-size blocks; fine 1 m pit window in the 3D view.

## 0.3.0 - 2026-12-09

### Added
- **Development**: decline (spiral ramp), drives and shafts with arched or round profiles; checks for grade,
  bend radius, truck clearance, stand-off from stopes and access to every stope; cost and ore credit.
- **Pit optimiser**: exact maximum-value closure (minimum cut) with nested pits by revenue factor; Optimise
  panel in the app.
- Undo / redo (50 steps, Ctrl+Z / Ctrl+Y) on both pages.

## 0.2.0 - 2026-12-09

### Added
- **Underground stopes**: 3D stope editor (length, height, width, strike, dip), material with overbreak (ELOS),
  Mathews stability per wall, crown / rib / sill pillars, minimum width and dip, margin per stope; seeded stopes
  on the richest lens below the pit.

## 0.1.0 - 2026-12-09

### Added
- Interactive open-pit design check: drag the pit floor in 3D, benched walls to the topography, ore / waste
  tonnes, revenue and cost, red / yellow / green wall safety and productivity; Excel report, design YAML,
  surface CSV and OBJ.
