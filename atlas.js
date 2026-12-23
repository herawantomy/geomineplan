// GeoMinePlan atlas: a static tour of the package on the synthetic Demo Mine.
// All numbers come from data/atlas.json + data/grids.bin, written by tools/build_site.py (real package runs).
import * as THREE from "three";
import { OrbitControls } from "./vendor/OrbitControls.js";

const $ = (s, r = document) => r.querySelector(s);
const STATUS = { green: "#2e9d4a", yellow: "#e0a800", red: "#d63a2f" };
const GRADE_LIM = [0.2, 0.5, 1, 1.5, 2, 3, 5];
const GRADE_COL = ["#3b4cc0", "#2a9df4", "#22b8a7", "#55c443", "#ffd23f", "#ff9f1c", "#d7191c"];
const DOMAIN_COL = { west: "#4f7cc9", east: "#9b59b6" };
const GEOL_COL = { LENS: "#e8543a", HOST: "#9aa3ad" };
// chart colours per theme (dark is the default; the 3D ground keeps its own colours in both)
const PAL = {
  light: { grid: "#e7edf3", tick: "#5a6b7d", axis: "#9aa8b6", ink: "#17283a", halo: "#fff", blue: "#1f6fb2", red: "#c0392b",
    green: "#2e9d4a", green2: "#2e7d32", orange: "#b4532b", orangeSoft: "#e9b98f", neg: "#c97b63", gray: "#b6bec8", ore: "#e8843a" },
  dark: { grid: "#26364a", tick: "#a9b8c9", axis: "#5f7187", ink: "#e3eaf3", halo: "#151f2c", blue: "#62b0f5", red: "#ff8070",
    green: "#5fd47a", green2: "#6fd07a", orange: "#ec8a55", orangeSoft: "#7b4c33", neg: "#e39a84", gray: "#56667a", ore: "#f39a4c" },
};
const theme = () => (document.documentElement.dataset.theme === "light" ? "light" : "dark");
const C = new Proxy({}, { get: (_, k) => PAL[theme()][k] });

// ------------------------------------------------------------------ formatting
const fmtT = (t) => t == null ? "-" : Math.abs(t) >= 1e6 ? (t / 1e6).toFixed(2) + " Mt" : Math.abs(t) >= 1e3 ? (t / 1e3).toFixed(1) + " kt" : t.toFixed(0) + " t";
const fmtM = (v) => v == null ? "-" : (v < 0 ? "\u2212" : "") + (Math.abs(v) / 1e6).toFixed(Math.abs(v) >= 1e9 ? 0 : 1) + " M";
const fmtOz = (v) => v == null ? "-" : v >= 1e6 ? (v / 1e6).toFixed(2) + " Moz" : (v / 1e3).toFixed(1) + " koz";
const fmtN = (v, d = 0) => v == null ? "-" : Number(v).toLocaleString("en-US", { minimumFractionDigits: d, maximumFractionDigits: d });
const chip = (s) => `<span class="chip ${s}">${s}</span>`;
const kpi = (k, v, s = "") => `<div class="kpi"><div class="k">${k}</div><div class="v">${v}</div>${s ? `<div class="s">${s}</div>` : ""}</div>`;

// ------------------------------------------------------------------ data
const loading = $("#loading");
let D, BUF;
try {
  const [j, b] = await Promise.all([
    fetch(new URL("./data/atlas.json", import.meta.url)).then((r) => { if (!r.ok) throw new Error(r.status); return r.json(); }),
    fetch(new URL("./data/grids.bin", import.meta.url)).then((r) => { if (!r.ok) throw new Error(r.status); return r.arrayBuffer(); }),
  ]);
  D = j; BUF = b;
} catch (e) {
  loading.textContent = "Could not load the demo data (" + e.message + ").";
  throw e;
}
const TYPES = { "<i2": Int16Array, "<u1": Uint8Array, "<u2": Uint16Array, "<i1": Int8Array };
const arr = (ref) => new TYPES[ref[2]](BUF, ref[0], ref[1]);
const CUR = D.currency;

// ------------------------------------------------------------------ three.js scene
const G = D.grid, NX = G.nx, NY = G.ny, CELL = G.cell;
const CX = G.x0 + (NX - 1) * CELL / 2, CY = G.y0 + (NY - 1) * CELL / 2;
const topoZ = Float32Array.from(arr(D.topo), (v) => v / 10);
let ZMIN = Infinity, ZMAX = -Infinity;
for (const v of topoZ) { if (v < ZMIN) ZMIN = v; if (v > ZMAX) ZMAX = v; }
const ZC = 360;
const W = (x, y, z) => new THREE.Vector3(x - CX, z - ZC, -(y - CY));

const host = $("#scene");
let renderer;
try {
  renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
} catch (e) {
  loading.textContent = "This browser cannot show 3D (WebGL is off). The text and numbers below still work.";
}
const scene = new THREE.Scene();
const camera = new THREE.PerspectiveCamera(45, 1, 1, 20000);
let controls = null;
let dirty = true;
const redraw = () => { dirty = true; };
if (renderer) {
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  host.appendChild(renderer.domElement);
  controls = new OrbitControls(camera, renderer.domElement);
  controls.enableDamping = true;
  controls.dampingFactor = 0.12;
  controls.screenSpacePanning = true;
  controls.maxPolarAngle = Math.PI * 0.62;
  controls.minDistance = 40;
  controls.maxDistance = 4000;
  controls.touches = { ONE: THREE.TOUCH.ROTATE, TWO: THREE.TOUCH.DOLLY_PAN };
  controls.autoRotateSpeed = 0.6;
  loading.classList.add("hide");
}
scene.add(new THREE.HemisphereLight(0xffffff, 0x8a7f70, 1.6));
const sun = new THREE.DirectionalLight(0xffffff, 1.6);
sun.position.set(-500, 900, 400);
scene.add(sun);

// terrain: one mesh over the whole topography grid; pits are patches written into its heights
const zNow = new Float32Array(topoZ);
const edgeNow = new Int8Array(NX * NY).fill(-1);
const tGeo = new THREE.BufferGeometry();
const tPos = new Float32Array(NX * NY * 3), tCol = new Float32Array(NX * NY * 3);
for (let j = 0; j < NY; j++) for (let i = 0; i < NX; i++) {
  const k = j * NX + i;
  tPos[3 * k] = G.x0 + i * CELL - CX; tPos[3 * k + 2] = -(G.y0 + j * CELL - CY);
}
const tIdx = new Uint32Array((NX - 1) * (NY - 1) * 6);
let q = 0;
for (let j = 0; j < NY - 1; j++) for (let i = 0; i < NX - 1; i++) {
  const a = j * NX + i, b = a + 1, c = a + NX, d = c + 1;
  tIdx[q++] = a; tIdx[q++] = c; tIdx[q++] = b; tIdx[q++] = b; tIdx[q++] = c; tIdx[q++] = d;
}
tGeo.setAttribute("position", new THREE.BufferAttribute(tPos, 3));
tGeo.setAttribute("color", new THREE.BufferAttribute(tCol, 3));
tGeo.setIndex(new THREE.BufferAttribute(tIdx, 1));
const tMat = new THREE.MeshLambertMaterial({ vertexColors: true, side: THREE.DoubleSide });
const terrain = new THREE.Mesh(tGeo, tMat);
scene.add(terrain);

function setPatch(p) {
  zNow.set(topoZ);
  edgeNow.fill(-1);
  if (p && p.z) {
    const z = arr(p.z), e = p.edge ? arr(p.edge) : null;
    for (let jj = 0; jj < p.ny; jj++) for (let ii = 0; ii < p.nx; ii++) {
      const k = (p.j0 + jj) * NX + p.i0 + ii, s = jj * p.nx + ii;
      zNow[k] = z[s] / 10;
      if (e) edgeNow[k] = e[s];
    }
  }
}

const cA = new THREE.Color(), cB = new THREE.Color(), cTmp = new THREE.Color();
const LOW = new THREE.Color("#a9c79a"), HIGH = new THREE.Color("#d9c99d");
const BERM = new THREE.Color("#e6dccb"), FACE = new THREE.Color("#80868f");
const SH_TOP = new THREE.Color("#f2c27c"), SH_DEEP = new THREE.Color("#b4532b");
// mode: plain (shell by depth), bench (berm/face shading), status (wall flag), domain (geotech domain); fn: edge -> colour
function paintTerrain(mode = "plain", edgeColour = null) {
  for (let j = 0; j < NY; j++) for (let i = 0; i < NX; i++) {
    const k = j * NX + i, zt = topoZ[k], z = zNow[k];
    tPos[3 * k + 1] = z - ZC;
    let col;
    if (z < zt - 0.5) {
      const zl = zNow[j * NX + Math.max(i - 1, 0)], zr = zNow[j * NX + Math.min(i + 1, NX - 1)];
      const zd = zNow[Math.max(j - 1, 0) * NX + i], zu = zNow[Math.min(j + 1, NY - 1) * NX + i];
      const slope = Math.atan(Math.hypot((zr - zl) / (2 * CELL), (zu - zd) / (2 * CELL))) * 180 / Math.PI;
      const st = Math.min(Math.max((slope - 12) / 40, 0), 1);
      if (mode === "bench") col = cA.copy(BERM).lerp(FACE, st);
      else if ((mode === "status" || mode === "domain") && edgeColour && edgeNow[k] >= 0) {
        col = cA.set(edgeColour(edgeNow[k])).lerp(cB.set("#3a3f45"), 0.28 * st);
      } else {
        const t = Math.min(Math.max((zt - z) / 220, 0), 1);
        col = cA.copy(SH_TOP).lerp(SH_DEEP, t).lerp(cB.set("#5d4a3c"), 0.25 * st);
      }
    } else {
      const t = (zt - ZMIN) / (ZMAX - ZMIN);
      col = cA.copy(LOW).lerp(HIGH, t);
      const f = (zt / 10) % 1;
      if (f < 0.07 || f > 0.97) col = cTmp.copy(col).multiplyScalar(0.86);
    }
    tCol[3 * k] = col.r; tCol[3 * k + 1] = col.g; tCol[3 * k + 2] = col.b;
  }
  tGeo.attributes.position.needsUpdate = true;
  tGeo.attributes.color.needsUpdate = true;
  tGeo.computeVertexNormals();
  tGeo.computeBoundingSphere();
  redraw();
}
function groundOpacity(o) {
  tMat.transparent = o < 1; tMat.opacity = o; tMat.depthWrite = o >= 1; tMat.needsUpdate = true;
  terrain.renderOrder = o < 1 ? 2 : 0;
  terrain.visible = o > 0; redraw();
}

// blocks: one instanced box per block above the display grade
const B = D.blocks;
const bI = arr(B.i), bJ = arr(B.j), bK = arr(B.k), bAu = arr(B.au), bF = arr(B.flags);
const bGeo = new THREE.BoxGeometry(B.size * 0.9, B.dz * 0.9, B.size * 0.9);
const bMat = new THREE.MeshLambertMaterial({ transparent: false });
const blockMesh = new THREE.InstancedMesh(bGeo, bMat, B.count);
blockMesh.instanceMatrix.setUsage(THREE.DynamicDrawUsage);
blockMesh.setColorAt(0, new THREE.Color());
scene.add(blockMesh);
const blockXYZ = (n) => [B.origin[0] + bI[n] * B.size, B.origin[1] + bJ[n] * B.size, B.origin[2] + bK[n] * B.dz];
const gradeClass = (g) => { let c = 0; for (let m = 1; m < GRADE_LIM.length; m++) if (g >= GRADE_LIM[m]) c = m; return c; };
const mtx = new THREE.Matrix4();
// filter(n) -> bool, colour(n) -> css colour
function showBlocks(filter, colour, opacity = 1) {
  let c = 0;
  for (let n = 0; n < B.count; n++) {
    if (!filter(n)) continue;
    const [x, y, z] = blockXYZ(n);
    mtx.makeTranslation(x - CX, z - ZC, -(y - CY));
    blockMesh.setMatrixAt(c, mtx);
    blockMesh.setColorAt(c, cTmp.set(colour(n)));
    c++;
  }
  blockMesh.count = c;
  blockMesh.instanceMatrix.needsUpdate = true;
  if (blockMesh.instanceColor) blockMesh.instanceColor.needsUpdate = true;
  bMat.transparent = opacity < 1; bMat.opacity = opacity; bMat.needsUpdate = true;
  blockMesh.visible = c > 0;
  redraw();
  return c;
}
const hideBlocks = () => { blockMesh.visible = false; redraw(); };

// overlays (floor line, wall labels, stopes, development) live in a group that each tab rebuilds
const overlay = new THREE.Group();
scene.add(overlay);
function clearOverlay() {
  for (const o of [...overlay.children]) {
    overlay.remove(o);
    o.traverse((x) => { if (x.geometry) x.geometry.dispose(); if (x.material) { if (x.material.map) x.material.map.dispose(); x.material.dispose(); } });
  }
  redraw();
}
function label(text, colour, pos, size = 22) {
  const cv = document.createElement("canvas");
  cv.width = cv.height = 64;
  const x = cv.getContext("2d");
  x.fillStyle = colour; x.beginPath(); x.arc(32, 32, 28, 0, 7); x.fill();
  x.lineWidth = 4; x.strokeStyle = "#fff"; x.stroke();
  x.fillStyle = colour === STATUS.yellow ? "#3a2a00" : "#fff";
  x.font = "bold 30px system-ui, sans-serif"; x.textAlign = "center"; x.textBaseline = "middle";
  x.fillText(text, 32, 34);
  const sp = new THREE.Sprite(new THREE.SpriteMaterial({ map: new THREE.CanvasTexture(cv), depthTest: false }));
  sp.position.copy(pos); sp.scale.set(size, size, 1); sp.renderOrder = 10;
  return sp;
}
function polyline(pts, colour, closed = false) {
  const v = pts.map((p) => W(p[0], p[1], p[2]));
  if (closed) v.push(v[0].clone());
  const g = new THREE.BufferGeometry().setFromPoints(v);
  const l = new THREE.Line(g, new THREE.LineBasicMaterial({ color: colour, depthTest: false }));
  l.renderOrder = 9;
  return l;
}

// camera
const VIEW0 = { target: [600, 600, 330], r: 400, az: 35, el: 38 };
let view = VIEW0;
function setView(v = view) {
  view = v;
  if (!controls) return;
  const t = W(...v.target);
  const az = v.az * Math.PI / 180, el = v.el * Math.PI / 180;
  const vf = camera.fov * Math.PI / 180, hf = 2 * Math.atan(Math.tan(vf / 2) * camera.aspect);
  const dist = v.r / Math.sin(Math.min(vf, hf) / 2);   // fit a sphere of radius r on any screen shape
  controls.target.copy(t);
  camera.position.set(t.x + dist * Math.cos(el) * Math.sin(az), t.y + dist * Math.sin(el), t.z + dist * Math.cos(el) * Math.cos(az));
  camera.lookAt(t);
  controls.update(); redraw();
}
function zoom(f) {
  if (!controls) return;
  const d = camera.position.clone().sub(controls.target).multiplyScalar(f);
  if (d.length() < controls.minDistance || d.length() > controls.maxDistance) return;
  camera.position.copy(controls.target).add(d); controls.update(); redraw();
}
$("#zin").onclick = () => zoom(0.75);
$("#zout").onclick = () => zoom(1.33);
$("#reset").onclick = () => setView(view);
$("#plan").onclick = () => {
  if (!controls) return;
  const d = camera.position.distanceTo(controls.target);
  camera.position.set(controls.target.x, controls.target.y + d, controls.target.z + 0.01);
  controls.update(); redraw();
};
function resize() {
  if (!renderer) return;
  const w = host.clientWidth, h = host.clientHeight;
  if (!w || !h) return;
  renderer.setSize(w, h, false);
  camera.aspect = w / h; camera.updateProjectionMatrix(); redraw();
}
new ResizeObserver(resize).observe(host);
host.addEventListener("pointerdown", () => $("#hint").remove(), { once: true });
function loop() {
  requestAnimationFrame(loop);
  if (!renderer) return;
  const moved = controls.update();
  if (moved || dirty) { renderer.render(scene, camera); dirty = false; }
}
loop();

// ------------------------------------------------------------------ small SVG charts
function ticks(min, max, n = 5) {
  const span = max - min || 1, raw = span / n, mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((s) => s * mag).find((s) => span / s <= n) || mag * 10;
  const out = [];
  for (let v = Math.ceil(min / step) * step; v <= max + step * 1e-6; v += step) out.push(+v.toFixed(10));
  return out;
}
// opts: {w,h,x:{min,max,fmt,label,log,ticks}, yl:{...}, yr:{...}, series:[{pts,axis,color,kind,width,dash,barw,colors}], vlines:[{x,color,label}]}
let chartN = 0;
function chart(o) {
  const w = o.w || 360, h = o.h || 210, L = 50, R = o.yr ? 46 : 12, T = 12, Bm = 36;
  const ax = (a, px0, px1) => {
    const lg = !!a.log, f = (v) => lg ? Math.log10(v) : v, lo = f(a.min), hi = f(a.max);
    return (v) => px0 + (f(v) - lo) / (hi - lo || 1) * (px1 - px0);
  };
  const X = ax(o.x, L, w - R), YL = ax(o.yl, h - Bm, T), YR = o.yr ? ax(o.yr, h - Bm, T) : null;
  const cid = "cp" + (++chartN);
  let s = `<svg viewBox="0 0 ${w} ${h}" role="img" aria-label="${o.title || "chart"}" font-family="system-ui,sans-serif" font-size="10">` +
    `<defs><clipPath id="${cid}"><rect x="${L}" y="${T - 2}" width="${w - R - L}" height="${h - Bm - T + 2}"/></clipPath></defs>`;
  const xt = o.x.ticks || (o.x.log ? [] : ticks(o.x.min, o.x.max, 6));
  const ylt = o.yl.ticks || ticks(o.yl.min, o.yl.max, 5);
  for (const v of ylt) s += `<line x1="${L}" x2="${w - R}" y1="${YL(v)}" y2="${YL(v)}" stroke="${C.grid}"/><text x="${L - 4}" y="${YL(v) + 3}" text-anchor="end" fill="${C.tick}">${(o.yl.fmt || String)(v)}</text>`;
  if (o.yr) for (const v of (o.yr.ticks || ticks(o.yr.min, o.yr.max, 5))) s += `<text x="${w - R + 4}" y="${YR(v) + 3}" fill="${o.yr.color || C.tick}">${(o.yr.fmt || String)(v)}</text>`;
  for (const v of xt) s += `<line x1="${X(v)}" x2="${X(v)}" y1="${h - Bm}" y2="${h - Bm + 4}" stroke="${C.axis}"/><text x="${X(v)}" y="${h - Bm + 14}" text-anchor="middle" fill="${C.tick}">${(o.x.fmt || String)(v)}</text>`;
  s += `<line x1="${L}" x2="${w - R}" y1="${h - Bm}" y2="${h - Bm}" stroke="${C.axis}"/>`;
  if (o.x.label) s += `<text x="${(L + w - R) / 2}" y="${h - 6}" text-anchor="middle" fill="${C.ink}" font-size="11">${o.x.label}</text>`;
  if (o.yl.label) s += `<text x="10" y="${(T + h - Bm) / 2}" transform="rotate(-90 10 ${(T + h - Bm) / 2})" text-anchor="middle" fill="${o.yl.color || C.ink}" font-size="11">${o.yl.label}</text>`;
  if (o.yr && o.yr.label) s += `<text x="${w - 6}" y="${(T + h - Bm) / 2}" transform="rotate(90 ${w - 6} ${(T + h - Bm) / 2})" text-anchor="middle" fill="${o.yr.color || C.ink}" font-size="11">${o.yr.label}</text>`;
  s += `<g clip-path="url(#${cid})">`;
  for (const se of o.series) {
    const Y = se.axis === "r" ? YR : YL;
    if (se.kind === "bar") {
      const bw = se.barw || 8;
      se.pts.forEach((p, n) => { const y0 = Y(Math.max(se.base ?? 0, (se.axis === "r" ? o.yr : o.yl).min)); const y1 = Y(p[1]);
        s += `<rect x="${X(p[0]) - bw / 2}" y="${Math.min(y0, y1)}" width="${bw}" height="${Math.abs(y0 - y1)}" fill="${se.colors ? se.colors[n] : se.color}" opacity="${se.opacity ?? 0.85}"/>`; });
    } else if (se.kind === "dots") {
      se.pts.forEach((p, n) => { s += `<circle cx="${X(p[0])}" cy="${Y(p[1])}" r="${se.r || 3.5}" fill="${se.colors ? se.colors[n] : se.color}" stroke="${C.halo}" stroke-width="1"/>`; });
    } else {
      s += `<polyline fill="none" stroke="${se.color}" stroke-width="${se.width || 2}" ${se.dash ? `stroke-dasharray="${se.dash}"` : ""} points="${se.pts.map((p) => `${X(p[0]).toFixed(1)},${Y(p[1]).toFixed(1)}`).join(" ")}"/>`;
    }
  }
  s += "</g>";
  for (const v of o.vlines || []) s += `<line x1="${X(v.x)}" x2="${X(v.x)}" y1="${T}" y2="${h - Bm}" stroke="${v.color}" stroke-width="${v.width || 1.5}" ${v.dash ? `stroke-dasharray="${v.dash}"` : ""}/>` + (v.label ? `<text x="${X(v.x) + 3}" y="${T + 10 + (v.dy || 0)}" fill="${v.color}" font-size="10">${v.label}</text>` : "");
  for (const p of o.marks || []) s += `<circle cx="${X(p.x)}" cy="${(p.axis === "r" ? YR : YL)(p.y)}" r="${p.r || 6}" fill="${p.color}" stroke="${C.halo}" stroke-width="2"/>`;
  return s + "</svg>";
}

// ------------------------------------------------------------------ UI helpers
const panel = $("#panel"), legend = $("#legend");
function slider(id, labelText, n, value) {
  return `<div class="ctl"><label for="${id}"><span>${labelText}</span><span class="v" id="${id}_v"></span></label>` +
    `<input type="range" id="${id}" min="0" max="${n - 1}" step="1" value="${value}"></div>`;
}
function toggles(id, opts, value) {
  return `<div class="toggles" id="${id}" role="group">${opts.map(([k, t]) => `<button data-k="${k}" aria-pressed="${k === value}">${t}</button>`).join("")}</div>`;
}
function onToggle(id, fn) {
  const g = $("#" + id);
  g.addEventListener("click", (e) => {
    const b = e.target.closest("button"); if (!b) return;
    for (const x of g.children) x.setAttribute("aria-pressed", x === b);
    fn(b.dataset.k);
  });
}
const legendRows = (rows, title = "") => (title ? `<div><b>${title}</b></div>` : "") + rows.map(([c, t]) => `<div class="row"><span class="sw" style="background:${c}"></span>${t}</div>`).join("");
const gradeLegend = () => legendRows(GRADE_LIM.map((g, n) => [GRADE_COL[n], n < GRADE_LIM.length - 1 ? `${g} - ${GRADE_LIM[n + 1]} g/t` : `&ge; ${g} g/t`]), "Gold grade");

// ------------------------------------------------------------------ tabs
const TABS = [];

// 1 block model ---------------------------------------------------------------
TABS.push({
  id: "blocks", title: "Block model", view: { target: [600, 600, 330], r: 330, az: 35, el: 34 },
  enter() {
    const gt = D.grade_tonnage, cuts = gt.map((r) => r.cutoff);
    const c0 = Math.max(0, cuts.findIndex((c) => c >= 0.5));
    panel.innerHTML = `<h2>1 &middot; Block model and topography</h2>
      <div class="controls">${slider("cut", "Cut-off grade", cuts.length, c0)}
        ${toggles("bcol", [["grade", "Grade"], ["geol", "Geology"], ["dom", "Geotech domain"]], "grade")}
        ${toggles("gnd", [["see", "Ground see-through"], ["solid", "Ground solid"], ["off", "No ground"]], "see")}</div>
      <div class="kpis" id="k1"></div>
      <div class="chart"><div id="c1"></div><div class="cap">Grade-tonnage curve of the Demo Mine block model (blocks below the ground surface).</div></div>
      <p class="lead">GeoMinePlan starts from a <b>block model</b> (a 3D grid of rock blocks, each with a density and a grade) and a <b>topography</b> (the ground surface).</p>
      <p>The demo is a made-up gold-silver mine: a lens that strikes north and dips 60&deg; east under a hill. ${fmtN(B.total_blocks)} blocks of ${B.size} m; here you see the ${fmtN(B.count)} blocks of ${B.min_grade} g/t or more.</p>
      <p>Move the <b>cut-off</b> to see how tonnes fall and grade rises. At the demo prices and costs a block pays for processing and G&amp;A from <b>${D.breakeven_cutoff.toFixed(2)} g/t</b> (the marginal cut-off the package uses to call a block ore).</p>
      <p class="note">Your own model: CSV (one row per block) or a .DAT block model file, with a CSV, .asc, DXF or .tridb topography.</p>`;
    let colour = "grade";
    const update = () => {
      const n = +$("#cut").value, r = gt[n], cut = r.cutoff;
      $("#cut_v").textContent = cut.toFixed(1) + " g/t";
      const col = colour === "grade" ? (m) => GRADE_COL[gradeClass(bAu[m] / 1000)]
        : colour === "geol" ? (m) => (bF[m] & 2 ? GEOL_COL.LENS : GEOL_COL.HOST) : (m) => (bF[m] & 1 ? DOMAIN_COL.east : DOMAIN_COL.west);
      const shown = showBlocks((m) => bAu[m] / 1000 >= cut - 1e-9, col);
      legend.innerHTML = colour === "grade" ? gradeLegend() : colour === "geol" ? legendRows([[GEOL_COL.LENS, "ore lens"], [GEOL_COL.HOST, "host rock"]], "Geology")
        : legendRows([[DOMAIN_COL.west, "west domain"], [DOMAIN_COL.east, "east domain"]], "Geotech domain");
      $("#k1").innerHTML = kpi("Blocks shown", fmtN(shown)) + kpi("Tonnes above cut-off", fmtT(r.tonnes)) + kpi("Mean grade", r.grade.toFixed(2) + " g/t") + kpi("Contained gold", fmtOz(r.oz));
      const tmax = gt[0].tonnes / 1e6;
      $("#c1").innerHTML = chart({
        title: "grade-tonnage", x: { min: cuts[0], max: cuts[cuts.length - 1], label: "Cut-off grade (g/t Au)", fmt: (v) => v.toFixed(1) },
        yl: { min: 0, max: Math.ceil(tmax / 5) * 5, label: "Tonnes (Mt)", color: C.blue },
        yr: { min: 0, max: Math.ceil(gt[gt.length - 1].grade + 0.5), label: "Mean grade (g/t)", color: C.red, fmt: (v) => v.toFixed(0) },
        series: [{ pts: gt.map((g) => [g.cutoff, g.tonnes / 1e6]), color: C.blue }, { pts: gt.map((g) => [g.cutoff, g.grade]), color: C.red, axis: "r", dash: "5 3" }],
        vlines: [{ x: cut, color: C.ink, label: "cut-off" }, { x: D.breakeven_cutoff, color: C.green, dash: "3 3", label: "break-even", dy: 12 }],
        marks: [{ x: cut, y: r.tonnes / 1e6, color: C.blue }],
      });
    };
    setPatch(null); paintTerrain(); groundOpacity(0.35);
    $("#cut").oninput = update;
    onToggle("bcol", (k) => { colour = k; update(); });
    onToggle("gnd", (k) => groundOpacity(k === "see" ? 0.35 : k === "solid" ? 1 : 0));
    update();
  },
});

// 2 optimiser -----------------------------------------------------------------
TABS.push({
  id: "opt", title: "Pit optimiser", view: { target: [600, 610, 400], r: 420, az: 25, el: 40 },
  enter() {
    const O = D.optimiser, S = O.shells;
    panel.innerHTML = `<h2>2 &middot; Pit optimisation</h2>
      <div class="controls">${slider("sh", "Shell", S.length, O.best)}
        ${toggles("shb", [["best", "Go to the best shell"]], "")}</div>
      <div class="kpis" id="k2"></div>
      <div class="chart"><div id="c2"></div><div class="cap">Nested shells from the exact optimiser: value at the base price (line) and ore tonnes (bars) by revenue factor.</div></div>
      <p class="lead">The optimiser finds the pit that makes the most money, <b>exactly</b>.</p>
      <p>The block model is put on a grid of cells (${O.grid}). Every cell gets its cash value, and the overall slope (${O.settings.slope}&deg;) becomes rules such as "this cell can only be mined if the cells above it are mined". The best pit is the maximum-value closure of that graph, solved as a minimum cut: the same problem Lerchs-Grossmann and pseudoflow solve.</p>
      <p>Each <b>shell</b> is the best pit at a <b>revenue factor</b> (the gold price times that factor). Small shells hold the richest ore; past the peak, a bigger pit only adds waste. Move the slider to step through the ${S.length} nested shells.</p>`;
    const update = () => {
      const n = +$("#sh").value, s = S[n];
      $("#sh_v").textContent = `${n + 1} of ${S.length} \u00b7 RF ${s.rf.toFixed(2)} (${fmtN(s.price)} ${CUR}/oz)`;
      setPatch(s.patch); paintTerrain("plain");
      $("#k2").innerHTML = kpi("Ore", fmtT(s.ore_t)) + kpi("Grade", s.grade.toFixed(2) + " g/t") + kpi("Waste", fmtT(s.waste_t))
        + kpi("Strip ratio", s.strip_ratio.toFixed(2)) + kpi("Value at base price", fmtM(s.value) + " " + CUR, n === O.best ? "best shell" : `best is shell ${O.best + 1}`)
        + kpi("Contained gold", fmtOz(s.metal_oz));
      const vmax = Math.max(...S.map((x) => x.value)) / 1e6, omax = Math.max(...S.map((x) => x.ore_t)) / 1e6;
      $("#c2").innerHTML = chart({
        title: "profit curve", x: { min: S[0].rf - 0.05, max: S[S.length - 1].rf + 0.05, label: "Revenue factor", fmt: (v) => v.toFixed(1), ticks: S.filter((_, k) => k % 2 === 0).map((x) => x.rf) },
        yl: { min: Math.floor(S[0].value / 1e8) * 100, max: Math.ceil(vmax / 100) * 100, label: `Value (M ${CUR})`, color: C.blue },
        yr: { min: 0, max: Math.ceil(omax / 5) * 5, label: "Ore (Mt)", color: C.orange },
        series: [{ kind: "bar", axis: "r", pts: S.map((x) => [x.rf, x.ore_t / 1e6]), colors: S.map((_, k) => (k === n ? C.orange : C.orangeSoft)), barw: 14 },
          { pts: S.map((x) => [x.rf, x.value / 1e6]), color: C.blue }, { kind: "dots", pts: S.map((x) => [x.rf, x.value / 1e6]), color: C.blue }],
        marks: [{ x: s.rf, y: s.value / 1e6, color: C.ink }],
      });
      legend.innerHTML = legendRows([["#f2c27c", "shallow part of the shell"], ["#b4532b", "deep part"]], "Pit shell");
    };
    hideBlocks(); groundOpacity(1);
    $("#sh").oninput = update;
    onToggle("shb", () => { $("#sh").value = O.best; update(); });
    update();
  },
});

// 3 shell to design -----------------------------------------------------------
TABS.push({
  id: "design", title: "Shell to design", view: { target: [600, 610, 400], r: 400, az: 200, el: 42 },
  enter() {
    const SD = D.shell_design, C = SD.cases, sh = SD.shell_totals;
    const bat = [...new Set(C.map((c) => c.batter))], ber = [...new Set(C.map((c) => c.berm))];
    panel.innerHTML = `<h2>3 &middot; From shell to design</h2>
      <div class="controls">${slider("bat", "Batter (bench face) angle", bat.length, bat.indexOf(65))}
        ${slider("ber", "Berm width", ber.length, ber.indexOf(6))}
        ${toggles("road", [["20", "Road 20 m"], ["0", "No road"]], "20")}
        ${toggles("vw", [["design", "Design"], ["shell", "Shell"]], "design")}</div>
      <div class="kpis" id="k3"></div>
      <div class="tbl-wrap" id="t3"></div>
      <p class="lead">A shell is a stepped outline of cells; a mine needs <b>benches</b>, <b>berms</b> and a <b>road</b>.</p>
      <p>GeoMinePlan designs the pit bench by bench from the shell at revenue factor ${SD.rf.toFixed(2)}: at each ${SD.bench_height} m bench floor the outline follows the shell, parts narrower than the ${SD.min_width} m minimum mining width are widened, each bench holds the one below plus a face and a berm, and a spiral road (${SD.ramp_grade} % grade) runs down the walls in place of the berm where it passes.</p>
      <p>The <b>inter-ramp angle</b> follows from the bench height, batter and berm: atan(H / (H / tan(batter) + berm)). Steeper batters and narrower berms give a steeper wall, less waste and more risk.</p>
      <p>The shell was optimised at a ${D.optimiser.settings.slope}&deg; overall slope, so a design with a flatter wall (and a road) takes more waste than its shell: match the optimiser slope to the design you can build.</p>
      <p class="note">Save the design as a grid CSV, .tridb, DXF or OBJ wireframe from the app.</p>`;
    let road = "20", vw = "design";
    const update = () => {
      const b = bat[+$("#bat").value], m = ber[+$("#ber").value];
      $("#bat_v").textContent = b + "\u00b0"; $("#ber_v").textContent = m + " m";
      const c = C.find((x) => x.batter === b && x.berm === m && String(x.ramp) === road), t = c.totals;
      setPatch(vw === "design" ? c.patch : D.optimiser.shells[SD.shell_index].patch);
      paintTerrain(vw === "design" ? "bench" : "plain");
      legend.innerHTML = vw === "design" ? legendRows([["#e6dccb", "berm / road (flat)"], ["#80868f", "bench face (steep)"]], "Pit design") : legendRows([["#f2c27c", "optimiser shell"]], "Pit shell");
      $("#k3").innerHTML = kpi("Inter-ramp angle", c.info.inter_ramp_deg.toFixed(1) + "\u00b0") + kpi("Benches", c.info.benches) + kpi("Road", fmtN(c.info.road_m) + " m")
        + kpi("Ore vs shell", ((t.ore_t / sh.ore_t - 1) * 100).toFixed(1) + " %") + kpi("Waste vs shell", ((t.waste_t / sh.waste_t - 1) * 100).toFixed(1) + " %") + kpi("Design margin", fmtM(t.margin) + " " + CUR);
      const row = (k, f) => `<tr><td>${k}</td><td>${f(sh)}</td><td>${f(t)}</td></tr>`;
      $("#t3").innerHTML = `<table><tr><th></th><th>Shell</th><th>Design</th></tr>${row("Ore", (x) => fmtT(x.ore_t))}${row("Grade (g/t)", (x) => x.grade.toFixed(2))}${row("Waste", (x) => fmtT(x.waste_t))}${row("Strip ratio", (x) => x.strip_ratio.toFixed(2))}${row(`Margin (M ${CUR})`, (x) => fmtM(x.margin))}</table>`;
    };
    hideBlocks(); groundOpacity(1);
    $("#bat").oninput = update; $("#ber").oninput = update;
    onToggle("road", (k) => { road = k; update(); });
    onToggle("vw", (k) => { vw = k; update(); });
    update();
  },
});

// 4 wall flags ----------------------------------------------------------------
TABS.push({
  id: "walls", title: "Wall safety", view: { target: [600, 605, 360], r: 380, az: 20, el: 55 },
  enter() {
    const WL = D.walls, C = WL.cases;
    const bat = [...new Set(C.map((c) => c.batter))], ber = [...new Set(C.map((c) => c.berm))];
    const gtx = Object.entries(D.geotech).map(([k, g]) => `<tr><td>${k === "default" ? "default (west)" : k}</td><td>${g.batter_max}\u00b0</td><td>${g.ira_max}\u00b0</td><td>${g.overall_max}\u00b0</td><td>${g.berm_min} m</td></tr>`).join("");
    panel.innerHTML = `<h2>4 &middot; Wall safety flags</h2>
      <div class="controls">${slider("wb", "Batter angle", bat.length, bat.indexOf(65))}${slider("wm", "Berm width", ber.length, ber.indexOf(6))}
        ${toggles("wc", [["status", "Wall flag"], ["domain", "Geotech domain"]], "status")}</div>
      <div class="kpis" id="k4"></div>
      <div class="tbl-wrap" id="t4"></div>
      <p class="lead">Every wall gets a <b>red / yellow / green</b> flag.</p>
      <p>Each edge of the pit floor is one wall. GeoMinePlan checks its batter, inter-ramp and overall angle and its berm against the limits of the <b>geotechnical domain</b> it is cut in (yellow within ${WL.tolerance_deg}&deg; below a limit, red above it; berms up to ${Math.round(WL.tolerance_berm * 100)} % narrow are yellow). It also checks if the ground behind the wall pays: within ${Math.round(WL.margin_yellow * 100)} % of break-even is yellow, losing money is red. The wall shows the worse of the two.</p>
      <p>Try a 75&deg; batter: the east walls go red on safety, because the east domain allows only 70&deg;.</p>
      <div class="tbl-wrap"><table><tr><th>Domain</th><th>Batter max</th><th>Inter-ramp max</th><th>Overall max</th><th>Berm min</th></tr>${gtx}</table></div>
      <p class="note">Design: the demo floor polygon at RL ${WL.floor_rl}, ${WL.bench_height} m benches, ${WL.ramp_width} m spiral road. In the app you drag the floor corners and walls; every drag re-evaluates in well under a second.</p>`;
    let mode = "status";
    const update = () => {
      const b = bat[+$("#wb").value], m = ber[+$("#wm").value];
      $("#wb_v").textContent = b + "\u00b0"; $("#wm_v").textContent = m + " m";
      const c = C.find((x) => x.batter === b && x.berm === m), s = c.summary;
      setPatch(c.patch);
      paintTerrain(mode, (e) => (mode === "status" ? STATUS[c.walls[e].status] : DOMAIN_COL[c.walls[e].domain] || "#888"));
      clearOverlay();
      overlay.add(polyline(WL.floor.map((p) => [p[0], p[1], WL.floor_rl + 0.5]), 0x17283a, true));
      for (const w of c.walls) overlay.add(label(String(w.wall), mode === "status" ? STATUS[w.status] : DOMAIN_COL[w.domain], W((w.x0 + w.x1) / 2, (w.y0 + w.y1) / 2, WL.floor_rl + 30), 30));
      legend.innerHTML = mode === "status" ? legendRows([[STATUS.green, "safe and paying"], [STATUS.yellow, "marginal"], [STATUS.red, "unsafe or losing"]], "Wall flag")
        : legendRows([[DOMAIN_COL.west, "west domain"], [DOMAIN_COL.east, "east domain"]], "Geotech domain");
      $("#k4").innerHTML = kpi("Inter-ramp angle", c.ira.toFixed(1) + "\u00b0") + kpi("Walls", `<span style="color:${STATUS.green}">${s.walls_green}</span> / <span style="color:${STATUS.yellow}">${s.walls_yellow}</span> / <span style="color:${STATUS.red}">${s.walls_red}</span>`, "green / yellow / red")
        + kpi("Pit EBITDA", fmtM(s.ebitda) + " " + CUR, `ore ${fmtT(s.ore_t)}, strip ${s.strip_ratio.toFixed(2)}`);
      const lim = (v, mx, d = 1) => `${v.toFixed(d)} / ${mx}`;
      $("#t4").innerHTML = `<table><tr><th>Wall</th><th>Domain</th><th>Inter-ramp / max</th><th>Overall / max</th><th>Batter / max</th><th>Margin</th><th>Safety</th><th>Pays?</th><th>Flag</th></tr>` +
        c.walls.map((w) => `<tr><td>${w.wall}</td><td class="l">${w.domain}</td><td>${lim(w.ira, w.ira_max)}</td><td>${lim(w.overall, w.overall_max)}</td><td>${lim(w.batter, w.batter_max, 0)}</td><td>${fmtM(w.margin)}</td><td>${chip(w.safety)}</td><td>${chip(w.productivity)}</td><td>${chip(w.status)}</td></tr>`).join("") + "</table>";
    };
    hideBlocks(); groundOpacity(1);
    $("#wb").oninput = update; $("#wm").oninput = update;
    onToggle("wc", (k) => { mode = k; update(); });
    update();
  },
});

// 5 underground ---------------------------------------------------------------
TABS.push({
  id: "ug", title: "Underground stopes", view: { target: [555, 615, 250], r: 170, az: 120, el: 18 },
  enter() {
    const U = D.underground, ML = U.mathews_lines;
    const li = U.lengths.indexOf(U.default_length), qi = U.q_primes.indexOf(U.default_q);
    panel.innerHTML = `<h2>5 &middot; Underground stopes</h2>
      <div class="controls">${slider("ul", "Stope length along strike", U.lengths.length, li)}${slider("uq", "Rock quality Q'", U.q_primes.length, qi)}
        ${toggles("ug_g", [["see", "Ground see-through"], ["off", "No ground"]], "see")}
        ${toggles("ug_d", [["on", "Development"], ["off", "No development"]], "on")}</div>
      <div class="kpis" id="k5"></div>
      <div class="chart"><div id="c5"></div><div class="cap">Mathews stability graph: every stope wall and back (dots) against the stable and caving lines.</div></div>
      <div class="tbl-wrap" id="t5"></div>
      <p class="lead">Below the pit, the package seeds <b>stopes</b> on the richest lens: a plane fitted to the lens gives strike and dip, the lens is cut into panels with rib and sill pillars, and the best-paying panels are kept. A decline from the pit floor, level drives, crosscuts and a ventilation raise give access.</p>
      <p>Each wall of a stope is coloured by the <b>Mathews stability graph</b>: its hydraulic radius (area / perimeter) against limits from the stability number N' = Q' &times; A &times; B &times; C. Longer stopes and poorer rock (lower Q') move the dots up and left, from stable (green) through "needs support" (yellow) to caving (red).</p>
      <p>Pillars are checked too: crown pillar to the pit (min ${U.params.crown_pillar_min} m) and rib pillars between stopes (min ${U.params.pillar_min} m). Stretch the stopes to 30 m and they run into each other.</p>
      <p class="note">The Mathews lines are approximate fits to the published graph; use your own calibrated lines (project file, <code>underground:</code>).</p>`;
    let dev = true;
    const update = () => {
      const c = U.cases[+$("#ul").value], qv = U.q_primes[+$("#uq").value], r = c.by_q[+$("#uq").value], s = r.summary;
      $("#ul_v").textContent = c.length + " m"; $("#uq_v").textContent = qv;
      clearOverlay();
      const faces = { fw: [0, 1, 2, 3], hw: [4, 5, 6, 7], end: [0, 3, 7, 4], end2: [1, 5, 6, 2], back: [3, 2, 6, 7], floor: [0, 4, 5, 1] };
      c.corners.forEach((cn, n) => {
        const name = r.stopes[n].stope, sf = r.surfaces[name];
        const pos = [], col = [];
        for (const [f, idx] of Object.entries(faces)) {
          const key = f === "end2" ? "end" : f, st = sf[key] ? sf[key].status : null;
          cTmp.set(st ? STATUS[st] : "#9aa3ad");
          const v = idx.map((k) => W(...cn[k]));
          for (const t of [0, 1, 2, 0, 2, 3]) { pos.push(v[t].x, v[t].y, v[t].z); col.push(cTmp.r, cTmp.g, cTmp.b); }
        }
        const g = new THREE.BufferGeometry();
        g.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3));
        g.setAttribute("color", new THREE.Float32BufferAttribute(col, 3));
        g.computeVertexNormals();
        overlay.add(new THREE.Mesh(g, new THREE.MeshLambertMaterial({ vertexColors: true, side: THREE.DoubleSide })));
        const e = new THREE.LineSegments(new THREE.EdgesGeometry(g), new THREE.LineBasicMaterial({ color: r.stopes[n].status === "red" ? 0xd63a2f : 0x223344 }));
        overlay.add(e);
      });
      if (dev) U.dev.forEach((it, n) => {
        const pts = it.path.map((p) => W(...p));
        if (pts.length < 2) return;
        const curve = new THREE.CatmullRomCurve3(pts, false, "catmullrom", 0);
        const tube = new THREE.TubeGeometry(curve, Math.max(8, pts.length * 4), it.kind === "shaft" ? 2.5 : 2.6, 6, false);
        overlay.add(new THREE.Mesh(tube, new THREE.MeshLambertMaterial({ color: c.dev_status[n] === "green" ? "#5b6f86" : STATUS[c.dev_status[n]] })));
      });
      legend.innerHTML = legendRows([[STATUS.green, "stable"], [STATUS.yellow, "needs support"], [STATUS.red, "caving"], ["#5b6f86", "development (ok)"]], "Stope walls");
      const after = s.ebitda - c.dev_summary.net_cost;
      $("#k5").innerHTML = kpi("Stopes", s.stopes, `<span style="color:${STATUS.green}">${s.green}</span> / <span style="color:${STATUS.yellow}">${s.yellow}</span> / <span style="color:${STATUS.red}">${s.red}</span> green / yellow / red`)
        + kpi("Mined", fmtT(s.mined_t), s.grade.toFixed(2) + " g/t") + kpi("Stope EBITDA", fmtM(s.ebitda) + " " + CUR)
        + kpi("Development", fmtN(c.dev_summary.total_m) + " m", "net " + fmtM(c.dev_summary.net_cost) + " " + CUR) + kpi("After development", fmtM(after) + " " + CUR);
      const pts = [], cols = [];
      for (const st of r.stopes) for (const [k, v] of Object.entries(r.surfaces[st.stope])) { pts.push([v.n_prime, v.hr]); cols.push(STATUS[v.status]); }
      const ymax = Math.ceil(Math.max(12, ...pts.map((p) => p[1] * 1.6)) / 4) * 4;
      $("#c5").innerHTML = chart({
        title: "Mathews stability graph", x: { min: 0.1, max: 1000, log: true, label: "Stability number N'", ticks: [0.1, 1, 10, 100, 1000] },
        yl: { min: 0, max: ymax, label: "Hydraulic radius (m)" },
        series: [{ pts: ML.n.map((v, k) => [v, ML.stable[k]]), color: STATUS.green }, { pts: ML.n.map((v, k) => [v, ML.cave[k]]), color: STATUS.red, dash: "5 3" },
          { kind: "dots", pts, colors: cols, r: 4 }],
      });
      $("#t5").innerHTML = `<table><tr><th>Stope</th><th>Mined</th><th>Grade</th><th>Crown</th><th>Rib pillar</th><th>Margin</th><th>Safety</th><th>Flag</th></tr>` +
        r.stopes.map((x) => `<tr><td>${x.stope}</td><td>${fmtT(x.mined_t)}</td><td>${x.grade.toFixed(2)}</td><td>${x.crown_m.toFixed(0)} m</td><td>${x.pillar_m == null ? "-" : x.pillar_m < 0 ? "overlap" : x.pillar_m.toFixed(1) + " m"}</td><td>${fmtM(x.margin)}</td><td>${chip(x.safety)}</td><td>${chip(x.status)}</td></tr>`).join("") + "</table>";
    };
    hideBlocks();
    setPatch(U.pit_patch); paintTerrain("plain"); groundOpacity(0.3);
    $("#ul").oninput = update; $("#uq").oninput = update;
    onToggle("ug_g", (k) => groundOpacity(k === "see" ? 0.3 : 0));
    onToggle("ug_d", (k) => { dev = k === "on"; update(); });
    update();
  },
});

// 6 money ---------------------------------------------------------------------
TABS.push({
  id: "money", title: "Money", view: { target: [600, 605, 380], r: 400, az: -30, el: 38 },
  enter() {
    const M = D.money;
    panel.innerHTML = `<h2>6 &middot; Tonnes, margin and EBITDA</h2>
      <div class="controls">${slider("mf", "Pit floor RL", M.floors.length, M.floors.indexOf(300))}${slider("mp", "Gold price", M.prices.length, M.prices.indexOf(D.price))}</div>
      <div class="kpis" id="k6"></div>
      <div class="chart"><div id="c6a"></div><div class="cap">From revenue to EBITDA for the pit on screen (M ${CUR}).</div></div>
      <div class="chart"><div id="c6b"></div><div class="cap">Per bench: ore (orange) and waste (grey) tonnes; the line is the bench margin.</div></div>
      <p class="lead">Does it pay? Every design shows its <b>tonnes, grade, revenue, costs, margin and EBITDA</b>.</p>
      <p>Revenue = gold &times; price &times; ${Math.round(D.commodity.recovery * 100)} % recovery &times; (1 &minus; ${Math.round(D.commodity.selling_cost * 100)} % selling cost). Mining costs ${D.plan.mining_cost_ore} ${CUR}/t ore and ${D.plan.mining_cost_waste} ${CUR}/t waste plus ${D.plan.mining_cost_per_bench} ${CUR}/t for every bench of depth; processing ${D.plan.processing_cost} and G&amp;A ${D.plan.ga_cost} ${CUR}/t ore. ${Math.round(D.plan.dilution * 100)} % dilution and ${Math.round(D.plan.mining_recovery * 100)} % mining recovery.</p>
      <p>Deepen the floor and the pit takes more ore but much more waste; drop the price and fewer blocks pay, so ore turns into waste. EBITDA = margin &minus; royalty &minus; other ore cost &minus; fixed cost (all 0 in the demo; no capital, tax or discounting).</p>
      <p class="note">The demo prices and costs are placeholders: set your own.</p>`;
    const update = () => {
      const fi = +$("#mf").value, pi = +$("#mp").value, r = M.cases[fi][pi], s = r.summary;
      $("#mf_v").textContent = "RL " + M.floors[fi] + " m"; $("#mp_v").textContent = fmtN(M.prices[pi]) + " " + CUR + "/oz";
      setPatch(M.geometry[fi]); paintTerrain("plain");
      $("#k6").innerHTML = kpi("Ore", fmtT(s.ore_t), s.grade.toFixed(2) + " g/t") + kpi("Waste", fmtT(s.waste_t), "strip ratio " + s.strip_ratio.toFixed(2))
        + kpi("Revenue", fmtM(s.revenue) + " " + CUR) + kpi("EBITDA", fmtM(s.ebitda) + " " + CUR, (s.ebitda_margin_pct ?? 0).toFixed(1) + " % of revenue")
        + kpi("Cost per t ore", fmtN(s.cost_per_t_ore, 1) + " " + CUR) + kpi("Pit depth", fmtN(s.pit_depth_m) + " m");
      // waterfall
      const steps = [["Revenue", s.revenue], ["Mining", -s.mining_cost], ["Processing", -s.processing_cost], ["G&A", -s.ga_cost]];
      const w = 360, h = 200, L = 50, Rr = 10, T = 12, Bm = 30, top = Math.max(s.revenue, 1) / 1e6, bot = Math.min(0, s.ebitda / 1e6);
      const Y = (v) => T + (top - v) / (top - bot || 1) * (h - T - Bm);
      const bw = (w - L - Rr) / 5;
      let svg = `<svg viewBox="0 0 ${w} ${h}" font-family="system-ui,sans-serif" font-size="10">`;
      for (const v of ticks(bot, top, 4)) svg += `<line x1="${L}" x2="${w - Rr}" y1="${Y(v)}" y2="${Y(v)}" stroke="${C.grid}"/><text x="${L - 4}" y="${Y(v) + 3}" text-anchor="end" fill="${C.tick}">${v}</text>`;
      let run = 0;
      steps.forEach(([k, v], n) => {
        const a = run / 1e6, b = (run + v) / 1e6; run += v;
        svg += `<rect x="${L + n * bw + 6}" y="${Y(Math.max(a, b))}" width="${bw - 12}" height="${Math.max(1, Math.abs(Y(a) - Y(b)))}" fill="${v >= 0 ? C.blue : C.neg}"/>`
          + `<text x="${L + n * bw + bw / 2}" y="${h - Bm + 12}" text-anchor="middle" fill="${C.ink}">${k}</text>`;
      });
      svg += `<rect x="${L + 4 * bw + 6}" y="${Y(Math.max(0, s.ebitda / 1e6))}" width="${bw - 12}" height="${Math.max(1, Math.abs(Y(0) - Y(s.ebitda / 1e6)))}" fill="${s.ebitda >= 0 ? STATUS.green : STATUS.red}"/>`
        + `<text x="${L + 4.5 * bw}" y="${h - Bm + 12}" text-anchor="middle" fill="${C.ink}" font-weight="700">EBITDA</text>`
        + `<line x1="${L}" x2="${w - Rr}" y1="${Y(0)}" y2="${Y(0)}" stroke="${C.axis}"/></svg>`;
      $("#c6a").innerHTML = svg;
      const b = r.benches, rl = b.from_rl.map((v) => v + 5), tmax = Math.max(...b.ore_kt.map((o, k) => o + b.waste_kt[k])) / 1e3;
      const mg = b.margin_m, mmin = Math.min(0, ...mg), mmax = Math.max(...mg, 1);
      $("#c6b").innerHTML = chart({
        title: "bench tonnes", x: { min: rl[0] - 10, max: rl[rl.length - 1] + 10, label: "Bench RL (m)" },
        yl: { min: 0, max: Math.ceil(tmax * 2) / 2 || 1, label: "Tonnes (Mt)", fmt: (v) => v.toFixed(1) },
        yr: { min: Math.floor(mmin / 10) * 10, max: Math.ceil(mmax / 10) * 10, label: `Margin (M ${CUR})`, color: C.green2 },
        series: [{ kind: "bar", pts: rl.map((x, k) => [x, (b.ore_kt[k] + b.waste_kt[k]) / 1e3]), color: C.gray, barw: 5 },
          { kind: "bar", pts: rl.map((x, k) => [x, b.ore_kt[k] / 1e3]), color: C.ore, barw: 5 },
          { pts: rl.map((x, k) => [x, mg[k]]), color: C.green2, axis: "r" }],
      });
      legend.innerHTML = legendRows([["#f2c27c", "pit (shallow)"], ["#b4532b", "pit (deep)"]], "Drag design");
    };
    hideBlocks(); groundOpacity(1);
    $("#mf").oninput = update; $("#mp").oninput = update;
    update();
  },
});

// 7 how to use ----------------------------------------------------------------
TABS.push({
  id: "use", title: "How to use it", view: { target: [600, 610, 380], r: 520, az: 60, el: 40 }, spin: true,
  enter() {
    const SD = D.shell_design, c = SD.cases.find((x) => x.batter === 65 && x.berm === 6 && x.ramp === 20);
    panel.innerHTML = `<h2>7 &middot; How to use it</h2>
      <p class="lead">GeoMinePlan is a Python package with a local 3D app in the browser. It runs offline on your own computer.</p>
      <div class="app-card"><b>Try the full app here, no install</b>
        <p>The same app as <code>geomineplan app</code>, with the package's own Python running inside this browser (Pyodide):
        drag the pit, run the optimiser, design from a shell, stopes and tunnels, dumps, your own files and exports as downloads.
        The first visit downloads about 40 MB; nothing leaves your device.</p>
        <a class="btn-app" href="./app/">Open the full app &rarr;</a></div>
      <h3>Install and open the demo</h3>
      <pre>pip install git+https://github.com/herawantomy/geomineplan.git
geomineplan app        # opens http://127.0.0.1:8570</pre>
      <p>Or download the wheel from the <a href="https://github.com/herawantomy/geomineplan/releases">Releases</a> page. Python 3.10 or newer; numpy, pandas, scipy and shapely (numba makes the optimiser fast).</p>
      <h3>In the app</h3>
      <ul><li><b>Drag</b> the pit floor corners, the floor RL cone or a whole wall: tonnes, EBITDA and the wall flags update at once (undo / redo 50 steps).</li>
        <li><b>Pit optimiser</b>: nested shells, pick one, <b>Design pit from shell</b>.</li>
        <li><b>Underground stopes</b>: drag stopes, the decline, drives and raises; Mathews stability, pillars, development cost.</li>
        <li><b>Open</b> your own block model (CSV or .DAT) and topography (CSV, .asc, DXF or .tridb).</li></ul>
      <h3>Command line</h3>
      <pre>geomineplan check      # demo design + report files in Output/
geomineplan stopes     # stopes and development below the pit
geomineplan optimize --help
geomineplan new Input/PIT1 --blocks bm.csv --topo topo.csv --grade AU</pre>
      <h3>Exports</h3>
      <p>Designs, shells, stopes, tunnels and dumps save as <b>.tridb</b>, <b>DXF</b> and <b>OBJ</b> wireframes plus Excel reports, ready for your mine planning package.</p>
      <h3>Python</h3>
      <pre>from geomineplan import demo_project, evaluate
p = demo_project()
ev = evaluate(p.design, p.topo, p.blocks, p.config)
print(ev.summary["ebitda"], ev.walls[["wall", "status"]])</pre>
      <p>Full documentation: the <a href="https://github.com/herawantomy/geomineplan#readme">README</a> and <a href="https://github.com/herawantomy/geomineplan/blob/main/CHANGELOG.md">CHANGELOG</a>.</p>
      <p class="note">GeoMinePlan is a screening and teaching tool for "what if" questions, not a replacement for a mine-planning package or a study by qualified people. MIT licence.</p>`;
    hideBlocks(); groundOpacity(1);
    setPatch(c.patch); paintTerrain("bench");
    legend.innerHTML = legendRows([["#e6dccb", "berm / road"], ["#80868f", "bench face"]], "Pit designed from a shell");
  },
});

// ------------------------------------------------------------------ tab switching
const tabBar = $("#tabs");
tabBar.innerHTML = TABS.map((t, n) => `<button role="tab" id="tab-${t.id}" aria-selected="false" data-n="${n}"><span class="n">${n + 1}</span>${t.title}</button>`).join("");
let current = 0;
function openTab(n, push = true) {
  const t = TABS[n];
  current = n;
  for (const b of tabBar.children) b.setAttribute("aria-selected", b.dataset.n == n);
  tabBar.children[n].scrollIntoView({ block: "nearest", inline: "nearest" });
  clearOverlay();
  t.enter();
  if (controls) controls.autoRotate = !!t.spin;
  setView(t.view);
  if (push) history.replaceState(null, "", "#" + t.id);
}
tabBar.addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) openTab(+b.dataset.n); });
window.addEventListener("hashchange", () => { const n = TABS.findIndex((t) => "#" + t.id === location.hash); if (n >= 0) openTab(n, false); });
// light / dark switch (same key as the app, so both remember one choice)
const themeBtn = $("#themeBtn");
function paintThemeBtn() {
  const dark = theme() === "dark";
  themeBtn.textContent = dark ? "\u2600 Light" : "\u263E Dark";
  themeBtn.setAttribute("aria-label", dark ? "Switch to light mode" : "Switch to dark mode");
}
if (themeBtn) {
  paintThemeBtn();
  themeBtn.addEventListener("click", () => {
    const next = theme() === "dark" ? "light" : "dark";
    document.documentElement.dataset.theme = next;
    localStorage.setItem("geomineplan_theme", next);
    paintThemeBtn();
    clearOverlay(); TABS[current].enter();   // redraw charts in the new colours, keep the camera
  });
}
const start = Math.max(0, TABS.findIndex((t) => "#" + t.id === location.hash));
resize();
openTab(start, false);
