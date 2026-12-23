// GeoMinePlan page: three.js scene, drag handles, live evaluation through the local API.
import * as THREE from "three";
import { OrbitControls } from "./vendor/OrbitControls.js";
import { createHistory } from "./history.js";
import { bindViewKeys } from "./views.js";
import { createOreLayer } from "./ore.js";
import { createWallEditor } from "./wall.js";
import { addLoadButton } from "./saves.js";
import { addOpenButton, addReplacePanel, uploadFile } from "./open.js";
import { decorateToolbar } from "./icons.js";
import { addThemeButton, initTheme, organisePanel } from "./panel.js";
import { headLabel, headMode, headToggle, headValue } from "./headline.js";

initTheme();
const PANEL_SPEC = [
  { key: "design", title: "Pits & design", open: true, parts: [{ sec: "Design" }] },
  { key: "dumps", title: "Dumps & stockpiles", open: false, parts: [{ sec: "Dumps" }] },
  { key: "results", title: "Results", open: true, parts: [{ sec: "Result" }, { sec: "Walls", sub: "Walls" },
    { sec: "Floor", sub: "Floor & ramp" }, { sec: "Benches", sub: "Benches" }, { ids: ["save", "reset"], btns: true, sub: "Report" }] },
  { key: "view", title: "View", open: true, parts: [{ ids: ["toggleOre", "oreMode", "oreBy"], btns: true, sub: "Block model" },
    { ids: ["oreWaste", "oreBreaksRow"], row: true }, { ids: ["toggleUG", "topView"], btns: true, sub: "Scene" }] },
  { key: "cost", title: "Prices & costs", open: false, parts: [{ sec: "Price" }, { sec: "EBITDA", sub: "EBITDA settings" }] },
  { key: "opt", title: "Pit optimiser", open: false, parts: [{ sec: "Optimise" }] },
  { key: "compare", title: "Compare & import", open: false, parts: [{ ids: ["imp_file", "imp_msg", "imp_btns"], row: true, sub: "Existing pit from another program" }] },
  { key: "data", title: "Project data", open: false, parts: [{ ids: ["r_box"], strip: true, sub: "Block model & topography" }] },
];

const $ = (id) => document.getElementById(id);
// Toy-world palette (bright grass, warm sand benches, candy status tints) in linear-ish sRGB 0..1.
const hex = (h) => { const c = new THREE.Color(h); return [c.r, c.g, c.b]; };
const PAL = {
  grassLo: hex(0x5cbf3a), grassHi: hex(0x9be04f), dirt: hex(0xc99a5b),
  soilA: hex(0xe8b877), soilB: hex(0xd49a5c), floor: hex(0xb7804a), road: hex(0x9c958a),
  status: { 2: hex(0x48d16a), 3: hex(0xffc93c), 4: hex(0xff5a4a) },
};
const mix = (a, b, t) => [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t];
let INIT, design, initialDesign, plan, zRef = 0, pits = [], sel = 0, initialPits = [];
let terrain, oreLayer = null, floorLine, rlHandle, detailMesh = null, ZMIN = 0, ZMAX = 1, coarseIndex = null;
let handles = [], mids = [], labels = [];
let inFlight = false, pending = false, lastResult = null;
let hist = null;

// ------------------------------------------------------------------------------------------ scene
const view = $("view");
const renderer = new THREE.WebGLRenderer({ antialias: true });
renderer.setPixelRatio(window.devicePixelRatio);
renderer.shadowMap.enabled = true; renderer.shadowMap.type = THREE.PCFSoftShadowMap;
view.appendChild(renderer.domElement);
const scene = new THREE.Scene();
function skyTexture() {           // soft sky gradient (night blue in dark mode)
  const dark = document.documentElement.dataset.theme === "dark";
  const c = document.createElement("canvas"); c.width = 2; c.height = 256;
  const x = c.getContext("2d"), g = x.createLinearGradient(0, 0, 0, 256);
  const st = dark ? ["#0a1220", "#16263b", "#2b3f57"] : ["#5fb8f5", "#a9dcff", "#e9f7ff"];
  g.addColorStop(0, st[0]); g.addColorStop(0.6, st[1]); g.addColorStop(1, st[2]);
  x.fillStyle = g; x.fillRect(0, 0, 2, 256);
  const t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace; return t;
}
scene.background = skyTexture();
window.addEventListener("themechange", () => { if (scene.background) scene.background.dispose(); scene.background = skyTexture(); });
const camera = new THREE.PerspectiveCamera(45, 1, 1, 50000);
camera.up.set(0, 0, 1);
const controls = new OrbitControls(camera, renderer.domElement);
bindViewKeys(camera, controls);
controls.enableDamping = true;
scene.add(new THREE.HemisphereLight(0xcfeaff, 0x7a5a32, 1.5));
const sun = new THREE.DirectionalLight(0xfff1d6, 2.4);
sun.castShadow = true; sun.shadow.mapSize.set(2048, 2048); sun.shadow.bias = -0.0005; sun.shadow.normalBias = 1;
scene.add(sun, sun.target);
function placeSun(cx, cy, cz, span) { // warm afternoon sun, shadow box covering the model
  sun.position.set(cx - span * 0.6, cy - span * 0.45, cz + span * 0.9); sun.target.position.set(cx, cy, cz);
  const sc = sun.shadow.camera, h = span * 0.75;
  sc.left = -h; sc.right = h; sc.top = h; sc.bottom = -h; sc.near = 1; sc.far = span * 4; sc.updateProjectionMatrix();
}

function resize() {
  const w = view.clientWidth, h = view.clientHeight;
  renderer.setSize(w, h); camera.aspect = w / h; camera.updateProjectionMatrix();
}
window.addEventListener("resize", resize);

// ------------------------------------------------------------------------------------------ terrain
function buildTerrain() {
  const { nx, ny, cell, x0, y0 } = INIT.grid;
  const pos = new Float32Array(nx * ny * 3), col = new Float32Array(nx * ny * 3);
  const idx = [];
  for (let j = 0; j < ny; j++) for (let i = 0; i < nx; i++) {
    const k = j * nx + i;
    pos[3 * k] = x0 + i * cell; pos[3 * k + 1] = y0 + j * cell;
    pos[3 * k + 2] = (INIT.topo[k] ?? zRef) - zRef;
  }
  for (let j = 0; j < ny - 1; j++) for (let i = 0; i < nx - 1; i++) {
    const a = j * nx + i, b = a + 1, c = a + nx + 1, d = a + nx;
    if (INIT.topo[a] === null || INIT.topo[b] === null || INIT.topo[c] === null || INIT.topo[d] === null) continue;
    idx.push(a, b, c, a, c, d);
  }
  const g = new THREE.BufferGeometry();
  g.setAttribute("position", new THREE.BufferAttribute(pos, 3));
  g.setAttribute("color", new THREE.BufferAttribute(col, 3));
  g.setIndex(idx); coarseIndex = idx;
  const zs = INIT.topo.filter((v) => v !== null); ZMIN = Math.min(...zs); ZMAX = Math.max(...zs);
  terrain = new THREE.Mesh(g, new THREE.MeshStandardMaterial({ vertexColors: true, side: THREE.DoubleSide,
    roughness: 0.95, metalness: 0 }));
  terrain.castShadow = true; terrain.receiveShadow = true;
  scene.add(terrain);
  paintTerrain(INIT.topo, null);
}

function cellColour(zz, tz, cd, i, j) {
  if (!cd) { // grass, lighter on high ground, soft lawn patches
    const t = Math.min(1, Math.max(0, (tz - ZMIN) / (ZMAX - ZMIN + 1e-6)));
    const p = 0.5 + 0.25 * Math.sin(i * 0.21) * Math.cos(j * 0.17) + 0.25 * Math.sin((i + j) * 0.07);
    return mix(mix(PAL.grassLo, PAL.grassHi, t), PAL.grassHi, 0.25 * p);
  }
  if (cd === 1) return PAL.floor;
  if (cd === 5) return PAL.road;
  // sand benches in alternating bands, tinted by wall status
  const b = Math.floor((zz - design.floor_rl + 1e-6) / Math.max(1, design.bench_height));
  return mix(b % 2 ? PAL.soilA : PAL.soilB, PAL.status[cd], cd === 2 ? 0.35 : 0.6);
}

function paintTerrain(z, code) {
  const g = terrain.geometry, pos = g.attributes.position.array, col = g.attributes.color.array;
  const { nx } = INIT.grid;
  for (let k = 0; k < z.length; k++) {
    const zz = z[k] ?? INIT.topo[k] ?? zRef;
    pos[3 * k + 2] = zz - zRef;
    const i = k % nx, j = (k - i) / nx;
    col.set(cellColour(zz, INIT.topo[k] ?? ZMIN, code ? code[k] : 0, i, j), 3 * k);
  }
  g.attributes.position.needsUpdate = true; g.attributes.color.needsUpdate = true;
  // normals from the WHOLE ground: with the fine-window hole still cut out, points in it would get no normal
  // and draw black once the hole shrinks (smaller pit after a bigger one)
  if (coarseIndex) g.setIndex(coarseIndex);
  g.computeVertexNormals();
}

// Fine pit window (full model resolution): benches, berms and the ramp show; the coarse ground under it is hidden.
function paintDetail(d) {
  if (detailMesh) { scene.remove(detailMesh); detailMesh.geometry.dispose(); detailMesh = null; }
  terrain.geometry.setIndex(coarseIndex);
  if (!d) return;
  const { nx, ny, cell, x0, y0 } = d, n = nx * ny;
  const pos = new Float32Array(n * 3), col = new Float32Array(n * 3), idx = [];
  const gx0 = x0 / cell, gy0 = y0 / cell;
  for (let j = 0; j < ny; j++) for (let i = 0; i < nx; i++) {
    const k = j * nx + i, zz = d.z[k] ?? zRef;
    pos[3 * k] = x0 + i * cell; pos[3 * k + 1] = y0 + j * cell; pos[3 * k + 2] = zz - zRef;
    col.set(cellColour(zz, zz, d.code[k], Math.round(gx0 + i), Math.round(gy0 + j)), 3 * k);
  }
  for (let j = 0; j < ny - 1; j++) for (let i = 0; i < nx - 1; i++) {
    const a = j * nx + i, b = a + 1, c = a + nx + 1, e = a + nx;
    if (d.z[a] === null || d.z[b] === null || d.z[c] === null || d.z[e] === null) continue;
    idx.push(a, b, c, a, c, e);
  }
  const g = new THREE.BufferGeometry();
  g.setAttribute("position", new THREE.BufferAttribute(pos, 3));
  g.setAttribute("color", new THREE.BufferAttribute(col, 3));
  g.setIndex(idx); g.computeVertexNormals();
  detailMesh = new THREE.Mesh(g, new THREE.MeshStandardMaterial({ vertexColors: true, side: THREE.DoubleSide,
    roughness: 0.95, metalness: 0, polygonOffset: true, polygonOffsetFactor: -1, polygonOffsetUnits: -1 }));
  detailMesh.castShadow = true; detailMesh.receiveShadow = true;
  scene.add(detailMesh);
  // hide coarse quads that lie wholly inside the fine window
  const G = INIT.grid, xa = x0, xb = x0 + (nx - 1) * cell, ya = y0, yb = y0 + (ny - 1) * cell, keep = [];
  const inside = (q) => { const i = q % G.nx, j = (q - i) / G.nx, x = G.x0 + i * G.cell, y = G.y0 + j * G.cell;
    return x >= xa && x <= xb && y >= ya && y <= yb; };
  for (let t = 0; t < coarseIndex.length; t += 3) {
    const a = coarseIndex[t], b = coarseIndex[t + 1], c = coarseIndex[t + 2];
    if (!(inside(a) && inside(b) && inside(c))) keep.push(a, b, c);
  }
  terrain.geometry.setIndex(keep);
}

// ------------------------------------------------------------------------------------------ ore blocks
function gradeColor(t) { // 0..1 -> purple-blue-green-yellow
  const s = [[0.27, 0.0, 0.33], [0.23, 0.32, 0.55], [0.13, 0.57, 0.55], [0.37, 0.79, 0.38], [0.99, 0.91, 0.14]];
  const f = Math.min(0.999, Math.max(0, t)) * (s.length - 1), i = Math.floor(f), r = f - i;
  return s[i].map((v, k) => v + (s[i + 1][k] - v) * r);
}
function buildOre() {
  if (INIT.ore.x.length) { oreLayer = createOreLayer(scene, INIT.ore, zRef, gradeColor, { visible: false, opacity: 1 }); oreLayer.addControls($("oreMode")); }
}

// ------------------------------------------------------------------------------------------ handles
const ox = () => INIT.origin[0], oy = () => INIT.origin[1];
const handleMat = new THREE.MeshStandardMaterial({ color: 0xffffff, emissive: 0x555555, roughness: 0.4 });
const midMat = new THREE.MeshStandardMaterial({ color: 0xb8c4d6, roughness: 0.5 });
const rlMat = new THREE.MeshStandardMaterial({ color: 0x2f8cff, emissive: 0x0d2a5a, roughness: 0.35 });

function floorZ() { return design.floor_rl - zRef + 1.5; }
function handleSize() { return Math.max(4, INIT.grid.cell * 1.3); }

function rebuildHandles() {
  [...handles, ...mids].forEach((h) => scene.remove(h));
  handles = []; mids = [];
  const r = handleSize();
  design.floor.forEach((p, i) => {
    const h = new THREE.Mesh(new THREE.SphereGeometry(r, 16, 12), handleMat); h.castShadow = true;
    h.position.set(p[0] - ox(), p[1] - oy(), floorZ()); h.userData = { kind: "vertex", i };
    scene.add(h); handles.push(h);
    const q = design.floor[(i + 1) % design.floor.length];
    const m = new THREE.Mesh(new THREE.SphereGeometry(r * 0.55, 12, 8), midMat);
    m.position.set((p[0] + q[0]) / 2 - ox(), (p[1] + q[1]) / 2 - oy(), floorZ()); m.userData = { kind: "mid", i };
    scene.add(m); mids.push(m);
  });
  if (!rlHandle) {
    rlHandle = new THREE.Mesh(new THREE.ConeGeometry(r * 1.4, r * 4, 20), rlMat); rlHandle.castShadow = true;
    rlHandle.rotation.x = Math.PI / 2; rlHandle.userData = { kind: "rl" }; scene.add(rlHandle);
  }
  const c = centroid();
  rlHandle.position.set(c[0] - ox(), c[1] - oy(), floorZ() + r * 3);
  if (design.ramp_width > 0) {           // where the spiral road reaches the floor
    const q = rampStart();
    const h = new THREE.Mesh(new THREE.SphereGeometry(r * 1.2, 16, 12), rampMat); h.castShadow = true;
    h.position.set(q[0] - ox(), q[1] - oy(), floorZ() + r * 0.6); h.userData = { kind: "rampstart" };
    scene.add(h); handles.push(h);
  }
  if (floorLine) scene.remove(floorLine);
  const pts = design.floor.map((p) => new THREE.Vector3(p[0] - ox(), p[1] - oy(), floorZ()));
  floorLine = new THREE.LineLoop(new THREE.BufferGeometry().setFromPoints(pts), new THREE.LineBasicMaterial({ color: 0x1e5fbf }));
  scene.add(floorLine);
  if (wallEd) wallEd.redraw();
}
const rampMat = new THREE.MeshStandardMaterial({ color: 0xffd23f, emissive: 0x4a3a00, roughness: 0.35 });
function areaCentroid() { // same centre the engine uses for the ramp azimuth
  const F = design.floor; let A = 0, cx = 0, cy = 0;
  for (let i = 0; i < F.length; i++) { const [x0, y0] = F[i], [x1, y1] = F[(i + 1) % F.length], c = x0 * y1 - x1 * y0; A += c; cx += (x0 + x1) * c; cy += (y0 + y1) * c; }
  return Math.abs(A) < 1e-9 ? centroid() : [cx / (3 * A), cy / (3 * A)];
}
function rampStart() { // floor edge point in the ramp azimuth, seen from the floor centre
  const [cx, cy] = areaCentroid(), a = ((design.ramp_az ?? 180) * Math.PI) / 180, dx = Math.sin(a), dy = Math.cos(a), F = design.floor;
  let best = 0;
  for (let i = 0; i < F.length; i++) {
    const [x0, y0] = F[i], [x1, y1] = F[(i + 1) % F.length], ex = x1 - x0, ey = y1 - y0, den = dx * ey - dy * ex;
    if (Math.abs(den) < 1e-12) continue;
    const t = ((x0 - cx) * ey - (y0 - cy) * ex) / den, s = ((x0 - cx) * dy - (y0 - cy) * dx) / den;
    if (t > 0 && s >= 0 && s <= 1) best = Math.max(best, t);
  }
  return [cx + dx * best, cy + dy * best];
}
function centroid() {
  const n = design.floor.length;
  return [design.floor.reduce((s, p) => s + p[0], 0) / n, design.floor.reduce((s, p) => s + p[1], 0) / n];
}

// ------------------------------------------------------------------------------------------ dragging
const ray = new THREE.Raycaster(), mouse = new THREE.Vector2();
let drag = null, wallEd = null;
function axisParam(p0, u) { // position along the line p0 + t u closest to the mouse ray
  const v = ray.ray.direction, w0 = p0.clone().sub(ray.ray.origin);
  const a = u.dot(u), b = u.dot(v), c = v.dot(v), d = u.dot(w0), e = v.dot(w0), den = a * c - b * b;
  return Math.abs(den) < 1e-9 ? 0 : (b * e - c * d) / den;
}
function tip(text, e) {
  const t = $("dragtip");
  if (!text) { t.style.display = "none"; return; }
  const r = view.getBoundingClientRect();
  t.textContent = text; t.style.display = "block";
  t.style.left = `${e.clientX - r.left + 16}px`; t.style.top = `${e.clientY - r.top + 14}px`;
}
window.addEventListener("keydown", (e) => { if (e.key === "Escape" && wallEd) wallEd.clear(); });
function setMouse(e) {
  const r = renderer.domElement.getBoundingClientRect();
  mouse.set(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1);
  ray.setFromCamera(mouse, camera);
}
renderer.domElement.addEventListener("contextmenu", (e) => e.preventDefault());
let wallDown = null, wallTimer = null;
renderer.domElement.addEventListener("dblclick", () => clearTimeout(wallTimer));
renderer.domElement.addEventListener("pointerdown", (e) => {
  if (drawPit) return;                     // drawing a new pit: clicks add corners (see below)
  setMouse(e);
  wallDown = null;
  const wh = wallEd && e.button === 0 ? ray.intersectObjects(wallEd.handles())[0] : null;
  if (wh) { wallEd.start(e, wh.point.clone()); controls.enabled = false; renderer.domElement.setPointerCapture(e.pointerId); return; }
  const hit = ray.intersectObjects([...handles, ...mids, rlHandle, ...landHandles.filter((h) => h.isMesh)])[0];
  if (!hit) {          // maybe a click on a wall (or its marker): decided on pointer-up if the mouse did not move
    if (e.button === 0 && wallEd) {
      const lab = ray.intersectObjects(labels)[0];
      let w = lab ? lab.object.userData.wall : -1;
      if (w < 0) { const g = ray.intersectObjects([detailMesh, terrain].filter(Boolean))[0]; if (g) w = wallEd.wallAt(g.point); }
      wallDown = { x: e.clientX, y: e.clientY, w };
    }
    return;
  }
  if (hist) hist.record();                 // one undo step per drag, corner insert or delete
  const u = hit.object.userData;
  if (u.land) {                            // a dump / stockpile handle
    drag = landPointer(e, u);
    if (drag) { controls.enabled = false; renderer.domElement.setPointerCapture(e.pointerId); }
    return;
  }
  if (e.button === 2 && u.kind === "vertex") {
    if (design.floor.length > 3) { design.floor.splice(u.i, 1); rebuildHandles(); requestEval(); }
    return;
  }
  if (u.kind === "mid") {
    const p = design.floor[u.i], q = design.floor[(u.i + 1) % design.floor.length];
    design.floor.splice(u.i + 1, 0, [(p[0] + q[0]) / 2, (p[1] + q[1]) / 2]);
    rebuildHandles(); requestEval();
    drag = { kind: "vertex", i: u.i + 1, plane: new THREE.Plane(new THREE.Vector3(0, 0, 1), -floorZ()) };
  } else if (u.kind === "vertex") {
    drag = { kind: "vertex", i: u.i, plane: new THREE.Plane(new THREE.Vector3(0, 0, 1), -floorZ()) };
  } else if (u.kind === "rampstart") {
    drag = { kind: "rampstart", plane: new THREE.Plane(new THREE.Vector3(0, 0, 1), -floorZ()) };
  } else if (u.kind === "rl") {
    const n = new THREE.Vector3().subVectors(camera.position, rlHandle.position); n.z = 0; n.normalize();
    drag = { kind: "rl", plane: new THREE.Plane().setFromNormalAndCoplanarPoint(n, rlHandle.position),
             z0: design.floor_rl, start: null };
  }
  controls.enabled = false;
  renderer.domElement.setPointerCapture(e.pointerId);
});
renderer.domElement.addEventListener("pointermove", (e) => {
  if (wallEd && wallEd.dragging()) { setMouse(e); wallEd.move(e); return; }
  if (!drag) return;
  setMouse(e);
  const p = new THREE.Vector3();
  if (!ray.ray.intersectPlane(drag.plane, p)) return;
  if (drag.kind.startsWith("land")) { landMove(p, e); return; }
  if (drag.kind === "vertex") {
    design.floor[drag.i] = [p.x + ox(), p.y + oy()];
  } else if (drag.kind === "rampstart") {
    const [cx, cy] = areaCentroid();
    design.ramp_az = Math.round(((Math.atan2(p.x + ox() - cx, p.y + oy() - cy) * 180) / Math.PI + 360) % 360);
    tip(`Road reaches the floor at azimuth ${design.ramp_az}°`, e);
  } else {
    if (drag.start === null) drag.start = p.z;
    design.floor_rl = Math.round((drag.z0 + (p.z - drag.start)) * 2) / 2;
    syncInputs();
  }
  rebuildHandles(); requestEval();
});
renderer.domElement.addEventListener("pointerup", (e) => {
  if (wallEd && wallEd.end()) { controls.enabled = true; renderer.domElement.releasePointerCapture(e.pointerId); requestEval(); return; }
  if (wallDown && Math.hypot(e.clientX - wallDown.x, e.clientY - wallDown.y) < 5) {
    const w = wallDown.w;            // wait a moment: a double-click re-centres the view and must not pick
    clearTimeout(wallTimer);
    wallTimer = setTimeout(() => { if (w >= 0) wallEd.select(w); else wallEd.clear(); }, 280);
  }
  wallDown = null;
  tip(null);
  if (!drag) return;
  const wasLand = drag.kind.startsWith("land");
  drag = null; controls.enabled = true; if (!wasLand) requestEval();
  renderer.domElement.releasePointerCapture(e.pointerId);
});

// ------------------------------------------------------------------------------------------ inputs
const DESIGN_KEYS = ["floor_rl", "bench_height", "batter", "berm", "ramp_width", "ramp_grade"];
const PLAN_KEYS = ["commodity_price", "commodity_recovery", "mining_cost_ore", "mining_cost_waste", "processing_cost", "ga_cost",
  "royalty", "other_cost_ore", "fixed_cost"];
function bind(key, obj) {
  const s = $(key), n = $(key + "_n");
  const set = (v) => { if (hist) hist.record("in:" + key); obj()[key] = parseFloat(v); syncInputs(); if (key === "floor_rl" || key === "ramp_width") rebuildHandles(); requestEval(); };
  s.addEventListener("input", () => set(s.value));
  n.addEventListener("change", () => set(n.value));
}
$("ramp_dir_sel").addEventListener("change", () => {
  if (hist) hist.record(); design.ramp_dir = parseFloat($("ramp_dir_sel").value); requestEval();
});
function syncInputs() {
  for (const k of DESIGN_KEYS) { $(k).value = design[k]; $(k + "_n").value = design[k]; }
  $("ramp_dir_sel").value = String((design.ramp_dir ?? 1) < 0 ? -1 : 1);
  for (const k of PLAN_KEYS) { $(k).value = plan[k]; $(k + "_n").value = plan[k]; }
}

// ------------------------------------------------------------------------------------------ evaluate
function requestEval() {
  if (inFlight) { pending = true; return; }
  inFlight = true; pending = false; $("busy").textContent = "calculating...";
  fetch("/api/evaluate", { method: "POST", body: JSON.stringify({ design, plan, pits, sel }) })
    .then((r) => r.json()).then((res) => {
      if (res.error) { $("msg").textContent = res.error; return; }
      $("msg").textContent = ""; lastResult = res; show(res); if (lands.length) requestLands();
    }).catch((e) => { $("msg").textContent = String(e); })
    .finally(() => { inFlight = false; $("busy").textContent = ""; if (pending) requestEval(); });
}

const cur = () => INIT.plan.currency || "";
function money(v) { if (v === null) return "-"; const a = Math.abs(v);
  return (v < 0 ? "-" : "") + (a >= 1e9 ? (a / 1e9).toFixed(2) + " B" : a >= 1e6 ? (a / 1e6).toFixed(1) + " M" : a >= 1e3 ? (a / 1e3).toFixed(0) + " k" : a.toFixed(0)); }
function tonnes(v) { return v === null ? "-" : v >= 1e6 ? (v / 1e6).toFixed(2) + " Mt" : (v / 1e3).toFixed(0) + " kt"; }
const chip = (s) => `<span class="chip ${s}">${s}</span>`;
const fx = (v, d = 1) => (v === null || v === undefined ? "-" : Number(v).toFixed(d));

function makeLabel(text, status) {
  // diamond marker floating over the crest, shaded like a gem
  const c = document.createElement("canvas"); c.width = 96; c.height = 128;
  const x = c.getContext("2d");
  const [lite, base, dark] = { green: ["#9dff8a", "#38d14f", "#1d8a2e"], yellow: ["#fff3a0", "#ffc93c", "#c98a00"],
                               red: ["#ffb0a6", "#ff5a4a", "#b3261a"] }[status];
  const g = x.createLinearGradient(20, 8, 76, 120); g.addColorStop(0, lite); g.addColorStop(0.45, base); g.addColorStop(1, dark);
  x.beginPath(); x.moveTo(48, 4); x.lineTo(90, 52); x.lineTo(48, 124); x.lineTo(6, 52); x.closePath();
  x.fillStyle = g; x.fill(); x.lineWidth = 4; x.strokeStyle = "rgba(255,255,255,.9)"; x.stroke();
  x.fillStyle = status === "yellow" ? "#3a2a00" : "#fff"; x.font = "bold 40px 'Segoe UI', sans-serif";
  x.textAlign = "center"; x.textBaseline = "middle"; x.fillText(text, 48, 56);
  const sp = new THREE.Sprite(new THREE.SpriteMaterial({ map: new THREE.CanvasTexture(c), depthTest: false }));
  sp.material.map.colorSpace = THREE.SRGBColorSpace;
  const s = handleSize() * 3; sp.scale.set(s * 0.75, s, 1); return sp;
}
function showLabels(walls) {
  labels.forEach((l) => scene.remove(l)); labels = [];
  for (const w of walls) {
    if (w.crest_distance_m === null) continue;
    const a = (w.azimuth * Math.PI) / 180, mx = (w.x0 + w.x1) / 2, my = (w.y0 + w.y1) / 2;
    const l = makeLabel(String(w.wall), w.status);
    l.userData.wall = w.wall - 1;
    l.position.set(mx + Math.sin(a) * w.crest_distance_m - ox(), my + Math.cos(a) * w.crest_distance_m - oy(),
                   w.crest_z - zRef + handleSize() * 2);
    scene.add(l); labels.push(l);
  }
}

let lastRes = null;
function show(res) {
  lastRes = res;
  paintTerrain(res.pit, res.code);
  paintDetail(res.detail);
  if (wallEd && wallEd.selected() >= 0 && !wallEd.dragging()) wallEd.redraw();
  showLabels(res.walls);
  const s = res.summary;
  $("smargin").innerHTML = `${chip(s.overall_status)} ${headLabel()} ${cur()} ${money(headValue(s))}`;
  $("sline").textContent = `${tonnes(s.ore_t)} ore @ ${fx(s.grade, 2)} ${s.grade_unit} · strip ${fx(s.strip_ratio, 1)} · `
    + `${s.walls_red} red / ${s.walls_yellow} yellow / ${s.walls_green} green walls`;
  const k = [["Ore", tonnes(s.ore_t)], ["Grade", `${fx(s.grade, 2)} ${s.grade_unit}`],
    ["Metal", `${money(s.metal)} ${s.metal_unit}`], ["Waste", tonnes(s.waste_t)],
    ["Strip ratio", fx(s.strip_ratio, 1)], ["Pit depth", `${fx(s.pit_depth_m, 0)} m`],
    ["Revenue", `${cur()} ${money(s.revenue)}`], ["Royalty", `${cur()} ${money(s.royalty)}`],
    ["Operating cost", `${cur()} ${money(s.total_cost)}`], ["Other ore cost", `${cur()} ${money(s.other_cost)}`],
    ["Fixed opex", `${cur()} ${money(s.fixed_cost)}`],
    ["EBITDA", `${cur()} ${money(s.ebitda)}`], ["EBITDA margin", `${fx(s.ebitda_margin_pct, 0)} %`],
    ["Cost / t ore", `${cur()} ${fx(s.cost_per_t_ore, 1)}`], ["Margin (no EBITDA settings)", `${cur()} ${money(s.margin)}`]];
  showPits(s);
  $("kpis").innerHTML = k.map(([a, b]) => `<div class="kpi"><span>${a}</span><b>${b}</b></div>`).join("");
  $("walls").innerHTML = "<tr><th>Wall</th><th>Az</th><th>IRA</th><th>Overall</th><th>Margin</th><th>Safety</th><th>Prod.</th></tr>"
    + res.walls.map((w) => `<tr class="wallrow" title="${w.safety_reason || "angles and berm within limits"} | domain ${w.domain} | ore ${tonnes(w.ore_t)} waste ${tonnes(w.waste_t)}">`
      + `<td>${w.wall}</td><td>${fx(w.azimuth, 0)}</td><td>${fx(w.ira)}/${fx(w.ira_max, 0)}</td>`
      + `<td>${fx(w.overall)}/${fx(w.overall_max, 0)}</td><td>${money(w.margin)}</td><td>${chip(w.safety)}</td><td>${chip(w.productivity)}</td></tr>`).join("");
  $("floor").innerHTML = res.floor_checks.map((c) => `<tr title="${c.note}"><td>${c.check}</td><td>${c.value}</td><td>${chip(c.status)}</td></tr>`).join("");
  $("benches").innerHTML = "<tr><th>Bench</th><th>RL</th><th>Ore</th><th>Grade</th><th>Strip</th><th>Margin</th></tr>"
    + res.benches.slice().reverse().map((b) => `<tr><td>${b.bench}</td><td>${fx(b.from_rl, 0)}</td><td>${tonnes(b.ore_t)}</td>`
      + `<td>${fx(b.grade, 2)}</td><td>${b.strip_ratio === null ? "-" : fx(b.strip_ratio, 1)}</td><td>${money(b.margin)}</td></tr>`).join("");
}

// ------------------------------------------------------------------------------------------ buttons
$("save").onclick = () => fetch("/api/save", { method: "POST", body: JSON.stringify({ design, plan, pits, sel }) })
  .then((r) => r.json()).then((r) => { $("msg").textContent = r.error || "Saved: " + r.saved.join(" ; "); });
$("reset").onclick = () => { if (hist) hist.record(); pits = structuredClone(initialPits); sel = 0; design = pits[0]; plan = structuredClone(INIT.plan); afterPitChange(); };
$("toggleOre").onclick = () => { if (oreLayer) oreLayer.toggle(); };
$("oreMode").onclick = () => { if (!oreLayer) return; oreLayer.setMode(oreLayer.mode() === "dots" ? "blocks" : "dots");
  $("oreMode").textContent = oreLayer.mode() === "dots" ? "Show as blocks" : "Show as dots"; if (!oreLayer.visible) oreLayer.toggle(); };
$("toggleUG").onclick = () => { ugGroup.visible = !ugGroup.visible; };
$("saveState").onclick = () => saveState({ design, plan, pits, sel, lands });
addLoadButton();
addOpenButton();
(() => {                                  // Draw pit also in the top bar, next to Open / Save
  const bar = $("undobar"); if (!bar || $("drawTop")) return;
  const b = document.createElement("button"); b.id = "drawTop"; b.innerHTML = "&#9998; Draw pit";
  b.title = "Draw a new pit: click the floor corners on the map, double-click or Enter to finish, Esc to cancel";
  b.onclick = () => $("pit_draw").click();
  bar.insertBefore(b, $("undo"));
})();
decorateToolbar();
addReplacePanel().then(() => organisePanel("pit", PANEL_SPEC));
addThemeButton();
headToggle($("smargin"), () => { if (lastRes) show(lastRes); if (IMP) showImported(IMP); });

// ------------------------------------------------------------------------------------------ shared save + underground
function saveState(body) {
  const b = $("saveState"), old = b.innerHTML;
  fetch("/api/state/save", { method: "POST", body: JSON.stringify(body) }).then((r) => r.json()).then((r) => {
    $("msg").textContent = r.error || `Saved into ${r.saved[0]} - kept as version ${r.version} (Load lists all versions)`;
    b.innerHTML = r.error ? "&#9888; Not saved" : "&#10004; Saved"; setTimeout(() => { b.innerHTML = old; }, 1800);
  });
}
const ugGroup = new THREE.Group();
scene.add(ugGroup);
function drawUnderground(u) { // stopes and tunnels from the underground page, see-through
  ugGroup.clear();
  const stoneMat = new THREE.MeshStandardMaterial({ color: 0xb9a58c, roughness: 0.85, side: THREE.DoubleSide });
  const stopeMat = new THREE.MeshStandardMaterial({ color: 0x48d16a, transparent: true, opacity: 0.55, side: THREE.DoubleSide });
  const F = [[0, 1, 2, 3], [4, 5, 6, 7], [0, 1, 5, 4], [3, 2, 6, 7], [0, 3, 7, 4], [1, 2, 6, 5]];
  for (const s of u.stopes) {
    const pos = [];
    for (const q of F) for (const k of [q[0], q[1], q[2], q[0], q[2], q[3]]) { const c = s.corners[k]; pos.push(c[0], c[1], c[2] - zRef); }
    const g = new THREE.BufferGeometry(); g.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3)); g.computeVertexNormals();
    ugGroup.add(new THREE.Mesh(g, stopeMat));
  }
  for (const t of u.tunnels) {
    const v = t.v.slice(); for (let k = 2; k < v.length; k += 3) v[k] -= zRef;
    const g = new THREE.BufferGeometry(); g.setAttribute("position", new THREE.Float32BufferAttribute(v, 3));
    g.setIndex(t.t); g.computeVertexNormals();
    ugGroup.add(new THREE.Mesh(g, stoneMat));
  }
}
$("topView").onclick = () => { const c = centroid(); controls.target.set(c[0] - ox(), c[1] - oy(), floorZ());
  camera.position.set(c[0] - ox(), c[1] - oy() - 1, floorZ() + 1400); };

// ------------------------------------------------------------------------------------------ optimiser
let OPT = null, optSel = null, shellMesh = null;
const OPT_IDS = ["opt_dx", "opt_dy", "opt_dz", "opt_rf0", "opt_rf1", "opt_rfs", "opt_slope"];
function fillOpt(st) {
  [st.cell[0], st.cell[1], st.cell[2], st.rf[0], st.rf[1], st.rf[2], st.slope].forEach((v, i) => { $(OPT_IDS[i]).value = v; });
  if (st.ground) $("opt_ground").value = st.ground;
  $("opt_cap").checked = !!st.cap_iterations; $("opt_maxit").value = st.max_iterations ?? 10000; capUi();
}
function readOpt() {
  const v = OPT_IDS.map((id) => parseFloat($(id).value));
  return { cell: v.slice(0, 3), rf: v.slice(3, 6), slope: v[6],
           ground: $("opt_ground").value || "optimise", cap_iterations: $("opt_cap").checked, max_iterations: Math.max(1, Math.round(parseFloat($("opt_maxit").value) || 10000)) };
}
let OPT_INFO = null;  // extent, bench, block size and limits from the server
function cellEstimate(c) {
  const e = OPT_INFO.extent, z0 = Math.floor(e.zmin / c[2]) * c[2];
  return Math.ceil((e.xmax - e.xmin) / c[0]) * Math.ceil((e.ymax - e.ymin) / c[1]) * Math.ceil((e.zmax - z0) / c[2]);
}
function updateCellUi() {
  if (!OPT_INFO) return;
  const c = readOpt().cell, L = OPT_INFO.limits, n = optCount() || 1;
  const pick = (v) => (v === "bench" ? OPT_INFO.bench : v === "block" ? OPT_INFO.block : parseFloat(v));
  document.querySelectorAll(".cellbtns button").forEach((b) => {
    const isXY = b.dataset.xy !== undefined, v = pick(isXY ? b.dataset.xy : b.dataset.z);
    b.classList.toggle("on", isXY ? (c[0] === v && c[1] === v) : c[2] === v);
    const test = isXY ? [v, v, c[2]] : [c[0], c[1], v];
    b.classList.toggle("big", cellEstimate(test) > L.max_cells);
    b.title = `${fx(cellEstimate(test) / 1e6, 2)} million cells with this ${isXY ? "plan size" : "height"}`;
  });
  if (c.some((v) => !(v >= 1))) { $("opt_est").className = "hint warn"; $("opt_est").textContent = "Cell sizes must be at least 1 m."; $("opt_run").disabled = true; return; }
  const cells = cellEstimate(c), gb = (cells * L.bytes_per_cell) / 1e9, sec = cells * L.seconds_per_cell;
  const tooBig = cells > L.max_cells;
  $("opt_est").className = "hint " + (tooBig ? "warn" : "ok");
  $("opt_est").textContent = tooBig
    ? `${fx(cells / 1e6, 1)} million cells - too big for this computer (limit ${fx(L.max_cells / 1e6, 0)} million, would need ~${fx(gb, 0)} GB). Use larger cells.`
    : `${cells >= 1e6 ? fx(cells / 1e6, 2) + " million" : Math.round(cells / 1e3) + " k"} cells · ~${fx(gb, 1)} GB · up to ~${fx(Math.max(1, sec), 0)} s per shell, ${n} shells`
      + (OPT_INFO.block && Math.min(c[0], c[1]) < OPT_INFO.block ? ` · finer than the ${OPT_INFO.block} m model blocks (no extra grade detail)` : "");
  $("opt_run").disabled = tooBig;
}
document.querySelectorAll(".cellbtns button").forEach((b) => {
  b.onclick = () => {
    const v = (x) => (x === "bench" ? OPT_INFO.bench : x === "block" ? OPT_INFO.block : parseFloat(x));
    if (b.dataset.xy !== undefined) { $("opt_dx").value = v(b.dataset.xy); $("opt_dy").value = v(b.dataset.xy); }
    else $("opt_dz").value = v(b.dataset.z);
    updateCellUi();
  };
});
["opt_dx", "opt_dy", "opt_dz", "opt_rf0", "opt_rf1", "opt_rfs"].forEach((id) => $(id).addEventListener("input", updateCellUi));
function capUi() {
  $("opt_maxit").disabled = !$("opt_cap").checked;
  $("opt_capnote").textContent = $("opt_cap").checked ? "max" : "off: exact";
}
$("opt_cap").addEventListener("change", capUi);
function optCount() { const [a, b, s] = readOpt().rf; return s > 0 && b >= a ? Math.floor((b - a) / s + 1e-6) + 1 : 0; }

function showShell(n) {
  if (shellMesh) { scene.remove(shellMesh); shellMesh.children.forEach((c) => c.geometry.dispose()); shellMesh = null; }
  if (n === null || !OPT) return;
  shellMesh = surfaceMesh(OPT.shells[n], 0x2f8cff, 0x0b3d91);
  scene.add(shellMesh);
  $("opt_show").textContent = "Hide shell";
}
// a pit surface sent as {idx, z} on the display grid, drawn through the ground: see-through fill + crest outline
function surfaceMesh(sh, color, lineColor, solid = false) {
  const { nx, ny, cell, x0, y0 } = INIT.grid;
  const zs = new Map(sh.idx.map((k, i) => [k, sh.z[i]]));
  const pos = new Float32Array(nx * ny * 3), idx = [];
  for (let j = 0; j < ny; j++) for (let i = 0; i < nx; i++) {
    const k = j * nx + i;
    pos[3 * k] = x0 + i * cell; pos[3 * k + 1] = y0 + j * cell;
    pos[3 * k + 2] = (zs.has(k) ? zs.get(k) : (INIT.topo[k] ?? zRef)) - zRef + 0.5;
  }
  for (let j = 0; j < ny - 1; j++) for (let i = 0; i < nx - 1; i++) {
    const a = j * nx + i, b = a + 1, c = a + nx + 1, d = a + nx;
    if (zs.has(a) || zs.has(b) || zs.has(c) || zs.has(d)) idx.push(a, b, c, a, c, d);
  }
  const g = new THREE.BufferGeometry();
  g.setAttribute("position", new THREE.BufferAttribute(pos, 3)); g.setIndex(idx); g.computeVertexNormals();
  const grp = new THREE.Group();
  grp.add(new THREE.Mesh(g, new THREE.MeshStandardMaterial(solid
    ? { color, side: THREE.DoubleSide, roughness: 0.9, polygonOffset: true, polygonOffsetFactor: -2 }
    : { color, transparent: true, opacity: 0.4, depthTest: false, depthWrite: false, side: THREE.DoubleSide, roughness: 0.6 })));
  if (solid) { grp.children[0].castShadow = true; grp.children[0].receiveShadow = true; }
  const crest = [];
  for (const k of sh.idx) {
    const i = k % nx, j = (k - i) / nx;
    const z = (INIT.topo[k] ?? zRef) - zRef + 1, x = x0 + i * cell, y = y0 + j * cell, h = cell / 2;
    if (i + 1 < nx && !zs.has(k + 1)) crest.push(x + h, y - h, z, x + h, y + h, z);
    if (i > 0 && !zs.has(k - 1)) crest.push(x - h, y - h, z, x - h, y + h, z);
    if (j + 1 < ny && !zs.has(k + nx)) crest.push(x - h, y + h, z, x + h, y + h, z);
    if (j > 0 && !zs.has(k - nx)) crest.push(x - h, y - h, z, x + h, y - h, z);
  }
  const lg = new THREE.BufferGeometry(); lg.setAttribute("position", new THREE.BufferAttribute(new Float32Array(crest), 3));
  grp.add(new THREE.LineSegments(lg, new THREE.LineBasicMaterial({ color: lineColor, depthTest: solid })));
  if (!solid) { grp.renderOrder = 10; grp.children.forEach((c) => { c.renderOrder = 10; }); }
  return grp;
}
let designMesh = null, DES = null;
function clearDesign(keepData) {
  if (designMesh) { scene.remove(designMesh); designMesh.children.forEach((c) => c.geometry.dispose()); designMesh = null; }
  if (!keepData) { DES = null; $("opt_des").textContent = ""; $("opt_desbtns").style.display = "none"; }
  $("opt_desshow").textContent = "Show design";
}
function showDesign(r) {
  clearDesign(true);
  DES = r;
  designMesh = surfaceMesh(r, 0xff8a1f, 0xb34700);
  scene.add(designMesh);
  $("opt_desshow").textContent = "Hide design";
  const d = r.design, s = r.shell_totals, el = INIT.ore.unit, pc = (a, b) => (b ? `${a >= b ? "+" : ""}${fx(100 * (a - b) / b, 0)}%` : "");
  $("opt_des").innerHTML = `<b style="color:#b34700">&#9632; Design from shell ${r.shell} (RF ${fx(r.rf, 2)})</b>: ${r.info.pits} pit(s), ${r.info.benches} benches, `
    + `road ${fx(r.info.road_m / 1000, 1)} km, inter-ramp ${fx(r.info.inter_ramp_deg, 1)}&deg; (${r.seconds} s)<br>`
    + `Ore ${tonnes(d.ore_t)} @ ${fx(d.grade, 2)} ${el} (${pc(d.ore_t, s.ore_t)} vs shell) · waste ${tonnes(d.waste_t)} (${pc(d.waste_t, s.waste_t)}) · `
    + `margin ${cur()} ${money(d.margin)} (shell ${money(s.margin)})`;
  $("opt_desbtns").style.display = "";
}
// ------------------------------------------------------------------------- existing pit from a file
let impMesh = null, IMP = null;
function clearImported(keepData) {
  if (impMesh) { scene.remove(impMesh); impMesh.children.forEach((c) => c.geometry.dispose()); impMesh = null; }
  if (!keepData) { IMP = null; $("imp_msg").textContent = ""; $("imp_btns").style.display = "none"; }
  $("imp_show").textContent = "Show pit";
}
function showImported(r) {
  clearImported(true);
  IMP = r;
  impMesh = surfaceMesh(r, 0xa040ff, 0x5a1a99);
  scene.add(impMesh);
  $("imp_show").textContent = "Hide pit";
  const t = r.totals, i = r.info, el = INIT.ore.unit;
  $("imp_msg").innerHTML = `<b style="color:#5a1a99">&#9632; ${i.name}</b> (${i.source}): ${fx(i.area_ha, 1)} ha, floor ${fx(i.floor_rl, 0)} m RL<br>`
    + `Ore ${tonnes(t.ore_t)} @ ${fx(t.grade, 2)} ${el} · waste ${tonnes(t.waste_t)} · strip ${fx(t.strip_ratio, 1)} · `
    + `${headLabel()} ${cur()} ${money(headValue(t))}`;
  $("imp_btns").style.display = "";
}
$("imp_file").onchange = async (e) => {
  const f = e.target.files[0]; if (!f) return;
  $("imp_msg").textContent = `Reading ${f.name}...`;
  try {
    const up = await uploadFile("surface", f);
    if (!up) return;
    const r = await fetch("/api/import-surface", { method: "POST", body: JSON.stringify({ file: up.file, label: f.name, plan }) }).then((x) => x.json());
    if (r.error) { clearImported(false); $("imp_msg").textContent = r.error; } else showImported(r);
  } catch (err) { $("imp_msg").textContent = String(err); }
  e.target.value = "";
};
$("imp_show").onclick = () => { if (impMesh) clearImported(true); else if (IMP) showImported(IMP); };
$("imp_clear").onclick = () => clearImported(false);

let clsCloud = null;
function clearClasses() { if (clsCloud) { scene.remove(clsCloud); clsCloud.geometry.dispose(); clsCloud = null; } $("opt_cls").textContent = ""; $("opt_blocks").textContent = "Ore / waste blocks"; }
function showClasses(r) {
  clearClasses();
  const n = r.x.length, pos = new Float32Array(n * 3), col = new Float32Array(n * 3);
  const ore = new THREE.Color(0xffb300), waste = new THREE.Color(0x8a8f98);
  for (let i = 0; i < n; i++) {
    pos[3 * i] = r.x[i]; pos[3 * i + 1] = r.y[i]; pos[3 * i + 2] = r.z[i] - zRef;
    const c = r.c[i] === 1 ? ore : waste; col[3 * i] = c.r; col[3 * i + 1] = c.g; col[3 * i + 2] = c.b;
  }
  const g = new THREE.BufferGeometry();
  g.setAttribute("position", new THREE.BufferAttribute(pos, 3)); g.setAttribute("color", new THREE.BufferAttribute(col, 3));
  clsCloud = new THREE.Points(g, new THREE.PointsMaterial({ size: r.size * 1.1, vertexColors: true, depthTest: false }));
  clsCloud.renderOrder = 11; scene.add(clsCloud);
  const t = r.tonnes, kt = (k) => tonnes(t[k] || 0);
  $("opt_cls").innerHTML = `Shell ${r.shell} (RF ${fx(r.rf, 2)}) blocks: <b style="color:#c98a00">&#9632; ORE ${(r.counts.ORE || 0).toLocaleString()} (${kt("ORE")})</b> · `
    + `<b style="color:#6b717a">&#9632; WASTE ${(r.counts.WASTE || 0).toLocaleString()} (${kt("WASTE")})</b> · OUT ${(r.counts.OUT || 0).toLocaleString()} (${kt("OUT")}) · MINED ${(r.counts.MINED || 0).toLocaleString()}`
    + `<br>Model tonnes before dilution; waste rock outside the ore model is not a block.`;
  $("opt_blocks").textContent = "Hide ore / waste";
}
function selectShell(n) {
  if (optSel !== n) { clearClasses(); clearDesign(); }
  optSel = n;
  document.querySelectorAll("#opt_table tr.optrow").forEach((tr) => tr.classList.toggle("sel", +tr.dataset.n === n));
  showShell(n);
}
function showOpt(res) {
  clearClasses(); optSel = null;
  OPT = res;
  const unit = INIT.ore.unit, el = INIT.ore.element;
  $("opt_table").innerHTML = `<tr><th>#</th><th>RF</th><th>Ore</th><th>${unit}</th><th>Strip</th><th>Value*</th><th title="solver iterations (augmenting paths)">Iter.</th></tr>`
    + res.table.map((r, n) => `<tr class="optrow" data-n="${n}" title="price ${fx(r.price, 0)} · waste ${tonnes(r.waste_t)} · value at its own price ${cur()} ${money(r.value_at_rf)}">`
      + `<td>${r.shell}${r.columns_beyond_topo > 0 ? ` <span title="${r.columns_beyond_topo} columns past the topography edge">&#9888;</span>` : ""}`
      + `${res.shells[n] && res.shells[n].cut ? ` <span style="color:#c98a00" title="cut at the edge of the pit-design topography: the view and a pit from this shell stop there">&#9986;</span>` : ""}</td><td>${fx(r.rf, 2)}</td><td>${tonnes(r.ore_t)}</td><td>${fx(r["grade_" + el], 2)}</td>`
      + `<td>${fx(r.strip_ratio, 1)}</td><td class="${n === res.best ? "best" : ""}">${money(r.value_base_price)}${n === res.best ? " &#9733;" : ""}</td>`
      + (r.finished ? `<td title="solved to the exact optimum">${r.iterations.toLocaleString()}</td>`
                    : `<td class="capped" title="stopped by the cap - up to ${cur()} ${money(r.gap_at_rf)} below the best pit at this RF">&#9208; ${r.iterations.toLocaleString()}</td>`)
      + "</tr>").join("");
  document.querySelectorAll("#opt_table tr.optrow").forEach((tr) => { tr.onclick = () => selectShell(+tr.dataset.n); });
  const capped = res.table.filter((r) => !r.finished).length;
  const beyond = res.table.filter((r) => r.columns_beyond_topo > 0).length;
  const cut = res.shells.filter((s) => s.cut).length;
  $("opt_info").innerHTML = `${res.table.length} shells in ${res.seconds} s · grid ${res.grid} · ground ${res.ground.cell} m (${res.ground.key === "optimise" ? "whole area" : "pit area"}).<br>`
    + (beyond ? `<b style="color:#c0392b">&#9888; ${beyond} shell(s) reach past the topography - edge elevation was carried on there; use the whole-area ground.</b><br>` : "")
    + (cut ? `<b style="color:#c98a00">&#9986; ${cut} shell(s) go past the edge of the pit-design topography and are drawn cut there; a pit designed from them is cut too.</b><br>` : "")
    + (capped ? `<b style="color:#c98a00">&#9208; ${capped} shell(s) stopped by the iteration cap - not the best pit; turn the cap off or raise it.</b><br>` : "")
    + `*Value = undiscounted cash at the base price above; &#9733; = best. Click a row to see the shell (blue).`;
  $("opt_btns").style.display = "";
  selectShell(res.best);
}

$("opt_run").onclick = () => {
  const n = optCount();
  if (!n) { $("opt_info").textContent = "Revenue factors: 'to' must be >= 'from' and step > 0."; return; }
  $("opt_run").disabled = true; $("opt_run").textContent = "Optimising...";
  $("opt_info").textContent = `Running ${n} shells - this can take a minute on a large model.`;
  fetch("/api/optimize/run", { method: "POST", body: JSON.stringify({ settings: readOpt(), plan }) })
    .then((r) => r.json()).then((res) => { if (res.error) $("opt_info").textContent = res.error; else showOpt(res); })
    .catch((e) => { $("opt_info").textContent = String(e); })
    .finally(() => { $("opt_run").disabled = false; $("opt_run").textContent = "Run optimiser"; updateCellUi(); });
};
$("opt_savecfg").onclick = () => fetch("/api/optimize/save-settings", { method: "POST", body: JSON.stringify({ settings: readOpt() }) })
  .then((r) => r.json()).then((r) => { $("opt_info").textContent = r.error || "Settings saved in " + r.saved.join(", "); });
$("opt_export").onclick = () => fetch("/api/optimize/export", { method: "POST", body: "{}" })
  .then((r) => r.json()).then((r) => { $("msg").textContent = r.error || "Saved: " + r.saved.join(" ; "); });
$("opt_blocks").onclick = () => {
  if (clsCloud) { clearClasses(); return; }
  if (optSel === null) return;
  $("opt_cls").textContent = "Classifying blocks...";
  fetch("/api/optimize/classify", { method: "POST", body: JSON.stringify({ shell: optSel }) })
    .then((r) => r.json()).then((r) => { if (r.error) $("opt_cls").textContent = r.error; else showClasses(r); });
};
$("opt_wire").onclick = () => {
  if (optSel === null) return;
  $("msg").textContent = "Writing blocks and shell...";
  fetch("/api/optimize/export-shell", { method: "POST", body: JSON.stringify({ shell: optSel }) })
    .then((r) => r.json()).then((r) => { $("msg").textContent = r.error || "Saved: " + r.saved.join(" ; "); });
};
$("opt_design").onclick = () => {
  if (optSel === null) return;
  $("opt_des").textContent = "Designing benches, berms and roads...";
  fetch("/api/optimize/design", { method: "POST", body: JSON.stringify({ shell: optSel, design }) })
    .then((r) => r.json()).then((r) => { if (r.error) $("opt_des").textContent = r.error; else showDesign(r); })
    .catch((e) => { $("opt_des").textContent = String(e); });
};
$("opt_desshow").onclick = () => { if (designMesh) clearDesign(true); else if (DES) showDesign(DES); };
$("opt_dessave").onclick = () => fetch("/api/optimize/export-design", { method: "POST", body: "{}" })
  .then((r) => r.json()).then((r) => { $("msg").textContent = r.error || "Saved: " + r.saved.join(" ; "); });
$("opt_show").onclick = () => {
  if (shellMesh) { showShell(null); $("opt_show").textContent = "Show shell"; } else if (optSel !== null) showShell(optSel);
};
$("opt_use").onclick = () => {
  if (optSel === null) return;
  fetch("/api/optimize/start", { method: "POST", body: JSON.stringify({ shell: optSel, near: centroid() }) })
    .then((r) => r.json()).then((r) => {
      if (r.error) { $("opt_info").textContent = r.error; return; }
      if (hist) hist.record();
      design.floor = r.floor; design.floor_rl = r.floor_rl;
      syncInputs(); rebuildHandles(); requestEval();
      $("opt_info").textContent = `Floor of shell ${r.shell} (RF ${fx(r.rf, 2)}) loaded: ${r.floor.length} corners at RL ${fx(r.floor_rl, 1)}. `
        + "Walls are now built with the design slopes above - Undo returns to the previous pit.";
    });
};

// ------------------------------------------------------------------------------------------ start
fetch("/api/init").then((r) => r.json()).then((init) => {
  INIT = init;
  pits = structuredClone(init.pits || [init.design]); sel = Math.min(init.sel || 0, pits.length - 1); design = pits[sel];
  initialPits = structuredClone(init.start_pits || [init.start_design || init.design]); initialDesign = initialPits[0];
  plan = structuredClone(init.plan);
  const zs = init.topo.filter((v) => v !== null);
  zRef = zs.reduce((a, b) => a + b, 0) / zs.length;
  $("pname").textContent = init.name;
  $("pinfo").textContent = `${init.grid.nx} x ${init.grid.ny} display cells of ${init.grid.cell} m · ${(init.ore.o || []).filter((v) => v === 1).length} ore + ${(init.ore.o || []).filter((v) => v === 0).length} waste blocks shown`;
  $("price_lbl").textContent = `Price ${init.ore.element} (${cur()}/${init.ore.unit === "g/t" ? "oz" : "t"})`;
  const pr = $("commodity_price"); pr.min = 0; pr.max = Math.round(init.plan.commodity_price * 2.5); pr.step = 1;
  const zmin = Math.min(...zs), zmax = Math.max(...zs), fr = $("floor_rl");
  fr.min = Math.floor(zmin - 600); fr.max = Math.ceil(zmax); fr.step = 0.5;
  DESIGN_KEYS.forEach((k) => bind(k, () => design)); PLAN_KEYS.forEach((k) => bind(k, () => plan));
  syncInputs();
  wallEd = createWallEditor({
    scene, design: () => design, ox, oy, floorZ, handleSize, axisParam, tip, zRef: () => zRef,
    record: () => { if (hist) hist.record(); }, changed: () => { rebuildHandles(); requestEval(); },
    walls: () => (lastResult ? lastResult.walls : []),
  });
  hist = createHistory({
    get: () => ({ pits, sel, plan, lands, lsel }),
    set: (s) => { pits = s.pits; sel = s.sel; design = pits[sel]; plan = s.plan; lands = s.lands; lsel = s.lsel; afterPitChange(); refreshLands(); requestLands(); },
    undoBtn: $("undo"), redoBtn: $("redo"),
  });
  buildTerrain(); buildOre(); rebuildHandles(); resize(); refreshPits();
  lands = structuredClone(init.lands || []); refreshLands(); if (lands.length) requestLands();
  fetch("/api/optimize/settings").then((r) => r.json()).then((o) => {
    OPT_INFO = o;
    $("opt_ground").innerHTML = (o.grounds || []).map((g) => `<option value="${g.key}"${g.available ? "" : " disabled"}>${g.label}</option>`).join("");
    if (o.grounds && !o.grounds.find((g) => g.key === o.settings.ground && g.available)) o.settings.ground = "pit";
    fillOpt(o.settings); updateCellUi();
    $("opt_info").textContent = o.file ? `Settings are read from and saved in ${o.file}.` : "Demo: settings are not saved to a file.";
  });
  const fx_ = design.floor.map((p) => p[0]), fy_ = design.floor.map((p) => p[1]);
  const ext = Math.max(Math.max(...fx_) - Math.min(...fx_), Math.max(...fy_) - Math.min(...fy_));
  const c = centroid(), span = Math.min(init.grid.nx * init.grid.cell, Math.max(400, ext * 3 + (zmax - design.floor_rl) * 3));
  const tz = (floorZ() + (zmax - zRef)) / 2;
  controls.target.set(c[0] - ox(), c[1] - oy(), tz);
  placeSun(c[0] - ox(), c[1] - oy(), tz, init.grid.nx * init.grid.cell);
  camera.position.set(c[0] - ox() - span * 0.3, c[1] - oy() - span * 0.5, zmax - zRef + span * 0.6);
  requestEval();
  fetch("/api/underground").then((r) => r.json()).then((u) => { drawUnderground(u); requestEval(); }).catch(() => {});  // re-check: crown pillar to stopes
});
(function loop() { requestAnimationFrame(loop); controls.update(); renderer.render(scene, camera); })();

// ------------------------------------------------------------------------------------------ several pits
function refreshPits() {
  $("pit_sel").innerHTML = pits.map((p, k) => `<option value="${k}"${k === sel ? " selected" : ""}>${k + 1}. ${p.name || "pit " + (k + 1)}</option>`).join("");
  $("pit_name").value = design.name || "";
  $("pit_count").textContent = pits.length > 1 ? `of ${pits.length}` : "";
  $("pit_remove").disabled = pits.length < 2;
}
function afterPitChange() {
  if (wallEd) wallEd.clear();
  syncInputs(); refreshPits(); rebuildHandles(); requestEval();
}
function selectPit(k) {
  if (k === sel || k < 0 || k >= pits.length) return;
  sel = k; design = pits[sel]; afterPitChange();
}
$("pit_sel").onchange = () => selectPit(parseInt($("pit_sel").value, 10));
$("pit_name").onchange = () => { if (hist) hist.record(); design.name = $("pit_name").value.trim() || `pit ${sel + 1}`; refreshPits(); requestEval(); };
$("pit_remove").onclick = () => {
  if (pits.length < 2) return;
  if (hist) hist.record();
  pits.splice(sel, 1); sel = Math.max(0, sel - 1); design = pits[sel]; afterPitChange();
  $("pit_hint").textContent = "Pit removed - Undo (Ctrl+Z) brings it back; Save writes the change into the project file.";
};
function showPits(s) {
  const rows = s.pits || [];
  if (rows.length < 2) { $("pits_tbl").innerHTML = ""; return; }
  $("pits_tbl").innerHTML = `<tr><th>Pit</th><th>Ore</th><th>Grade</th><th>Waste</th><th>${headLabel()}</th><th></th></tr>`
    + rows.map((r, k) => `<tr class="wallrow" data-k="${k}" style="cursor:pointer${k === sel ? ";font-weight:700" : ""}" title="click to edit this pit">`
      + `<td>${k + 1}. ${r.name}</td><td>${tonnes(r.ore_t)}</td><td>${fx(r.grade, 2)}</td><td>${tonnes(r.waste_t)}</td>`
      + `<td>${money(headMode() === "margin" ? r.margin : r.ebitda)}</td><td>${chip(r.overall_status)}</td></tr>`).join("")
    + `<tr><td colspan="6" class="hint">Each pit on its own; the totals below count ground shared by pits once.</td></tr>`;
  $("pits_tbl").querySelectorAll("tr[data-k]").forEach((tr) => { tr.onclick = () => selectPit(+tr.dataset.k); });
}

// draw a new pit: click floor corners on the ground, double-click or Enter to finish, Esc to cancel
let drawPit = null;
const drawMat = new THREE.LineBasicMaterial({ color: 0xff3b30, depthTest: false });
function drawRedraw() {
  if (drawPit.obj) { scene.remove(drawPit.obj); drawPit.obj.traverse((o) => o.geometry && o.geometry.dispose()); }
  const g = new THREE.Group(), r = handleSize() * 0.6;
  const P = drawPit.pts.map(([x, y, z]) => new THREE.Vector3(x - ox(), y - oy(), z - zRef + 2));
  if (P.length > 1) g.add(new THREE.Line(new THREE.BufferGeometry().setFromPoints(P.length > 2 ? [...P, P[0]] : P), drawMat));
  for (const v of P) {
    const m = new THREE.Mesh(new THREE.SphereGeometry(r, 12, 8), new THREE.MeshBasicMaterial({ color: 0xff3b30, depthTest: false }));
    m.position.copy(v); g.add(m);
  }
  g.renderOrder = 20; g.traverse((o) => { o.renderOrder = 20; });
  scene.add(g); drawPit.obj = g;
  const what = drawPit.kind === "pit" ? "pit floor" : `${drawPit.kind} toe line`;
  drawHint().textContent = `Drawing a new ${what}: ${drawPit.pts.length} corner(s). Click to add, double-click or Enter to finish, Esc to cancel.`;
}
const drawHint = () => $(drawPit && drawPit.kind !== "pit" ? "lf_hint" : "pit_hint");
const DRAW_BTN = { pit: ["pit_draw", "drawTop"], dump: ["lf_dump"], stockpile: ["lf_stock"] };
function startDraw(kind) {
  if (drawPit) { const same = drawPit.kind === kind; drawStop(true); if (same) return; }
  if (wallEd) wallEd.clear();
  drawPit = { pts: [], obj: null, down: null, kind };
  DRAW_BTN[kind].forEach((id) => $(id) && $(id).classList.add("primary"));
  renderer.domElement.style.cursor = "crosshair"; drawRedraw();
}
function drawStop(keep) {
  const d = drawPit; if (!d) return;
  if (d.obj) scene.remove(d.obj);
  const hintEl = drawHint();
  drawPit = null; Object.values(DRAW_BTN).flat().forEach((id) => $(id) && $(id).classList.remove("primary")); renderer.domElement.style.cursor = "";
  if (!keep) { hintEl.textContent = "Drawing cancelled."; return; }
  const pts = d.pts.filter((p, i, a) => i === 0 || Math.hypot(p[0] - a[i - 1][0], p[1] - a[i - 1][1]) > 1);
  if (pts.length > 3 && Math.hypot(pts[0][0] - pts.at(-1)[0], pts[0][1] - pts.at(-1)[1]) < 1) pts.pop();
  if (pts.length < 3) { hintEl.textContent = `A ${d.kind === "pit" ? "pit floor" : d.kind} needs at least 3 corners - try again.`; return; }
  if (hist) hist.record();
  if (d.kind !== "pit") { addLand(d.kind, pts); return; }
  const H = design.bench_height || 10;
  const nd = { ...structuredClone(design), floor: pts.map((p) => [Math.round(p[0] * 10) / 10, Math.round(p[1] * 10) / 10]),
    floor_rl: Math.round(Math.min(...pts.map((p) => p[2])) - 3 * H), sectors: [], name: `pit ${pits.length + 1}` };
  pits.push(nd); sel = pits.length - 1; design = nd; afterPitChange();
  $("pit_hint").textContent = `New pit ${pits.length} drawn, floor ${3 * H} m below the lowest corner. Set the floor RL and slopes, drag the corners; Save to keep it.`;
}
$("pit_draw").onclick = () => startDraw("pit");
$("lf_dump").onclick = () => startDraw("dump");
$("lf_stock").onclick = () => startDraw("stockpile");
renderer.domElement.addEventListener("pointerdown", (e) => { if (drawPit && e.button === 0) drawPit.down = [e.clientX, e.clientY]; });
renderer.domElement.addEventListener("pointerup", (e) => {
  if (!drawPit || e.button !== 0 || !drawPit.down) return;
  const moved = Math.hypot(e.clientX - drawPit.down[0], e.clientY - drawPit.down[1]) > 4;
  drawPit.down = null;
  if (moved) return;                       // that was a rotate / pan, not a click
  setMouse(e);
  const g = ray.intersectObjects([detailMesh, terrain].filter(Boolean))[0];
  if (!g) return;
  drawPit.pts.push([g.point.x + ox(), g.point.y + oy(), g.point.z + zRef]); drawRedraw();
});
renderer.domElement.addEventListener("dblclick", () => { if (drawPit) drawStop(true); });
window.addEventListener("keydown", (e) => {
  if (!drawPit) return;
  if (e.key === "Enter") drawStop(true);
  else if (e.key === "Escape") drawStop(false);
  else if (e.key === "Backspace") { drawPit.pts.pop(); drawRedraw(); }
});

// ------------------------------------------------------------------------------- waste dumps and stockpiles
let lands = [], lsel = 0, landObjs = [], landShow = true, landTimer = null, landBusy = false, landAgain = null;
const LCOL = { dump: [0x9c6b3e, 0x5e3a1a], stockpile: [0x9aa1ad, 0x4a5160] };
const LF_KEYS = { lf_top: "top_rl", lf_lift: "lift_height", lf_slope: "slope", lf_berm: "berm", lf_swell: "swell", lf_density: "density" };
function refreshLands() {
  lsel = Math.min(lsel, Math.max(0, lands.length - 1));
  $("lf_sel").innerHTML = lands.length ? lands.map((l, k) => `<option value="${k}"${k === lsel ? " selected" : ""}>${k + 1}. ${l.name} (${l.kind})</option>`).join("")
    : "<option>none yet</option>";
  $("lf_sel").disabled = !lands.length; $("lf_remove").disabled = !lands.length;
  $("lf_count").textContent = lands.length > 1 ? `of ${lands.length}` : "";
  $("lf_edit").style.display = lands.length ? "" : "none";
  const l = lands[lsel]; if (!l) { $("lf_tbl").innerHTML = ""; $("lf_bal").textContent = ""; clearLandObjs(); return; }
  $("lf_name").value = l.name;
  for (const [id, k] of Object.entries(LF_KEYS)) $(id).value = l[k] === null || l[k] === undefined ? "" : l[k];
  $("lf_fit").style.display = l.kind === "dump" ? "" : "none";
  showOverall(l);
  rebuildLandHandles();
}
// handles of the selected landform: corners (drag, right-click to remove), mid-edge balls (drag to add a corner),
// a cone on the top (drag up / down for the top RL) and the toe line
let landHandles = [], landInfo = [];
const lhMat = new THREE.MeshStandardMaterial({ color: 0xe0a050, emissive: 0x4a2a00, roughness: 0.4 });
const lmMat = new THREE.MeshStandardMaterial({ color: 0xe8d2b0, roughness: 0.5 });
const ltMat = new THREE.MeshStandardMaterial({ color: 0x8a4f1c, emissive: 0x2a1200, roughness: 0.4 });
function topoAt(x, y) {
  const { nx, ny, cell, x0, y0 } = INIT.grid;
  const i = Math.min(nx - 1, Math.max(0, Math.round((x - ox() - x0) / cell))), j = Math.min(ny - 1, Math.max(0, Math.round((y - oy() - y0) / cell)));
  return INIT.topo[j * nx + i] ?? zRef;
}
function rebuildLandHandles() {
  landHandles.forEach((h) => { scene.remove(h); if (h.geometry && !h.isMesh) h.geometry.dispose(); }); landHandles = [];
  const L = lands[lsel]; if (!L || !landShow) return;
  const r = handleSize() * 0.9, F = L.footprint;
  const zs = F.map(([x, y]) => topoAt(x, y) - zRef + 1.5);
  F.forEach(([x, y], i) => {
    const h = new THREE.Mesh(new THREE.SphereGeometry(r, 16, 12), lhMat);
    h.position.set(x - ox(), y - oy(), zs[i]); h.userData = { land: true, kind: "landvertex", i }; landHandles.push(h);
    const [x2, y2] = F[(i + 1) % F.length];
    const m = new THREE.Mesh(new THREE.SphereGeometry(r * 0.55, 12, 8), lmMat);
    m.position.set((x + x2) / 2 - ox(), (y + y2) / 2 - oy(), (zs[i] + zs[(i + 1) % F.length]) / 2);
    m.userData = { land: true, kind: "landmid", i }; landHandles.push(m);
  });
  const info = landInfo[lsel], top = L.top_rl ?? (info ? info.crest_rl : Math.max(...zs) + zRef);
  const cx = F.reduce((a, p) => a + p[0], 0) / F.length, cy = F.reduce((a, p) => a + p[1], 0) / F.length;
  const c = new THREE.Mesh(new THREE.ConeGeometry(r * 1.4, r * 4, 20), ltMat);
  c.rotation.x = -Math.PI / 2; c.position.set(cx - ox(), cy - oy(), top - zRef + r * 2.5);
  c.userData = { land: true, kind: "landtop" }; landHandles.push(c);
  const pts = F.map(([x, y], i) => new THREE.Vector3(x - ox(), y - oy(), zs[i]));
  landHandles.push(new THREE.LineLoop(new THREE.BufferGeometry().setFromPoints(pts), new THREE.LineBasicMaterial({ color: 0xe0a050, depthTest: false })));
  landHandles.forEach((h) => { h.renderOrder = 15; scene.add(h); });
}
function landPointer(e, u) {
  const L = lands[lsel]; if (!L) return null;
  if (e.button === 2) {
    if (u.kind === "landvertex" && L.footprint.length > 3) { L.footprint.splice(u.i, 1); rebuildLandHandles(); requestLands(); }
    return null;
  }
  const h = landHandles.find((x) => x.userData.kind === u.kind && x.userData.i === u.i);
  const flat = (z) => new THREE.Plane(new THREE.Vector3(0, 0, 1), -z);
  if (u.kind === "landmid") {
    const p = L.footprint[u.i], q = L.footprint[(u.i + 1) % L.footprint.length];
    L.footprint.splice(u.i + 1, 0, [(p[0] + q[0]) / 2, (p[1] + q[1]) / 2]);
    rebuildLandHandles();
    return { kind: "landvertex", i: u.i + 1, plane: flat(h.position.z) };
  }
  if (u.kind === "landvertex") return { kind: "landvertex", i: u.i, plane: flat(h.position.z) };
  const n = new THREE.Vector3().subVectors(camera.position, h.position); n.z = 0; n.normalize();
  const info = landInfo[lsel];
  return { kind: "landtop", plane: new THREE.Plane().setFromNormalAndCoplanarPoint(n, h.position),
    z0: L.top_rl ?? (info ? info.crest_rl : h.position.z + zRef), start: null };
}
function landMove(p, e) {
  const L = lands[lsel]; if (!L) return;
  if (drag.kind === "landvertex") {
    L.footprint[drag.i] = [Math.round((p.x + ox()) * 10) / 10, Math.round((p.y + oy()) * 10) / 10];
  } else {
    if (drag.start === null) drag.start = p.z;
    L.top_rl = Math.round(drag.z0 + (p.z - drag.start));
    $("lf_top").value = L.top_rl;
    tip(`Top RL ${L.top_rl} m`, e);
  }
  rebuildLandHandles(); requestLands();
}
// overall toe-to-crest angle from face angle, lift height and berm (and back: berm for a wanted overall angle)
const rad = (d) => (d * Math.PI) / 180, deg = (r) => (r * 180) / Math.PI;
const overallOf = (l) => deg(Math.atan(l.lift_height / (l.lift_height / Math.tan(rad(l.slope)) + l.berm)));
function showOverall(l) {
  $("lf_overall").value = fx(overallOf(l), 1);
  $("lf_overall").max = l.slope;
  $("lf_overall_u").textContent = `max ${fx(l.slope, 0)}°`;
}
function showMaxNote(l, info) {
  const el = $("lf_maxnote"); if (!l || !info) { el.textContent = ""; return; }
  const over = l.top_rl !== null && l.top_rl !== undefined && l.top_rl > info.crest_rl + 0.5;
  el.innerHTML = over
    ? `<b style="color:#d9822b">Top RL ${fx(l.top_rl, 0)} m is ${fx(l.top_rl - info.crest_rl, 0)} m above the highest the slopes allow (${fx(info.crest_rl, 0)} m).</b> Widen the footprint, or narrow the berms / raise the overall angle.`
    : `Highest point ${fx(info.crest_rl, 0)} m RL, ${fx(info.height_m, 0)} m above the ground. Height is limited by the narrowest width: about half that width × tan(overall angle).`;
}
$("lf_overall").onchange = () => {
  const l = lands[lsel]; if (!l) return;
  let a = parseFloat($("lf_overall").value); if (!isFinite(a)) { showOverall(l); return; }
  a = Math.min(Math.max(a, 5), l.slope);
  if (hist) hist.record("lf_overall");
  l.berm = Math.max(0, Math.round((l.lift_height / Math.tan(rad(a)) - l.lift_height / Math.tan(rad(l.slope))) * 10) / 10);
  $("lf_berm").value = l.berm; showOverall(l);
  $("lf_hint").textContent = a >= l.slope ? `Overall ${fx(a, 1)}° = face angle: no berms (one continuous face).` : `Berm width set to ${l.berm} m for an overall angle of ${fx(a, 1)}°.`;
  requestLands();
};
function clearLandObjs() { landObjs.forEach((o) => { scene.remove(o); o.children.forEach((c) => c.geometry.dispose()); }); landObjs = []; }
function requestLands(extra = {}) {
  clearTimeout(landTimer);
  landTimer = setTimeout(() => {
    if (landBusy) { landAgain = extra; return; }
    if (!lands.length) { refreshLands(); return; }
    landBusy = true;
    fetch("/api/landforms", { method: "POST", body: JSON.stringify({ design, plan, pits, sel, lands, ...extra }) })
      .then((r) => r.json()).then((r) => {
        if (r.error) { $("lf_hint").textContent = r.error; return; }
        if (extra.fit !== undefined) lands = r.lands;   // only a fit changes them on the server; keep edits made meanwhile
        refreshLands(); showLands(r);
        if (r.msg) $("lf_hint").textContent = r.msg;
      }).catch((e) => { $("lf_hint").textContent = String(e); })
      .finally(() => { landBusy = false; if (landAgain) { const a = landAgain; landAgain = null; requestLands(a); } });
  }, extra.fit !== undefined ? 0 : 300);
}
function showLands(r) {
  clearLandObjs();
  landInfo = r.items.map((it) => it.info);
  showMaxNote(lands[lsel], landInfo[lsel]);
  r.items.forEach((it, k) => {
    const [c, line] = LCOL[r.lands[k].kind] || LCOL.dump;
    const m = surfaceMesh({ idx: it.idx, z: it.z }, c, line, true);
    m.visible = landShow; scene.add(m); landObjs.push(m);
  });
  const km = (m) => (m >= 1000 ? `${fx(m / 1000, 1)} km` : `${fx(m, 0)} m`);
  $("lf_tbl").innerHTML = "<tr><th>Landform</th><th>Volume</th><th>Holds</th><th>Height</th><th>Haul</th></tr>"
    + r.items.map((it, k) => {
      const i = it.info, h = it.haul.length ? it.haul.reduce((a, b) => (a.road_m < b.road_m ? a : b)) : null;
      const warn = [i.edge ? "reaches the topography edge" : "", i.backfill_m3 > 1 ? `${fx(i.backfill_m3 / 1e6, 2)} Mm³ backfill in a pit` : ""].filter(Boolean).join("; ");
      return `<tr class="wallrow" data-k="${k}" style="cursor:pointer${k === lsel ? ";font-weight:700" : ""}" title="${r.lands[k].kind}: footprint ${fx(i.footprint_ha, 1)} ha, flat top ${fx(i.top_ha, 1)} ha, `
        + `toe ${fx(i.toe_rl, 0)} - crest ${fx(i.crest_rl, 0)} m RL, overall ${fx(i.overall_slope, 1)}°`
        + `${h ? ` | haul from ${h.pit}: ${km(h.straight_m)} straight + ${fx(h.lift_m, 0)} m lift` : ""}${warn ? " | " + warn : ""}">`
        + `<td>${k + 1}. ${i.name}${warn ? " ⚠" : ""}</td><td>${fx(i.volume_m3 / 1e6, 2)} Mm³</td><td>${tonnes(i.capacity_t)}</td>`
        + `<td>${fx(i.height_m, 0)} m</td><td>${h ? km(h.road_m) : "-"}</td></tr>`;
    }).join("");
  $("lf_tbl").querySelectorAll("tr[data-k]").forEach((tr) => { tr.onclick = () => { lsel = +tr.dataset.k; refreshLands(); }; });
  const b = r.balance, pct = b.waste_t > 0 ? (100 * b.dump_t) / b.waste_t : null;
  $("lf_bal").innerHTML = `Pit waste <b>${tonnes(b.waste_t)}</b> · dump room <b>${tonnes(b.dump_t)}</b>`
    + (pct === null ? "" : ` (<b style="color:${pct >= 100 ? "var(--ok,#2e9e4f)" : "#d9822b"}">${fx(pct, 0)} %</b>)`)
    + (b.stock_t > 0 ? ` · stockpiles hold ${tonnes(b.stock_t)} (ore ${tonnes(b.ore_t)})` : "")
    + `<br>Holds = in-situ tonnes (loose volume / swell × density). Haul = straight line + ramp for the lift from the nearest pit floor.`;
}
function addLand(kind, pts) {
  const D = (INIT.land_defaults || {})[kind] || {};
  const n = lands.filter((l) => l.kind === kind).length + 1;
  const top = kind === "stockpile" ? Math.round(Math.max(...pts.map((p) => p[2])) + (D.lift_height || 10)) : null;
  lands.push({ kind, name: `${kind} ${n}`, footprint: pts.map((p) => [Math.round(p[0] * 10) / 10, Math.round(p[1] * 10) / 10]),
    top_rl: top, ...Object.fromEntries(Object.entries(D)) });
  lsel = lands.length - 1; refreshLands();
  $("lf_hint").textContent = kind === "dump" ? `New ${kind} ${n}: raising it until it holds the pit waste...` : `New stockpile ${n}, one ${D.lift_height || 10} m lift. Set the top RL to make it higher.`;
  requestLands(kind === "dump" ? { fit: lsel } : {});
}
$("lf_sel").onchange = () => { lsel = parseInt($("lf_sel").value, 10); refreshLands(); if (landObjs.length) requestLands(); };
$("lf_name").onchange = () => { if (!lands[lsel]) return; if (hist) hist.record(); lands[lsel].name = $("lf_name").value.trim() || lands[lsel].name; refreshLands(); requestLands(); };
for (const [id, k] of Object.entries(LF_KEYS)) {
  $(id).onchange = () => {
    const l = lands[lsel]; if (!l) return;
    const v = $(id).value.trim();
    if (hist) hist.record("lf_" + k);
    l[k] = v === "" ? (k === "top_rl" ? null : l[k]) : parseFloat(v);
    showOverall(l);
    requestLands();
  };
}
$("lf_remove").onclick = () => {
  if (!lands.length) return;
  if (hist) hist.record();
  lands.splice(lsel, 1); lsel = Math.max(0, lsel - 1); refreshLands(); requestLands();
  $("lf_hint").textContent = "Removed - Undo (Ctrl+Z) brings it back; Save writes the change into the project file.";
};
$("lf_fit").onclick = () => { if (!lands[lsel]) return; if (hist) hist.record(); requestLands({ fit: lsel }); };
$("lf_show").onclick = () => { landShow = !landShow; landObjs.forEach((o) => { o.visible = landShow; }); rebuildLandHandles(); $("lf_show").textContent = landShow ? "Hide" : "Show"; };
$("lf_export").onclick = () => fetch("/api/landforms/export", { method: "POST", body: JSON.stringify({ design, plan, pits, sel, lands }) })
  .then((r) => r.json()).then((r) => { $("lf_hint").textContent = r.error || "Exported: " + r.saved.join(" ; "); });
