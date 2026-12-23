# GeoMinePlan

**Interactive open-pit and underground mine design in 3D, in plain Python.**

[![CI](https://github.com/herawantomy/geomineplan/actions/workflows/ci.yml/badge.svg)](https://github.com/herawantomy/geomineplan/actions/workflows/ci.yml)
[![Python 3.10 | 3.12 | 3.13](https://img.shields.io/badge/python-3.10%20%7C%203.12%20%7C%203.13-blue)](pyproject.toml)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)
[![Latest release](https://img.shields.io/github/v/release/herawantomy/geomineplan?label=release)](https://github.com/herawantomy/geomineplan/releases)

![Open-pit design in 3D on the synthetic Demo Mine: EBITDA, ore tonnes and a red / yellow / green flag on every wall](docs/images/open_pit_design.jpg)

![Underground stopes below the pit: Mathews stability per wall, pillar checks and development cost](docs/images/underground_stopes.jpg)

Drag the pit floor, a wall, a stope or a tunnel (decline, drive, shaft) in 3D and the tonnes, the money (margin
and EBITDA) and a **red / yellow / green** flag on every wall and tunnel leg update straight away. Find the best
pit with an exact optimiser, turn a shell into a benched design with roads, and take any pit into your mine
planning package as a `.tridb`, DXF or OBJ wireframe.

**Why GeoMinePlan**

- **Fast what-if:** every drag re-evaluates the pit in well under a second; undo / redo up to 50 steps.
- **Exact optimiser:** the maximum-value pit is solved exactly as a minimum cut (the same problem as
  Lerchs-Grossmann and pseudoflow), with nested shells by revenue factor.
- **Checked against a real study:** on a gold feasibility study the shells reproduced the study's profit curve
  within 2 %, and the design built from a shell matched the study's design pit within 3 % in ore, grade and waste
  (the study's data is private and not in this repository).
- **Your data, offline:** open your own block model (CSV or `.DAT`) and topography (CSV, `.asc`, DXF or `.tridb`) in the
  browser; the app runs on `127.0.0.1` with a bundled three.js and no internet calls.

- **Is it safe?** Every wall is checked against its geotechnical domain: batter (face) angle, inter-ramp angle,
  overall slope and berm width. Floor width and ramp grade and width are checked against the fleet.
- **Does it pay?** Ore and waste tonnes, grade, metal, revenue, mining, processing and G&A cost, margin and strip
  ratio, for the whole pit, for every bench and for the ground behind every wall.
- **Quick to try.** It runs on its own (numpy, pandas, scipy, shapely; numba makes the pit optimiser fast). The 3D page uses a bundled copy of
  three.js, so it works offline.

Maintainer: Tomy Hidayat Herawan. MIT licence. See [CHANGELOG.md](CHANGELOG.md), [CONTRIBUTING.md](CONTRIBUTING.md)
and [SECURITY.md](SECURITY.md).

## Interactive site

Try it on any phone or computer without installing anything: **https://herawantomy.github.io/geomineplan/** - a
static tour on the synthetic Demo Mine (block model, pit optimiser shells, shell to benched design, wall safety flags,
underground stopes with Mathews stability, tonnes and EBITDA) in 3D. Every number on it comes from real package runs
made by `python tools/build_site.py`, which writes the page to `site/`.

## Install and run

```bash
pip install git+https://github.com/herawantomy/geomineplan.git    # or the wheel from the Releases page
# from a clone: pip install -e .
geomineplan --version
geomineplan app            # opens the Demo Mine in the browser (http://127.0.0.1:8570); writes it to Input/demo_mine first
geomineplan check          # small synthetic demo in the terminal + report files in Output/
geomineplan stopes         # stopes and development below the demo pit + report files in Output/
geomineplan demo Input/demo_mine                  # only write the Demo Mine project (--small: the small synthetic demo)
geomineplan app Input/PIT1/project_PIT1.yaml --output Output/PIT1
```

The demo in the app is the **Demo Mine** ([examples/demo_mine](examples/demo_mine/README.md)): one synthetic
gold-silver mine shared with MineGeo (drilling, resource and grade-control models, production, reconciliation) and
GeoOperate (haulage), here as a GeoMinePlan project on its kriged resource model. The small synthetic demo used by the
tests and `check` / `stopes` is a hill with a gold lens dipping 60 degrees east (`geomineplan/synthetic.py`). Both are
made up: no real deposit, company or site data is in this repository.

### Your own block model and topography

In the app press **Open** (top bar, both pages):

1. **Projects** lists every project in the projects folder (`Input/` by default, `--projects` to change) and
   the demo; click one to open it.
2. **New project from your files**: choose the block model (CSV, one row per block, or a `.DAT` file) and,
   optionally, the topography (see [Topography files](#topography-files); the field is there from the
   start, so either file can be chosen first). The app reads the columns
   and guesses which is which (`EAST/NORTH/RL`, `SG` for density, grade columns such as `AU`, `CU_PCT`); check
   them, pick the grade column, unit (g/t or %), price and recovery, and whether the model holds every block or
   ore blocks only. Block size and density can be typed as numbers when the model has no column for them.
3. **Create and open** copies the files into `Input/<name>/`, writes `project_<name>.yaml` with your columns and
   placeholder costs and slope limits, and draws a rough starting pit over the paying blocks. Drag it or run the
   optimiser, set your own costs and slopes, and press **Save**.

The block model and topography must be in the same coordinates: when the topography covers less than half of
the block model, the app stops and shows both extents (e.g. a block model on a local mine grid with a topography in
UTM).

**Block model & topography** (side panel, under the page switch, both pages) puts a new block model and / or topography
into the open project instead of making a new one: match the new model's columns to the ones the project uses
(grade, density, geotech domain...) and press **Replace and reload**. The design, prices, costs, EBITDA settings
and saved versions stay; the new files are copied next to the project file with a time stamp and the old ones stay
in the folder. Press **Save** first, as changes not saved are dropped when the project reloads.

Without a topography file the ground is the top of the block model (only right for a full model). The same from
the command line:

```bash
geomineplan new Input/PIT1 --blocks bm.csv --topo topo.csv --grade AU --unit g/t --price 2300     --column x=EAST --column y=NORTH --column z=RL --column density=SG --block-size 10 10 5
```

#### Topography files

| File | What is read |
|---|---|
| `.csv` | `x, y, z` grid points on a regular spacing |
| `.asc` | ESRI ASCII grid, square cells, lower-left corner or cell centre, no-data cells left empty |
| `.dxf` (ASCII) | 3DFACE triangles or a polyface mesh; otherwise the contour or survey strings, triangulated. The strings must carry their elevations; strings at elevation 0 (frames, title blocks) are left out when the others are far from 0 |
| `.tridb` | a surface wireframe |

`cell:` under `inputs:` sets the grid size in metres. Without it a DXF or `.tridb` is gridded at 5 m and an `.asc`
keeps its own cells; an `.asc` or DXF that would need more than 1 million cells is made coarser (an `.asc` keeps every
n-th point). An `.asc` is never made finer than the file.

In the app:

| Action | What happens |
|---|---|
| drag a white ball | moves that floor corner |
| drag the blue cone up or down | changes the floor RL |
| click a small grey ball | adds a corner in the middle of that edge |
| right-click a white ball | removes that corner |
| sliders | bench height, batter, berm, ramp, price, recovery, costs |
| Save design + report | writes the design YAML, an Excel report, the pit surface CSV, an OBJ mesh and a `.tridb` wireframe (opens in Micromine) |
| Undo / Redo, Ctrl+Z / Ctrl+Y (or Ctrl+Shift+Z) | steps back and forward through the last 50 changes, on both pages; one slider drag or one handle drag is one step |
| click a wall (or its marker) | picks it; drag the orange double arrow to push the whole wall out or pull it in (0.5 m steps) |
| drag the gold ball on the floor | sets where the spiral ramp road reaches the floor; "Ramp turns" = clockwise or anticlockwise |
| Open (top bar, both pages) | opens another project or the demo, or makes a new project from your block model and topography files |
| Save (top bar, both pages) | writes the pit, stopes, development and edited settings into the project YAML (comments kept); every Save is also kept in `saves/` with its time, and **Load** opens any of them |
| Ore blocks / Show as blocks | ore as centroid dots or as blocks at their own size |
| Underground | shows the stopes and tunnels under the pit; the pit checks the crown pillar to them |

Camera (both pages): wheel zooms toward the pointer, double-click a spot to turn around it, right drag or Shift +
left drag pans; view bar and keys **D** plan, **N / S / E / W** look north / south / east / west, **H** start view,
**+ / −** zoom.

**Ramp road.** With a ramp width and no ramp sectors, the pit gets a spiral road cut into the walls: it leaves the
floor at the gold ball, climbs at the ramp grade lap after lap to the crest, and the benches above each crossing move
out by the road width, so tonnes, waste, money and the overall wall angles include it.

## Folders

```
Input/<PROJECT>/   topography, block model, project YAML   (git-ignored)
Output/<PROJECT>/  saved designs and reports               (git-ignored)
src/geomineplan/   the package
```

## Project file

```yaml
name: Pit 1
inputs:
  topography: topography.csv     # x, y, z grid points, .asc, .dxf (cell) or .tridb (topography_name, cell)
  blocks: block_model.csv        # x, y, z, dx, dy, dz, density, grades; or a Micromine .DAT
  columns: {au: AU_FIN}          # optional renames {standard: yours}
  block_size: [10, 10, 5]        # optional, when the model has no dx, dy, dz columns
  density: 2.7                   # optional, when the model has no density column
plan:
  block_model_type: full         # full (ore + waste blocks) or ore_only (waste = pit volume minus ore)
  geotech:
    default: {batter_max: 75, ira_max: 55, overall_max: 50, berm_min: 6}
    weathered: {batter_max: 60, ira_max: 40, overall_max: 38, berm_min: 8}
  domain_column: domain          # block column naming the geotechnical domain
  commodities:
    - {column: au, unit: g/t, price: 2300, recovery: 0.9, selling_cost: 0.02}
  mining_cost_ore: 3.0           # per tonne
  mining_cost_waste: 2.5
  processing_cost: 18
  ga_cost: 4
  royalty: 0                     # EBITDA only: fraction of revenue (0.05 = 5 %); default 0
  other_cost_ore: 0              # EBITDA only: any other cost per tonne of ore; default 0
  fixed_cost: 0                  # EBITDA only: fixed operating cost for the whole plan; default 0
design:
  floor: [[540, 520], [660, 520], [680, 600], [660, 690], [540, 690]]
  floor_rl: 300
  bench_height: 10
  batter: 70
  berm: 6
  ramp_width: 20
  ramp_grade: 10
landforms:                       # optional waste dumps and stockpiles (drawn in the app)
  - {name: west dump, kind: dump, footprint: [[300, 200], [450, 200], [450, 380], [300, 380]], top_rl: 360,
     lift_height: 20, slope: 37, berm: 15, swell: 1.3, density: 2.7}
```

## How it works

1. **Walls.** Every cell outside the floor polygon gets its distance to the floor and the outward direction.
   One bench takes `H / tan(batter) + berm` metres horizontally, so the wall rises bench by bench until it meets
   the topography. Sectors can give different batters and berms by direction.
2. **Tonnes.** Each block counts the part of its height between the pit surface and the topography.
   A block is ore when its net revenue per tonne pays processing and G&A (the marginal cut-off), after dilution
   and mining recovery.
3. **Money.** Revenue = metal x price x recovery x (1 - selling cost). Mining cost per tonne grows with depth
   (`mining_cost_per_bench`). **EBITDA** of the design on screen = margin - royalty - other ore cost - fixed opex
   (undiscounted; no capital, depreciation, interest or tax). Royalty (fraction of revenue), other cost per tonne
   of ore and fixed opex are **EBITDA settings** (own panel on both pages, `plan:` in the project file, default 0):
   they do not change the cut-off, the optimiser or the wall colours, and every design change recalculates
   EBITDA. On the underground page drawn development (decline, drives, raises) counts as capital and is shown
   after EBITDA, not in it.
4. **Flags.** Each floor edge is one wall. Safety: an angle within `tolerance_deg` below its limit is yellow and
   above the limit is red; a berm narrower than the minimum is yellow (up to `tolerance_berm`) or red.
   Productivity: the cash margin of the ground behind that wall; within `margin_yellow` of break-even is yellow,
   below is red. The wall shows the worse of the two.

## Pit optimiser

The **Optimise pit** panel (or `geomineplan optimize`) finds the maximum-value pit for the price and costs on
the page, and nested pits for a range of revenue factors. The block model is put on a regular grid of cells,
each cell gets its cash value with the same ore / waste rules as above, and the overall slope becomes
precedence arcs (a cell can only be mined when the cone of cells above it is mined). The best pit is the
maximum-value closure of that graph, solved exactly as a minimum cut (SciPy maximum flow), the same problem the
Lerchs-Grossmann and pseudoflow methods solve. Pick a shell to see it, use it as the start pit, or save it as a
grid, DXF, OBJ or `.tridb` wireframe with the block model flagged ORE / WASTE / OUT.

## Pit design from a shell

**Design pit from shell** (Optimise panel, after a run) or `geomineplan optimize ... --design-rf 1` turns an
optimiser shell into a pit design the way a designer does it bench by bench, for any number of pits:

- at each bench floor the outline follows the shell at that level;
- any part narrower than the fleet's minimum mining width (`min_mining_width`) is widened;
- every bench holds the one below plus a face (bench height / tan batter) and a berm, so no wall is steeper than
  the inter-ramp angle;
- in every pit a road (`ramp_width`, `ramp_grade`) runs down the walls, turning the same way round the pit, and
  takes the place of the berm where it passes.

The design is shown in orange with its ore, waste and margin against the shell. **Save design pit** writes it as a
grid CSV, `.tridb`, DXF and OBJ. Bench height, batter, berm and road come from the Design sliders.

Checked on a real feasibility study: designed from a shell holding the same ore as the study's shell, with the
study's benches and road, the pit came within 2-3 % of the study's design pit in ore, grade and waste, over the same
footprint area. Road switchbacks, pit exits and roads between pits are not drawn, so treat the result as a check
of the shell and a starting outline, not as the final design.

## Layout

The side panel is in groups that open and close with a click (**Open all** / **Close all** at the top); the app
remembers which ones you left open. Pit page: **Pits & design**, **Results** (per pit, totals, walls, floor &
ramp, benches, report), **View** (block model, colours, scene), **Prices & costs** (with EBITDA settings),
**Pit optimiser**, **Compare & import**, **Project data** (replace block model / topography). Underground page:
**Stope**, **Development** (with its rules), **Results**, **View**, **Prices & costs**, **Rock & pillars**,
**Project data**. The top toolbar holds Open, Save, Load, Draw pit, Undo, Redo and the **light / dark** switch
(the first time it follows the Windows setting).

## Several pits

A project can hold any number of pits (e.g. a north and a south pit). At the top of the Design panel:

- **Pit** picks the pit the sliders and handles edit; **Pit name** renames it;
- **Draw pit** (also in the top bar) draws a new one: click the corners of its floor on the map, double-click or Enter to finish
  (Backspace removes the last corner, Esc cancels). The new pit takes the slopes and road of the selected pit and
  a floor three benches below its lowest corner; set the floor RL and drag the corners from there;
- **Remove pit** takes the selected pit out (Undo brings it back).

The **Result** table lists every pit on its own (ore, grade, waste, EBITDA or margin, status; click a row to edit
that pit). The headline and the totals come from all pits together, with ground shared by two overlapping pits
counted once. A pit that reaches the edge of the topography gets a yellow **topography edge** check (it is cut
there and tonnes beyond are missing); optimiser shells cut at that edge are marked &#9986; in the shell table.
**Save** writes pit 1 as `design:` and the others as `more_pits:` in the project file, so older
project files open unchanged.

## Waste dumps and stockpiles

The **Dumps & stockpiles** group of the side panel adds earthworks next to the pits:

- **Draw dump** / **Draw stockpile**: click the corners of the toe line on the map, double-click or Enter to finish
  (Backspace removes the last corner, Esc cancels). A new dump is raised at once until it holds the pit waste that
  the other dumps do not hold (or as high as its slopes allow); a new stockpile gets one lift;
- **edit on the map** like the pit: drag the orange corners of the selected landform, drag a small pale ball to add
  a corner, right-click a corner to remove it, and drag the brown cone up or down for the top RL (or type the
  values in the boxes); Undo takes each step back;
- every landform is built in lifts: **lift height**, **face angle** (angle of repose, about 37&deg;) and **berm width**
  between lifts (0 = one continuous face), cut flat at the **top RL** (empty = as high as the slopes allow). The dump
  rises from the drawn toe line at its overall slope and drapes over any ground that is higher (a ridge inside the
  footprint starts the slope again from its own height); the crest lines are smoothed over half a lift width and
  every berm sits at an absolute level (top RL minus whole lifts), so berms are horizontal all round like pit
  benches. On a hillside the lower lifts are buried where the ground is higher. Over a pit it fills the pit first
  (reported as backfill);
- **Overall angle** shows the toe-to-crest angle of the selected landform (faces plus berms) and can be typed: the
  berm width is then set to give that angle (up to the face angle, no berms). Below it the panel gives the highest
  point the slopes allow and warns when the top RL is set above it: a landform is only as high as about half its
  narrowest width &times; tan(overall angle), so widen the footprint or steepen the overall angle to go higher;
- **Fit to pit waste** sets the top RL again after the pits or the other dumps changed;
- the table gives each one's loose **volume**, the in-situ tonnes it **holds** (volume / swell &times; density),
  its height and a rough **haul**: the straight line from the nearest pit plus the ramp needed to climb from the pit
  floor to half the dump height at that pit's ramp grade. Below it: pit waste against the room in all dumps;
- **Export DXF + tridb** writes each landform as a DXF (3DFACE) and all of them in one `.tridb`, with a CSV of
  volumes, into the output folder.

Dumps are brown and stockpiles grey in the 3D view; **Save** keeps them as `landforms:` in the project file.
Defaults: dump 20 m lifts, 37&deg; faces, 15 m berms (about 26&deg; overall), swell 1.3, the plan's waste density;
stockpile 10 m lifts, no berm, swell 1.2, the ore density. Haul distance is a straight-line estimate, not a road design.

## Existing pit from another program

**Existing pit** (Design panel) shows a pit shell or pit design made elsewhere in purple over the topography, with
its ore, grade, waste, strip ratio and EBITDA (or margin) at the prices and costs on screen. It reads:

- **DXF** (ASCII): 3DFACE triangles or a polyface mesh are used as the surface. A DXF with only strings (bench
  crest and toe strings as 3D polylines, or LWPOLYLINE contours at their elevation) is triangulated from the
  string points and clipped to the largest closed string, the pit crest;
- **.tridb** wireframe: every triangulation in the file (the lowest one where they overlap);
- **CSV** of `x, y, z` grid points, or an ESRI ASCII grid (**.asc**).

The file must be in the project coordinates. The pit is never above the ground: where the file is higher, or has
no data, the topography is kept. **Hide pit** / **Remove** clear it; the dragged design is not changed.

## Block model view

**Block model** (bottom of the side panel, both pages) shows the blocks as dots or at their real size, with a
legend at the bottom left. **Colour** picks:

- **grade classes** (default): blue for low grade through green, yellow, orange and red to magenta for the
  highest, as in mining software. The class limits start as rounded values from the ore grades (e.g. 1, 1.5, 2,
  2.5, 4, 7.5 g/t) and can be typed in the panel (`0.5, 1, 2, 5, 10`; empty = automatic); the legend lists every
  class with its number of blocks;
- **grade (continuous)** of the main commodity (log scale, top of the scale at the 98th percentile of the ore blocks);
- **ore / waste**: ore = revenue above processing + G&A at the prices when the project opened, waste below;
- any **code column** of the block model (2 to 20 distinct values, e.g. domain, resource class, rock type).

**waste blocks too** adds the blocks below the cut-off (ore and waste are each a random sample of up to 25,000
blocks on the pit page and 50,000 on the underground page when the model is larger). Blocks already mined, and on
the underground page blocks above the pit, are left out.

## Headline: EBITDA or margin

Click the headline figure (top left, both pages) to switch between **EBITDA** (with the EBITDA settings) and
**margin** (revenue minus mining, processing and G&A, as before the EBITDA settings). The choice is remembered in
the browser.

## Limitations

GeoMinePlan is a screening and teaching tool for "what if" questions, not a replacement for a mine-planning
package or a study by qualified people. In particular:

- **No numbers in it are recommendations.** Costs, prices, recoveries, slope limits, stope stability factors and
  development costs are placeholders; set your own.
- **Slopes.** One overall angle per optimiser run and batter / inter-ramp / overall / berm limits per domain for
  the design check; no stability analysis, groundwater or sector-by-sector design acceptance.
- **Optimiser.** Exact for the cell values and the precedence pattern it builds, but cell size and the slope
  pattern change the answer; check it against your usual optimiser before using it for decisions.
- **Ramp.** A spiral road at one grade and width (in the drag design and in the design from a shell); no
  switchbacks, exits or detailed haul-road design.
- **Underground.** Stope stability uses approximate Mathews stability-graph lines and simple ELOS overbreak;
  development checks are geometric (grade, bend radius, clearance, stand-off, access). No ventilation, haulage
  or fill design.
- **No schedule.** There is no period-by-period mining or processing schedule, discounting or NPV.
- **Validation.** The tests check geometry and arithmetic on synthetic data. The optimiser, the pit tonnage
  calculation and the design from a shell were also checked privately against a gold feasibility study (shell
  profit curve within 2 %, design pit ore and waste within 3 %); that study's data is not in this repository.

## Underground stopes

Open **Underground stopes** in the app (or `/stope.html`). Each stope is a box that leans with the orebody: centre,
strike, dip, strike length, vertical height and true width. If the project lists no `stopes:`, starting stopes are
placed on the richest lens below the pit: a plane fitted to that lens gives strike and dip, the lens is cut into
panels with rib and sill pillars, each panel's width and position are fitted to its own ore, and the panels with the
best margin are kept.

| Action | What happens |
|---|---|
| click a stope | picks it |
| drag a white ball | changes the strike length (the other end stays put) |
| drag a blue cube | changes the width (hanging wall or footwall side) |
| drag an orange cone | changes the height (back or floor) |
| drag the gold ring | turns the strike |
| drag the stope / Shift + drag | moves it sideways / up and down (snaps to sublevels) |
| + Next along strike, + Copy a level down | copies the stope one pillar away |

Per stope: tonnes and grade with ELOS overbreak on the hanging wall and footwall and mining recovery (all of it goes
to the mill), dilution, development metres, stoping, processing, G&A, development and backfill cost, and margin.
Each wall is coloured by the Mathews stability graph: hydraulic radius against limits set by N' = Q' x A x B x C
(green = stable, yellow = needs support, red = caving). Crown pillar to the pit or topography, rib and sill pillars
between stopes, minimum width and dip are checked too. The default Mathews limit lines are approximate power-law
fits read off the extended stability graph - replace them with your site's calibrated lines (`underground:` in the
project file: `stable_k`, `stable_exp`, `cave_k`, `cave_exp`, `factor_a`, `factor_b`).

**Save stopes + report** writes `_stopes_report.xlsx` (Summary, Stopes, Stability, Checks), `_stopes.yaml`,
`_stopes.obj` and `_stopes_corners.csv`.

**Editing modes (underground).** Click a stope or tunnel to pick it; click it again to switch **Size** (axis-locked:
length, width, height; tunnel ends slide along the tunnel) → **Rotate** (strike and dip rings; tunnel turn and grade
tilt around the other end) → **Move** (east / north / up arrows, white grab disc, or drag the body; Shift = up/down).
Picking another item keeps the mode. "+ Next along strike" and "+ Copy a level down" work on stopes and tunnels and
skip places already taken. **Ctrl+C / Ctrl+V** copies the picked stope or tunnel to where the mouse points.

## Development: decline, drives, shafts

On the same underground page. Tunnels have an **arched profile** - flat floor, straight walls, round back - set by
width, wall height and arch rise (shafts and raises are round). The panel draws the profile with the truck inside it.

| Item | How it is drawn | Handles |
|---|---|---|
| ramp (decline) | portal, then a straight leg meeting a circle tangentially, then a spiral down at the set grade to a bottom RL | blue ball = portal (stays on the ground or pit), gold ball = spiral centre, orange cone = bottom |
| drive (drift, crosscut, level access) | a line of points | white balls (Shift = up/down), pale ball = add a bend, right-click = remove |
| shaft / raise | vertical, round, collar to bottom | blue ball = collar, orange cone = bottom |

Checks: grade of every leg (ramps against `max_ramp_grade`, e.g. 1 in 7; drives against `max_drive_grade`), plan
bend radius against `min_turn_radius`, profile against truck width and height plus clearances, ramp and shaft
standoff from the stopes, and whether every stope has a drive within `access_reach` of its floor. Cost = metres x
cost per metre of the profile (shafts: depth x `shaft_cost_per_m`); ore cut by development is credited.

When development is drawn, the per-stope development allowance (`drives_per_stope`, `access_m_per_stope`) is
switched off, so it is not counted twice. The status box shows the **project margin** = stope margin - development
net cost. If a project lists no `development:`, a starting layout is seeded: a footwall spiral decline from the pit
floor, a footwall drive and crosscut on every sublevel, and a ventilation raise.

Saving also writes `_development_report.xlsx` (Summary, Development, Legs, Stope_Access, Profiles),
`_development.yaml`, `_development.obj` (tunnel solids) and `_centrelines.csv`.

## Readers

- `read_micromine_dat`: Micromine extended data files (block models), with the block-model rotation applied
  so that coordinates come out in the real-world grid.
- `read_tridb`, `mesh_to_grid`: surface triangulations from `.tridb` files.
- `read_grid_csv`, `Grid.from_points`: gridded or scattered `x, y, z` points.

## Tests

```bash
pip install -e .[dev]
pytest
```
