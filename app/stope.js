// GeoMinePlan stope editor: drag stopes in 3D, live tonnes / grade / money and Mathews stability per wall.
import * as THREE from "three";
import { OrbitControls } from "./vendor/OrbitControls.js";
import { createDevelopment } from "./dev.js";
import { bindViewKeys } from "./views.js";
import { createOreLayer } from "./ore.js";
import { decorateToolbar } from "./icons.js";
import { addThemeButton, initTheme, organisePanel } from "./panel.js";
import { headLabel, headToggle, headValue } from "./headline.js";
import { addLoadButton } from "./saves.js";
import { addOpenButton, addReplacePanel } from "./open.js";
import { createHistory } from "./history.js";

initTheme();
const PANEL_SPEC = [
  { key: "stope", title: "Stope", open: true, badgeFrom: "Selected stope", parts: [{ sec: "Selected stope" }] },
  { key: "dev", title: "Development", open: true, parts: [{ sec: "Development" }, { sec: "Development rules", sub: "Rules" }] },
  { key: "results", title: "Results", open: true, parts: [{ sec: "Result" }, { sec: "Stopes", sub: "Stopes" }, { ids: ["save", "reset"], btns: true, sub: "Report" }] },
  { key: "view", title: "View", open: true, parts: [{ ids: ["toggleOre", "oreMode", "oreBy"], btns: true, sub: "Block model" },
    { ids: ["oreWaste", "oreBreaksRow", "gmin"], row: true }, { ids: ["toggleGround", "longView", "topView"], btns: true, sub: "Scene" }] },
  { key: "cost", title: "Prices & costs", open: false, parts: [{ sec: "Price" }, { sec: "EBITDA", sub: "EBITDA settings" }] },
  { key: "rock", title: "Rock & pillars", open: false, parts: [{ sec: "Rock" }] },
  { key: "data", title: "Project data", open: false, parts: [{ ids: ["r_box"], strip: true, sub: "Block model & topography" }] },
];

const $ = (id) => document.getElementById(id);
const hex = (h) => { const c = new THREE.Color(h); return [c.r, c.g, c.b]; };
const mix = (a, b, t) => a.map((v, k) => v + (b[k] - v) * t);
const PAL = { grassLo: hex(0x5cbf3a), grassHi: hex(0x9be04f), sand: hex(0xe2b072), clay: hex(0xb7804a) };
const STATUS_HEX = { green: 0x48d16a, yellow: 0xffc93c, red: 0xff5a4a };
const UG_KEYS = ["stoping_cost", "dev_cost_per_m", "backfill_cost_m3", "elos_hw", "elos_fw", "q_prime",
  "crown_pillar_min", "pillar_min", "min_width", "level_interval"];
const PLAN_KEYS = ["commodity_price", "commodity_recovery", "processing_cost", "ga_cost", "royalty", "other_cost_ore", "fixed_cost",
  "mining_recovery"];
const STOPE_KEYS = ["strike", "dip", "length", "height", "width", "z"];

let INIT, stopes, initialStopes, plan, ug, zRef = 0, sel = 0, lastRes = null;
let ground, oreLayer = null, groundMode = 0;
const groups = [];
let handles = [];
let inFlight = false, pending = false;
let dev = null, hist = null;
let mode = "size";                 // size | rotate | move - click the picked item again to switch
const MODES = ["size", "rotate", "move"];
const HELP = {
  size: "<b>Size</b>: white balls = length along strike, blue cubes = width, orange cones = height. Tunnels: end balls slide along the tunnel.",
  rotate: "<b>Rotate</b>: flat gold ring = strike / azimuth, upright ring = dip; tunnels: gold ball = turn left-right, orange cone = tilt (grade) around the other end.",
  move: "<b>Move</b>: arrows move along east (red), north (green), up (blue); drag the body to move freely (Shift = up/down). Tunnels: drag points, pale ball = add a bend, right-click = remove.",
};
function setMode(m) {
  mode = m;
  document.querySelectorAll("#modebar button").forEach((b) => b.classList.toggle("on", b.dataset.m === m));
  $("helptext").innerHTML = HELP[m] + " &middot; click the picked item again to switch mode";
  drawHandles(); if (dev) dev.redrawHandles();
}
function tip(text, e) {
  const t = $("dragtip");
  if (!text) { t.style.display = "none"; return; }
  const r = view.getBoundingClientRect();
  t.textContent = text; t.style.display = "block";
  t.style.left = `${e.clientX - r.left + 16}px`; t.style.top = `${e.clientY - r.top + 14}px`;
}
const rec = (k) => { if (hist) hist.record(k); };

// ------------------------------------------------------------------------------------------ scene
const view = $("view");
const renderer = new THREE.WebGLRenderer({ antialias: true });
renderer.setPixelRatio(window.devicePixelRatio);
renderer.shadowMap.enabled = true;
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
const camera = new THREE.PerspectiveCamera(45, 1, 0.5, 50000);
camera.up.set(0, 0, 1);
const controls = new OrbitControls(camera, renderer.domElement);
bindViewKeys(camera, controls, scene);
controls.enableDamping = true;
scene.add(new THREE.HemisphereLight(0xcfeaff, 0x7a5a32, 1.6));
const sun = new THREE.DirectionalLight(0xfff1d6, 2.2);
sun.position.set(-600, -450, 900);
scene.add(sun);
function resize() {
  const w = view.clientWidth, h = view.clientHeight;
  renderer.setSize(w, h); camera.aspect = w / h; camera.updateProjectionMatrix();
}
window.addEventListener("resize", resize);
const ox = () => INIT.origin[0], oy = () => INIT.origin[1];

// ------------------------------------------------------------------------------------------ ground
function buildGround() {
  const { nx, ny, cell, x0, y0 } = INIT.grid;
  const pos = new Float32Array(nx * ny * 3), col = new Float32Array(nx * ny * 3), idx = [];
  const T = INIT.topo, S = INIT.surface;
  const zs = T.filter((v) => v !== null), zmin = Math.min(...zs), zmax = Math.max(...zs);
  for (let j = 0; j < ny; j++) for (let i = 0; i < nx; i++) {
    const k = j * nx + i, z = S[k] ?? T[k] ?? zRef;
    pos.set([x0 + i * cell, y0 + j * cell, z - zRef], 3 * k);
    let c;
    if (T[k] !== null && S[k] !== null && S[k] < T[k] - 0.5) c = mix(PAL.sand, PAL.clay, Math.min(1, (T[k] - S[k]) / 120));
    else c = mix(PAL.grassLo, PAL.grassHi, ((T[k] ?? zmin) - zmin) / (zmax - zmin + 1e-6));
    col.set(c, 3 * k);
  }
  for (let j = 0; j < ny - 1; j++) for (let i = 0; i < nx - 1; i++) {
    const a = j * nx + i, b = a + 1, c = a + nx + 1, d = a + nx;
    if ([a, b, c, d].some((q) => S[q] === null && T[q] === null)) continue;
    idx.push(a, b, c, a, c, d);
  }
  const g = new THREE.BufferGeometry();
  g.setAttribute("position", new THREE.BufferAttribute(pos, 3));
  g.setAttribute("color", new THREE.BufferAttribute(col, 3));
  g.setIndex(idx); g.computeVertexNormals();
  ground = new THREE.Mesh(g, new THREE.MeshStandardMaterial({ vertexColors: true, side: THREE.DoubleSide, roughness: 0.95,
    transparent: true, opacity: 0.35, depthWrite: false }));
  scene.add(ground);
}
function setGround(mode) {
  groundMode = mode % 3;
  const m = ground.material;
  ground.visible = groundMode !== 2;
  m.transparent = groundMode === 0; m.opacity = groundMode === 0 ? 0.35 : 1; m.depthWrite = groundMode !== 0; m.needsUpdate = true;
  $("toggleGround").textContent = "Ground: " + ["see-through", "solid", "hidden"][groundMode];
}

// ------------------------------------------------------------------------------------------ ore
function gradeColor(t) {
  const s = [[0.27, 0.0, 0.33], [0.23, 0.32, 0.55], [0.13, 0.57, 0.55], [0.37, 0.79, 0.38], [0.99, 0.91, 0.14], [1, 0.35, 0.2]];
  const f = Math.min(0.999, Math.max(0, t)) * (s.length - 1), i = Math.floor(f), r = f - i;
  return s[i].map((v, k) => v + (s[i + 1][k] - v) * r);
}
function buildOre() {
  if (!oreLayer) { oreLayer = createOreLayer(scene, INIT.ore, zRef, gradeColor, { visible: true, opacity: 0.8 }); oreLayer.addControls($("oreMode")); }
  oreLayer.setMin(parseFloat($("gmin").value) || 0);
}

// ------------------------------------------------------------------------------------------ stope geometry (same frame as stope.py)
function frame(st) {
  const t = (st.strike * Math.PI) / 180, d = (Math.min(90, Math.max(1, st.dip)) * Math.PI) / 180;
  const sd = Math.sin(d), cot = Math.cos(d) / sd;
  const s = new THREE.Vector3(Math.sin(t), Math.cos(t), 0), dd = new THREE.Vector3(Math.cos(t), -Math.sin(t), 0);
  const n = dd.clone().multiplyScalar(sd).add(new THREE.Vector3(0, 0, Math.cos(d)));
  const up = new THREE.Vector3(0, 0, 1).addScaledVector(dd, -cot);   // along the dip line, rising 1 m per m
  return { s, dd, n, up, sd, cot };
}
const centre = (st) => new THREE.Vector3(st.x - ox(), st.y - oy(), st.z - zRef);
function corners(st) {
  const f = frame(st), c = centre(st), out = [];
  for (const a of [-1, 1]) for (const [s, v] of [[-1, -1], [1, -1], [1, 1], [-1, 1]]) {
    const S = (s * st.length) / 2, V = (v * st.height) / 2, A = (a * st.width) / 2, h = A / f.sd - V * f.cot;
    out.push(c.clone().addScaledVector(f.s, S).addScaledVector(f.dd, h).add(new THREE.Vector3(0, 0, V)));
  }
  return out;
}
// faces: FW, HW, floor, back, end-, end+  (corner order: 0-3 FW (s-,v-)(s+,v-)(s+,v+)(s-,v+), 4-7 HW)
const FACES = [["fw", [0, 1, 2, 3]], ["hw", [4, 5, 6, 7]], ["floor", [0, 1, 5, 4]], ["back", [3, 2, 6, 7]],
  ["end", [0, 3, 7, 4]], ["end", [1, 2, 6, 5]]];

function makeMarker(text, status, big) {
  const c = document.createElement("canvas"); c.width = 96; c.height = 128;
  const x = c.getContext("2d");
  const [lite, base, dark] = { green: ["#9dff8a", "#38d14f", "#1d8a2e"], yellow: ["#fff3a0", "#ffc93c", "#c98a00"],
    red: ["#ffb0a6", "#ff5a4a", "#b3261a"], none: ["#ffffff", "#c8d6e8", "#7d93ad"] }[status];
  const g = x.createLinearGradient(20, 8, 76, 120); g.addColorStop(0, lite); g.addColorStop(0.45, base); g.addColorStop(1, dark);
  x.beginPath(); x.moveTo(48, 4); x.lineTo(90, 52); x.lineTo(48, 124); x.lineTo(6, 52); x.closePath();
  x.fillStyle = g; x.fill(); x.lineWidth = big ? 8 : 4; x.strokeStyle = big ? "#1e5fbf" : "rgba(255,255,255,.9)"; x.stroke();
  x.fillStyle = status === "yellow" ? "#3a2a00" : "#fff"; x.font = "bold 34px 'Segoe UI', sans-serif";
  x.textAlign = "center"; x.textBaseline = "middle"; x.fillText(text, 48, 56);
  const t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace;
  return new THREE.Sprite(new THREE.SpriteMaterial({ map: t, depthTest: false }));
}

function statusOf(i) {
  if (!lastRes || !lastRes.stopes[i]) return null;
  const name = lastRes.stopes[i].stope, sf = {};
  for (const r of lastRes.surfaces) if (r.stope === name) sf[r.surface] = r.status;
  return { all: lastRes.stopes[i].status, sf };
}

function drawStope(i) {
  if (groups[i]) { scene.remove(groups[i]); groups[i].traverse((o) => o.geometry && o.geometry.dispose()); }
  const st = stopes[i], cs = corners(st), stt = statusOf(i), g = new THREE.Group();
  const pos = [], col = [];
  for (const [kind, q] of FACES) {
    const s = stt ? (kind === "floor" ? stt.sf.fw : stt.sf[kind]) : null;
    const c = s ? mix(hex(0xe8b877), hex(STATUS_HEX[s]), 0.75) : hex(0xd9dde6);
    for (const k of [q[0], q[1], q[2], q[0], q[2], q[3]]) { pos.push(cs[k].x, cs[k].y, cs[k].z); col.push(...c); }
  }
  const geo = new THREE.BufferGeometry();
  geo.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3));
  geo.setAttribute("color", new THREE.Float32BufferAttribute(col, 3));
  geo.computeVertexNormals();
  const mesh = new THREE.Mesh(geo, new THREE.MeshStandardMaterial({ vertexColors: true, side: THREE.DoubleSide,
    transparent: true, opacity: i === sel ? 0.9 : 0.72, roughness: 0.6, depthWrite: true }));
  mesh.userData = { kind: "body", i };
  const edges = [[0, 1], [1, 2], [2, 3], [3, 0], [4, 5], [5, 6], [6, 7], [7, 4], [0, 4], [1, 5], [2, 6], [3, 7]];
  const lp = []; edges.forEach(([a, b]) => lp.push(cs[a].x, cs[a].y, cs[a].z, cs[b].x, cs[b].y, cs[b].z));
  const lg = new THREE.BufferGeometry(); lg.setAttribute("position", new THREE.Float32BufferAttribute(lp, 3));
  const line = new THREE.LineSegments(lg, new THREE.LineBasicMaterial({ color: i === sel ? 0x1e5fbf : 0x4a3a28 }));
  const mk = makeMarker(st.name || `S${i + 1}`, stt ? stt.all : "none", i === sel);
  const top = Math.max(...cs.map((v) => v.z)), c = centre(st), ms = Math.max(6, Math.min(st.length, st.height) * 0.45);
  mk.scale.set(ms * 0.75, ms, 1); mk.position.set(c.x, c.y, top + ms * 0.7);
  g.add(mesh, line, mk);
  groups[i] = g; scene.add(g);
}
function drawAll() {
  for (let i = groups.length - 1; i >= stopes.length; i--) { scene.remove(groups[i]); groups.pop(); }
  stopes.forEach((_, i) => drawStope(i));
  drawHandles();
}

// ------------------------------------------------------------------------------------------ handles of the selected stope
const mats = {
  len: new THREE.MeshStandardMaterial({ color: 0xffffff, emissive: 0x555555 }),
  wid: new THREE.MeshStandardMaterial({ color: 0x2f8cff, emissive: 0x0d2a5a }),
  hgt: new THREE.MeshStandardMaterial({ color: 0xff9a2e, emissive: 0x4a2200 }),
  rot: new THREE.MeshStandardMaterial({ color: 0xffd23f, emissive: 0x4a3a00 }),
};
function drawHandles() {
  handles.forEach((h) => scene.remove(h)); handles = [];
  const st = stopes[sel]; if (!st) return;
  const f = frame(st), c = centre(st), r = Math.max(1.2, Math.min(st.length, st.height, 40) * 0.07);
  const add = (geo, mat, p, ud) => { const m = new THREE.Mesh(geo, mat); m.position.copy(p); m.userData = ud; scene.add(m); handles.push(m); return m; };
  const Z = new THREE.Vector3(0, 0, 1);
  if (mode === "size") {
    for (const sg of [1, -1]) {
      add(new THREE.SphereGeometry(r, 16, 12), mats.len, c.clone().addScaledVector(f.s, (sg * st.length) / 2), { kind: "len", sg });
      add(new THREE.BoxGeometry(r * 1.6, r * 1.6, r * 1.6), mats.wid, c.clone().addScaledVector(f.n, (sg * st.width) / 2 + sg * r), { kind: "wid", sg });
      const cone = add(new THREE.ConeGeometry(r, r * 2.4, 16), mats.hgt, c.clone().addScaledVector(f.up, (sg * st.height) / 2).add(new THREE.Vector3(0, 0, sg * r * 1.4)), { kind: "hgt", sg });
      cone.rotation.x = sg > 0 ? Math.PI / 2 : -Math.PI / 2;
    }
  } else if (mode === "rotate") {
    const R = Math.max(st.length, st.height) * 0.5 + r * 3;
    add(new THREE.TorusGeometry(R, r * 0.4, 8, 64), mats.rot, c.clone(), { kind: "rot" });
    const dip = add(new THREE.TorusGeometry(R * 0.8, r * 0.4, 8, 64), mats.hgt, c.clone(), { kind: "dip" });
    dip.quaternion.setFromUnitVectors(Z, f.s.clone().normalize());   // ring stands in the cross-section plane
  } else {
    const L = Math.max(st.length, st.height) * 0.5 + r * 4;
    for (const [ax, mat] of [[new THREE.Vector3(1, 0, 0), mats.ax], [new THREE.Vector3(0, 1, 0), mats.ay], [Z, mats.az]]) {
      for (const sg of [1, -1]) {
        const cone = add(new THREE.ConeGeometry(r * 1.1, r * 3, 16), mat, c.clone().addScaledVector(ax, sg * L), { kind: "axis", axis: ax.clone() });
        cone.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), ax.clone().multiplyScalar(sg));
      }
    }
  }
}
mats.ax = new THREE.MeshStandardMaterial({ color: 0xff5a4a, emissive: 0x4a1008 });
mats.ay = new THREE.MeshStandardMaterial({ color: 0x48d16a, emissive: 0x0d3a18 });
mats.az = new THREE.MeshStandardMaterial({ color: 0x2f8cff, emissive: 0x0d2a5a });

// ------------------------------------------------------------------------------------------ dragging
const ray = new THREE.Raycaster(), mouse = new THREE.Vector2();
let drag = null, cycleOnUp = false, downXY = [0, 0], cycleTimer = null;
renderer.domElement.addEventListener("dblclick", () => clearTimeout(cycleTimer));
function setMouse(e) {
  const r = renderer.domElement.getBoundingClientRect();
  mouse.set(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1);
  ray.setFromCamera(mouse, camera);
}
function axisParam(p0, u) { // position along the line p0 + t u closest to the mouse ray
  const v = ray.ray.direction, w0 = p0.clone().sub(ray.ray.origin);
  const a = u.dot(u), b = u.dot(v), c = v.dot(v), d = u.dot(w0), e = v.dot(w0), den = a * c - b * b;
  return Math.abs(den) < 1e-9 ? 0 : (b * e - c * d) / den;
}
const snapOn = () => $("snap").checked;
const snap = (v, q = 0.5) => (snapOn() ? Math.round(v / q) * q : v);

renderer.domElement.addEventListener("contextmenu", (e) => e.preventDefault());
renderer.domElement.addEventListener("pointerdown", (e) => {
  setMouse(e);
  cycleOnUp = false; downXY = [e.clientX, e.clientY];
  const dh = dev ? ray.intersectObjects(dev.handles())[0] : null;
  if (dh) {
    if (e.button === 2) { dev.removeNode(dh.object.userData); return; }
    if (e.button !== 0) return;
    dev.startDrag(dh.object.userData, e, ray, dh.object.position.clone());
    controls.enabled = false; renderer.domElement.setPointerCapture(e.pointerId); return;
  }
  if (e.button !== 0) return;
  const hh = ray.intersectObjects(handles)[0];
  if (hh) {
    const st = stopes[sel], f = frame(st), u = hh.object.userData;
    drag = { ...u, st0: { ...st }, f, p0: hh.object.position.clone() };
    if (u.kind === "len") drag.axis = f.s;
    if (u.kind === "wid") drag.axis = f.n;
    if (u.kind === "hgt") drag.axis = new THREE.Vector3(0, 0, 1);
    if (u.kind === "axis") drag.axis = u.axis;
    if (u.kind === "rot") {
      drag.plane = new THREE.Plane(new THREE.Vector3(0, 0, 1), -hh.object.position.z);
      const p = new THREE.Vector3(); ray.ray.intersectPlane(drag.plane, p);
      drag.a0 = Math.atan2(p.x - centre(st).x, p.y - centre(st).y);
    } else if (u.kind === "dip") {
      drag.plane = new THREE.Plane().setFromNormalAndCoplanarPoint(f.s.clone().normalize(), centre(st));
      const p = new THREE.Vector3(); ray.ray.intersectPlane(drag.plane, p);
      const q = p.sub(centre(st)); drag.a0 = Math.atan2(q.z, q.dot(f.dd));
    } else drag.t0 = axisParam(drag.p0, drag.axis);
  } else {
    const bodies = groups.map((g) => g.children[0]);
    const hit = ray.intersectObjects([...bodies, ...(dev ? dev.bodies() : [])])[0];
    if (!hit) return;
    if (hit.object.userData.kind === "devbody") {
      const di = hit.object.userData.i;
      const fresh = dev.selected() !== di;
      if (fresh) selectDev(di); else cycleOnUp = true;       // picking keeps the current mode
      if (mode === "move") { dev.startBodyDrag(e, ray, hit.point.clone()); controls.enabled = false; renderer.domElement.setPointerCapture(e.pointerId); }
      return;
    }
    const i = hit.object.userData.i;
    if (dev) dev.deselect();
    if (i !== sel) { sel = i; syncStope(); drawAll(); showSelected(); } else cycleOnUp = true;   // picking keeps the mode
    if (mode !== "move") return;
    const st = stopes[sel], c = centre(st);
    if (e.shiftKey) {
      const n = new THREE.Vector3().subVectors(camera.position, c); n.z = 0; n.normalize();
      drag = { kind: "lift", st0: { ...st }, plane: new THREE.Plane().setFromNormalAndCoplanarPoint(n, hit.point) };
    } else drag = { kind: "move", st0: { ...st }, plane: new THREE.Plane(new THREE.Vector3(0, 0, 1), -hit.point.z) };
    drag.start = new THREE.Vector3(); ray.ray.intersectPlane(drag.plane, drag.start);
  }
  controls.enabled = false;
  renderer.domElement.setPointerCapture(e.pointerId);
});
renderer.domElement.addEventListener("pointermove", (e) => {
  if (cycleOnUp && Math.hypot(e.clientX - downXY[0], e.clientY - downXY[1]) > 4) cycleOnUp = false;   // orbiting, not a click
  if (dev && dev.dragging()) { setMouse(e); const t = dev.moveDrag(ray); if (t) { cycleOnUp = false; tip(t, e); } return; }
  if (!drag) return;
  cycleOnUp = false;
  if (!drag.recorded) { rec(); drag.recorded = true; }     // undo step only once something really moves
  setMouse(e);
  const st = stopes[sel], s0 = drag.st0;
  const shift = (vec, k) => { st.x = s0.x + vec.x * k; st.y = s0.y + vec.y * k; st.z = s0.z + vec.z * k; };
  if (drag.kind === "move" || drag.kind === "lift") {
    const p = new THREE.Vector3(); if (!ray.ray.intersectPlane(drag.plane, p)) return;
    if (drag.kind === "move") { st.x = snap(s0.x + p.x - drag.start.x); st.y = snap(s0.y + p.y - drag.start.y);
      tip(`E ${fmtD(st.x - s0.x)} m  N ${fmtD(st.y - s0.y)} m`, e); }
    else { st.z = snapLevel(s0.z + p.z - drag.start.z, st.height); tip(`Floor RL ${(st.z - st.height / 2).toFixed(1)} (${fmtD(st.z - s0.z)} m)`, e); }
  } else if (drag.kind === "rot") {
    const p = new THREE.Vector3(); if (!ray.ray.intersectPlane(drag.plane, p)) return;
    const a = Math.atan2(p.x - (s0.x - ox()), p.y - (s0.y - oy()));
    st.strike = (snap(s0.strike + ((a - drag.a0) * 180) / Math.PI, 1) % 360 + 360) % 360;
    tip(`Strike ${st.strike.toFixed(0)}°`, e);
  } else if (drag.kind === "dip") {
    const p = new THREE.Vector3(); if (!ray.ray.intersectPlane(drag.plane, p)) return;
    const q = p.sub(new THREE.Vector3(s0.x - ox(), s0.y - oy(), s0.z - zRef)), a = Math.atan2(q.z, q.dot(drag.f.dd));
    st.dip = Math.min(90, Math.max(20, snap(s0.dip - ((a - drag.a0) * 180) / Math.PI)));
    tip(`Dip ${st.dip.toFixed(1)}°`, e);
  } else if (drag.kind === "axis") {
    const dt = snap(axisParam(drag.p0, drag.axis) - drag.t0);
    shift(drag.axis, dt);
    if (drag.axis.z) st.z = snapLevel(st.z, st.height);
    tip(`${drag.axis.x ? "E" : drag.axis.y ? "N" : "Up"} ${fmtD(drag.axis.z ? st.z - s0.z : dt)} m`, e);
  } else {
    const dt = axisParam(drag.p0, drag.axis) - drag.t0, sg = drag.sg;
    if (drag.kind === "len") { st.length = Math.max(3, snap(s0.length + sg * dt)); shift(drag.f.s, (sg * (st.length - s0.length)) / 2); tip(`Length ${st.length.toFixed(1)} m`, e); }
    if (drag.kind === "wid") { st.width = Math.max(1, snap(s0.width + sg * dt, 0.1)); shift(drag.f.n, (sg * (st.width - s0.width)) / 2); tip(`Width ${st.width.toFixed(1)} m`, e); }
    if (drag.kind === "hgt") { st.height = Math.max(3, snap(s0.height + sg * dt)); shift(drag.f.up, (sg * (st.height - s0.height)) / 2); tip(`Height ${st.height.toFixed(1)} m`, e); }
  }
  syncStope(); drawStope(sel); drawHandles(); requestEval();
});
renderer.domElement.addEventListener("pointerup", (e) => {
  tip(null);
  const cycle = cycleOnUp; cycleOnUp = false;
  clearTimeout(cycleTimer);       // wait a moment: a double-click re-centres the view and must not switch modes
  if (cycle) cycleTimer = setTimeout(() => setMode(MODES[(MODES.indexOf(mode) + 1) % MODES.length]), 280);
  controls.enabled = true;
  if (dev && dev.endDrag()) { renderer.domElement.releasePointerCapture(e.pointerId); requestEval(); return; }
  if (!drag) return;
  drag = null; requestEval();
  renderer.domElement.releasePointerCapture(e.pointerId);
});
const fmtD = (v) => (v >= 0 ? "+" : "") + v.toFixed(1);
function snapLevel(z, h) { // keep the stope floor on a sublevel
  if (!snapOn()) return z;
  const L = ug.level_interval || 20;
  return Math.round((z - h / 2) / L) * L + h / 2;
}

// ------------------------------------------------------------------------------------------ panel inputs
function bindRow(key, get, onSet) {
  const s = $(key), n = $(key + "_n");
  const set = (v) => { const x = parseFloat(v); if (!Number.isFinite(x)) return; rec("in:" + key); onSet(key, x); };
  s.addEventListener("input", () => set(s.value));
  n.addEventListener("change", () => set(n.value));
}
function syncParams() {
  for (const k of UG_KEYS) { $(k).value = ug[k]; $(k + "_n").value = ug[k]; }
  for (const k of PLAN_KEYS) { $(k).value = plan[k]; $(k + "_n").value = plan[k]; }
}
function syncStope() {
  const st = stopes[sel];
  $("selname").textContent = st ? `- ${st.name || "S" + (sel + 1)}` : "";
  for (const k of STOPE_KEYS) { const v = st ? +st[k].toFixed(2) : ""; $(k).value = v; $(k + "_n").value = v; }
}
function newName() { let k = stopes.length + 1; while (stopes.some((s) => s.name === `S${k}`)) k++; return `S${k}`; }

// ------------------------------------------------------------------------------------------ evaluate
function requestEval() {
  if (inFlight) { pending = true; return; }
  inFlight = true; pending = false; $("busy").textContent = "calculating...";
  fetch("/api/ug/evaluate", { method: "POST", body: JSON.stringify({ stopes, plan, ug, ...(dev ? dev.payload() : {}) }) })
    .then((r) => r.json()).then((res) => {
      if (res.error) { $("msg").textContent = res.error; return; }
      $("msg").textContent = ""; lastRes = res; show(res);
    }).catch((e) => { $("msg").textContent = String(e); })
    .finally(() => { inFlight = false; $("busy").textContent = ""; if (pending) requestEval(); });
}
const cur = () => INIT.plan.currency || "";
function money(v) { if (v === null || v === undefined) return "-"; const a = Math.abs(v);
  return (v < 0 ? "-" : "") + (a >= 1e9 ? (a / 1e9).toFixed(2) + " B" : a >= 1e6 ? (a / 1e6).toFixed(2) + " M" : a >= 1e3 ? (a / 1e3).toFixed(0) + " k" : a.toFixed(0)); }
const tonnes = (v) => (v === null ? "-" : v >= 1e6 ? (v / 1e6).toFixed(2) + " Mt" : (v / 1e3).toFixed(1) + " kt");
const chip = (s) => `<span class="chip ${s}">${s}</span>`;
const fx = (v, d = 1) => (v === null || v === undefined ? "-" : Number(v).toFixed(d));

function show(res) {
  stopes.forEach((_, i) => drawStope(i));
  const s = res.summary, ds = res.dev.summary;
  const worst = [s.overall_status, ds.overall_status].sort((a, b) => ["green", "yellow", "red"].indexOf(b) - ["green", "yellow", "red"].indexOf(a))[0];
  $("smargin").innerHTML = `${chip(worst)} ${headLabel()} ${cur()} ${money(headValue(s))} · after development ${cur()} ${money(headValue(s) - ds.net_cost)}`;
  $("sline").textContent = `${s.stopes} stopes · development ${fx(ds.total_m, 0)} m ${cur()} ${money(ds.net_cost)} (capital, not in EBITDA) · `
    + `${tonnes(s.mined_t)} @ ${fx(s.grade, 2)} ${s.grade_unit} · stopes ${s.red} red / ${s.yellow} yellow / ${s.green} green`;
  const dil = s.mined_t > 0 ? (100 * s.waste_t) / s.mined_t : 0;
  const k = [["Mined", tonnes(s.mined_t)], ["Grade", `${fx(s.grade, 2)} ${s.grade_unit}`], ["Metal", `${money(s.metal)} ${s.metal_unit}`],
    ["Dilution", `${fx(dil, 0)} %`], ["Development", `${fx(s.dev_m, 0)} m`], ["Cost / t", `${cur()} ${fx(s.cost_per_t, 0)}`],
    ["Revenue", `${cur()} ${money(s.revenue)}`], ["Royalty", `${cur()} ${money(s.royalty)}`], ["Operating cost", `${cur()} ${money(s.cost)}`], ["Other ore cost", `${cur()} ${money(s.other_cost)}`],
    ["Fixed opex", `${cur()} ${money(s.fixed_cost)}`], ["EBITDA", `${cur()} ${money(s.ebitda)}`], ["EBITDA margin", `${fx(s.ebitda_margin_pct, 0)} %`],
    ["Development (capital)", `${cur()} ${money(ds.net_cost)}`], ["After development", `${cur()} ${money(s.ebitda - ds.net_cost)}`]];
  $("kpis").innerHTML = k.map(([a, b]) => `<div class="kpi"><span>${a}</span><b>${b}</b></div>`).join("");
  $("stopes").innerHTML = "<tr><th>Stope</th><th>Tonnes</th><th>Grade</th><th>Dil.</th><th>Margin</th><th>Status</th></tr>"
    + res.stopes.map((r, i) => `<tr class="wallrow${i === sel ? " sel" : ""}" data-i="${i}" title="safety ${r.safety}, economics ${r.economics} · crown ${fx(r.crown_m)} m · pillar ${fx(r.pillar_m)} m">`
      + `<td>${r.stope}</td><td>${tonnes(r.mined_t)}</td><td>${fx(r.grade, 2)}</td><td>${fx(r.dilution_pct, 0)}%</td>`
      + `<td>${money(r.margin)}</td><td>${chip(r.status)}</td></tr>`).join("");
  document.querySelectorAll("#stopes tr[data-i]").forEach((tr) => tr.addEventListener("click", () => {
    sel = +tr.dataset.i; if (dev) dev.deselect(); syncStope(); drawAll(); show(lastRes); focusStope();
  }));
  showSelected();
  if (dev) dev.showPanel(res.dev);
}
headToggle($("smargin"), () => { if (lastRes) show(lastRes); });
function showSelected() {
  if (!lastRes || !stopes[sel]) { $("stab").innerHTML = ""; $("checks").innerHTML = ""; return; }
  const name = lastRes.stopes[sel] ? lastRes.stopes[sel].stope : "";
  const sf = lastRes.surfaces.filter((r) => r.stope === name);
  const lab = { hw: "Hanging wall", fw: "Footwall", end: "End walls", back: "Back (roof)" };
  const room = (r) => (r.hr <= r.hr_stable ? `stable, ${fx(r.hr_stable - r.hr)} m to spare` : r.hr < r.hr_cave ? "needs support (between the limits)" : "likely to cave");
  $("stab").innerHTML = `<caption class="tcap">Wall stability (Mathews graph): a wall is stable while its hydraulic radius stays below the stable limit and is likely to cave above the cave limit.</caption>`
    + "<tr><th>Wall</th><th title='Hydraulic radius = wall area / perimeter'>Hydraulic<br>radius (m)</th><th title=\"Modified stability number N' = Q' x A x B x C (rock quality, stress, joint orientation, gravity)\">Stability<br>number N'</th>"
    + "<th title='Largest hydraulic radius that stands unsupported for this N'>Stable<br>up to (m)</th><th title='Above this hydraulic radius the wall is likely to cave'>Caves<br>above (m)</th><th></th></tr>"
    + sf.map((r) => `<tr title="${lab[r.surface]}: ${room(r)} | area ${fx(r.area_m2, 0)} m², gravity factor C ${fx(r.c, 1)}"><td>${lab[r.surface]}</td><td>${fx(r.hr)}</td><td>${fx(r.n_prime)}</td>`
      + `<td>${fx(r.hr_stable)}</td><td>${fx(r.hr_cave)}</td><td>${chip(r.status)}</td></tr>`).join("");
  const ck = lastRes.checks.filter((r) => r.stope === name);
  const r = lastRes.stopes[sel];
  const NAME = { "crown pillar": "Crown pillar", "rib pillar": "Rib pillar", width: "Stope width", dip: "Stope dip" };
  const WHAT = { "crown pillar": "rock left between the stope top and the pit or topography",
    "rib pillar": "rock left between this stope and the nearest other stope",
    width: "narrowest width the stoping method can mine", dip: "steep enough for broken ore to flow down" };
  $("checks").innerHTML = `<caption class="tcap">Design checks for this stope</caption><tr><th>Check</th><th>Value</th><th>Limit</th><th></th></tr>`
    + ck.map((c) => `<tr title="${WHAT[c.check] || ""}"><td>${NAME[c.check] || c.check}</td><td>${c.value}</td><td class="lim">${c.note}</td><td>${chip(c.status)}</td></tr>`).join("")
    + (r ? `<tr title="revenue ${cur()} ${money(r.revenue)} minus stoping ${money(r.cost_stoping)}, processing + G&A ${money(r.cost_processing)}, development ${money(r.cost_development)}, backfill ${money(r.cost_backfill)}"><td>Margin</td><td>${cur()} ${money(r.margin)}</td><td class="lim">revenue minus all costs</td><td>${chip(r.economics)}</td></tr>` : "")
    + `<tr><td colspan="4" class="hint">green = meets the limit · yellow = close (within tolerance) · red = fails. Hover a row for details.</td></tr>`;
}

// ------------------------------------------------------------------------------------------ buttons and views
function focusStope() {
  const st = stopes[sel]; if (!st) return;
  const c = centre(st), f = frame(st), d = Math.max(60, st.length * 4);
  controls.target.copy(c);
  camera.position.copy(c).addScaledVector(f.dd, -d).add(new THREE.Vector3(0, 0, d * 0.35));
}
// copy the picked stope one pillar away; slots already taken by a stope are skipped, so the copy never hides
// inside an existing stope (the starting stopes sit exactly one stope + one pillar apart)
const levelStep = () => (ug.level_interval || 20) + (ug.pillar_min || 0);
function copyDev(mode) {
  if (!dev || dev.selected() < 0) { $("msg").textContent = "Pick a stope or a tunnel first (click it), then use the copy buttons."; return; }
  const m = dev.copy(mode, levelStep());
  if (m) setTimeout(() => { $("msg").textContent = m; }, 600);
}
function addCopy(dirOf, stepOf, label) {
  const st = stopes[sel];
  if (!st) { copyDev(label === "a level down" ? "level" : "next"); return; }
  const f = frame(st), d = dirOf(f), k = stepOf(st), taken = (c) => stopes.some((o) =>
    Math.hypot(o.x - c.x, o.y - c.y, o.z - c.z) < 0.5 * Math.min(o.length, o.height, st.length, st.height));
  let c = null;
  for (let n = 1; n <= 30; n++) {
    const cand = { ...st, x: st.x + d.x * k * n, y: st.y + d.y * k * n, z: st.z + d.z * k * n };
    if (!taken(cand)) { c = cand; break; }
  }
  if (!c) { $("msg").textContent = `No free place ${label} within 30 steps.`; return; }
  rec();
  stopes.push({ ...c, name: newName() });
  sel = stopes.length - 1; syncStope(); drawAll(); requestEval();
  $("msg").textContent = `Added ${stopes[sel].name} ${label} of ${st.name || "the picked stope"}.`;
}
$("addNext").onclick = () => addCopy((f) => f.s, (st) => st.length + (ug.pillar_min || 0), "along strike");
$("addBelow").onclick = () => addCopy((f) => new THREE.Vector3(-f.up.x, -f.up.y, -1), (st) => st.height + (ug.pillar_min || 0), "a level down");
$("del").onclick = () => {
  if (!stopes.length || sel < 0) return;
  rec();
  stopes.splice(sel, 1); sel = Math.max(0, Math.min(sel, stopes.length - 1)); syncStope(); drawAll(); requestEval();
};
$("save").onclick = () => fetch("/api/ug/save", { method: "POST", body: JSON.stringify({ stopes, plan, ug, ...dev.payload() }) })
  .then((r) => r.json()).then((r) => { $("msg").textContent = r.error || "Saved: " + r.saved.join(" ; "); });
$("reset").onclick = () => {
  rec();
  stopes = structuredClone(initialStopes); plan = structuredClone(INIT.plan); ug = structuredClone(INIT.ug);
  sel = 0; dev.load(INIT.start_development || INIT.development, INIT.dev_settings); syncParams(); syncStope(); drawAll(); requestEval();
};
function selectDev(i) {
  sel = -1; syncStope(); drawAll(); dev.select(i); if (lastRes) show(lastRes);
}
function surfaceZ(x, y) { // world x, y -> ground (pit) RL from the display grid
  const g = INIT.grid, i = Math.round((x - ox() - g.x0) / g.cell), j = Math.round((y - oy() - g.y0) / g.cell);
  if (i < 0 || j < 0 || i >= g.nx || j >= g.ny) return null;
  return INIT.surface[j * g.nx + i];
}
function nearPoint() { // where new development goes: under the picked stope's floor, else the view centre
  const st = stopes[sel];
  if (st) { const f = frame(st); const k = st.width / 2 / f.sd + 12;
    return [st.x - f.dd.x * k, st.y - f.dd.y * k, st.z - st.height / 2]; }
  return [controls.target.x + ox(), controls.target.y + oy(), controls.target.z + zRef];
}
$("addDrive").onclick = () => { rec(); sel = -1; syncStope(); drawAll(); dev.add("drive", nearPoint()); };
$("addRamp").onclick = () => { rec(); const p = nearPoint(); sel = -1; syncStope(); drawAll(); dev.add("ramp", p); };
$("addShaft").onclick = () => { rec(); const p = nearPoint(); sel = -1; syncStope(); drawAll(); dev.add("shaft", p); };
$("delDev").onclick = () => { rec(); dev.del(); };
$("copyDev").onclick = () => copyDev("beside");
addLoadButton();
addOpenButton();
addReplacePanel().then(() => organisePanel("ug", PANEL_SPEC));
addThemeButton();
decorateToolbar();

// Ctrl+C copies the picked stope or tunnel; Ctrl+V pastes a copy where the mouse points (same depth)
let clip = null, lastPointer = null;
renderer.domElement.addEventListener("pointermove", (e) => { lastPointer = { x: e.clientX, y: e.clientY }; });
renderer.domElement.addEventListener("pointerleave", () => { lastPointer = null; });
function pointerTarget(z) { // plan point under the mouse at level z (world), or null
  if (!lastPointer) return null;
  const r = renderer.domElement.getBoundingClientRect();
  const m = new THREE.Vector2(((lastPointer.x - r.left) / r.width) * 2 - 1, -((lastPointer.y - r.top) / r.height) * 2 + 1);
  const rc = new THREE.Raycaster(); rc.setFromCamera(m, camera);
  const p = new THREE.Vector3();
  return rc.ray.intersectPlane(new THREE.Plane(new THREE.Vector3(0, 0, 1), -(z - zRef)), p) ? [p.x + ox(), p.y + oy()] : null;
}
window.addEventListener("keydown", (e) => {
  if (!(e.ctrlKey || e.metaKey)) return;
  const t = e.target;
  if (t && (t.tagName === "INPUT" && t.type !== "range" && t.type !== "checkbox" || t.tagName === "TEXTAREA" || t.tagName === "SELECT")) return;
  const k = e.key.toLowerCase();
  if (k === "c" && String(window.getSelection() || "").trim()) return;   // text selected: normal copy
  if (k === "c") {
    if (stopes[sel]) clip = { type: "stope", data: structuredClone(stopes[sel]) };
    else if (dev && dev.selected() >= 0) clip = { type: "dev", data: structuredClone(dev.item(dev.selected())) };
    else return;
    e.preventDefault();
    $("msg").textContent = `Copied ${clip.data.name || clip.type} - Ctrl+V pastes it where the mouse points.`;
  } else if (k === "v" && clip) {
    e.preventDefault();
    if (clip.type === "stope") {
      const s0 = clip.data, to = pointerTarget(s0.z) || [s0.x + 30, s0.y];
      rec();
      stopes.push({ ...structuredClone(s0), x: snap(to[0]), y: snap(to[1]), name: newName() });
      sel = stopes.length - 1; if (dev) dev.deselect(); syncStope(); drawAll(); requestEval();
      $("msg").textContent = `Pasted ${stopes[sel].name}.`;
    } else {
      const ref = dev.refPoint(clip.data), to = pointerTarget(ref[2]) || [ref[0] + 30, ref[1]];
      sel = -1; syncStope(); drawAll();
      const name = dev.paste(clip.data, snap(to[0] - ref[0]), snap(to[1] - ref[1]));
      $("msg").textContent = `Pasted ${name}.`;
    }
  }
});
$("copyDevDown").onclick = () => copyDev("level");
$("saveState").onclick = () => {
  const b = $("saveState"), old = b.innerHTML;
  fetch("/api/state/save", { method: "POST", body: JSON.stringify({ stopes, plan, ug, ...dev.payload() }) }).then((r) => r.json()).then((r) => {
    $("msg").textContent = r.error || `Saved into ${r.saved[0]} - kept as version ${r.version} (Load lists all versions)`;
    b.innerHTML = r.error ? "&#9888; Not saved" : "&#10004; Saved"; setTimeout(() => { b.innerHTML = old; }, 1800);
  });
};
$("toggleOre").onclick = () => { oreLayer.toggle(); };
$("oreMode").onclick = () => { oreLayer.setMode(oreLayer.mode() === "dots" ? "blocks" : "dots"); $("oreMode").textContent = oreLayer.mode() === "dots" ? "Show as blocks" : "Show as dots"; };
$("toggleGround").onclick = () => setGround(groundMode + 1);
$("topView").onclick = () => { const st = stopes[sel] || stopes[0]; const c = st ? centre(st) : new THREE.Vector3();
  controls.target.copy(c); camera.position.set(c.x, c.y - 1, c.z + 600); };
$("longView").onclick = () => { // look at the lens face-on, from the hanging wall side
  const st = stopes[sel] || stopes[0]; if (!st) return;
  const f = frame(st), xs = stopes.map(centre), c = xs.reduce((a, b) => a.add(b), new THREE.Vector3()).multiplyScalar(1 / xs.length);
  const span = Math.max(120, ...xs.map((p) => p.distanceTo(c) * 3));
  controls.target.copy(c); camera.position.copy(c).addScaledVector(f.dd, span).add(new THREE.Vector3(0, 0, span * 0.05));
};
const gminSet = (v) => { $("gmin").value = v; $("gmin_n").value = v; buildOre(); };
$("gmin").addEventListener("input", () => gminSet($("gmin").value));
$("gmin_n").addEventListener("change", () => gminSet($("gmin_n").value));

// ------------------------------------------------------------------------------------------ start
fetch("/api/ug/init").then((r) => r.json()).then((init) => {
  if (init.error) { $("msg").textContent = init.error; return; }
  INIT = init;
  stopes = structuredClone(init.stopes); initialStopes = structuredClone(init.start_stopes || init.stopes);
  plan = structuredClone(init.plan); ug = structuredClone(init.ug);
  const zs = init.topo.filter((v) => v !== null);
  zRef = zs.reduce((a, b) => a + b, 0) / zs.length;
  $("pname").textContent = init.name + " · underground";
  $("pinfo").textContent = `${(init.ore.o || []).filter((v) => v === 1).length} ore + ${(init.ore.o || []).filter((v) => v === 0).length} waste blocks shown · Q' ${init.limits.q_prime} · min dip ${init.limits.min_dip}°`;
  $("price_lbl").textContent = `Price ${init.ore.element} (${cur()}/${init.ore.unit === "g/t" ? "oz" : "t"})`;
  const pr = $("commodity_price"); pr.min = 0; pr.max = Math.round(init.plan.commodity_price * 3); pr.step = 1;
  const zmin = Math.min(init.ore.z.reduce((a, b) => Math.min(a, b), Infinity), ...zs), zmax = Math.max(...zs), zr = $("z");
  zr.min = Math.floor(zmin - 100); zr.max = Math.ceil(zmax);
  for (const k of UG_KEYS) bindRow(k, () => ug, (key, v) => { ug[key] = v; syncParams(); requestEval(); });
  for (const k of PLAN_KEYS) bindRow(k, () => plan, (key, v) => { plan[key] = v; syncParams(); requestEval(); });
  for (const k of STOPE_KEYS) bindRow(k, () => stopes[sel], (key, v) => {
    const st = stopes[sel]; if (!st) return;
    if (key === "z") st.z = v;
    else if (key === "height") { const f = frame(st), d = v - st.height; st.height = v; st.x += (f.up.x * d) / 2; st.y += (f.up.y * d) / 2; st.z += d / 2; }
    else st[key] = v;
    syncStope(); drawStope(sel); drawHandles(); requestEval();
  });
  dev = createDevelopment({ scene, camera, $, ox, oy, zRef: () => zRef, surfaceZ, requestEval, snap, STATUS_HEX, hex, mix,
    chip, money, fx, cur, onSelectDev: selectDev, record: rec, mode: () => mode, axisParam: (p0, u) => axisParam(p0, u),
    pillar: () => ug.pillar_min || 6, strike: () => (stopes[0] ? stopes[0].strike : 90) });
  document.querySelectorAll("#modebar button").forEach((b) => b.addEventListener("click", () => setMode(b.dataset.m)));
  dev.wire();
  hist = createHistory({
    get: () => ({ stopes, plan, ug, dev: dev.payload(), sel }),
    set: (s) => {
      stopes = s.stopes; plan = s.plan; ug = s.ug; dev.load(s.dev.development, s.dev.dev_settings);
      sel = Math.min(s.sel, stopes.length - 1); syncParams(); syncStope(); drawAll(); requestEval();
    },
    undoBtn: $("undo"), redoBtn: $("redo"),
  });
  dev.load(init.development, init.dev_settings);
  const db = $("d_bottom"); db.min = Math.floor(zmin - 100); db.max = Math.ceil(zmax);
  syncParams(); syncStope();
  buildGround(); buildOre(); setGround(0); resize();
  drawAll(); setMode("size");
  if (stopes.length) $("longView").onclick(); else { $("msg").textContent = "No starting stopes found - none of the ore below the crown pillar pays."; }
  requestEval();
});
(function loop() { requestAnimationFrame(loop); controls.update(); renderer.render(scene, camera); })();
