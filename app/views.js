// Camera helpers for both pages.
//  - Keys: D = plan view (north up), N / S / E / W = looking north / south / east / west, H or Home = start view,
//    + / - = zoom in / out. Side views look slightly down (10 degrees).
//  - Mouse: wheel zooms toward the pointer, double-click a spot to turn around it, left drag = turn,
//    right drag (or Shift + left) = pan.
//  - A small view bar (Plan, N, S, E, W, Home) sits in the bottom-left of the 3D view.
import * as THREE from "three";

const SIDE = { n: [0, -1], s: [0, 1], e: [-1, 0], w: [1, 0] };   // where the camera stands, seen from the target
let home = null;

export function setView(camera, controls, key) {
  const t = controls.target, d = Math.max(camera.position.distanceTo(t), 10);
  if (key === "h") {
    if (!home) return;
    camera.position.copy(home.pos); t.copy(home.target);
  } else if (key === "d") {
    camera.position.set(t.x, t.y - d * 1e-3, t.z + d);              // tiny southward offset keeps north up
  } else {
    const [sx, sy] = SIDE[key], el = (10 * Math.PI) / 180;
    camera.position.copy(t).add(new THREE.Vector3(sx * d * Math.cos(el), sy * d * Math.cos(el), d * Math.sin(el)));
  }
  camera.lookAt(t);
  controls.update();
}

function zoomBy(camera, controls, f) {
  const t = controls.target, v = camera.position.clone().sub(t).multiplyScalar(f);
  if (v.length() < 2) return;
  camera.position.copy(t).add(v);
  controls.update();
}

export function bindViewKeys(camera, controls, scene = null) {
  const dom = controls.domElement;
  // smoother, more forgiving controls
  controls.enableDamping = true;
  controls.dampingFactor = 0.12;
  controls.zoomToCursor = true;          // wheel zooms toward the pointer
  controls.screenSpacePanning = true;
  controls.rotateSpeed = 0.8;
  controls.zoomSpeed = 1.2;
  controls.panSpeed = 1.0;
  controls.minDistance = 2;
  controls.maxDistance = 20000;
  // remember the start view at the first touch (the page sets it up after loading)
  controls.addEventListener("start", () => { if (!home) home = { pos: camera.position.clone(), target: controls.target.clone() }; });
  // Shift + left drag pans as well
  dom.addEventListener("pointerdown", (e) => { controls.mouseButtons.LEFT = e.shiftKey ? THREE.MOUSE.PAN : THREE.MOUSE.ROTATE; }, true);

  // double-click: turn around the clicked spot (first thing hit in the scene, else the level of the current target)
  dom.addEventListener("dblclick", (e) => {
    const r = dom.getBoundingClientRect(), m = new THREE.Vector2(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1);
    const ray = new THREE.Raycaster(); ray.setFromCamera(m, camera);
    let p = null;
    if (scene) {
      const hit = ray.intersectObjects(scene.children, true).find((h) => h.object.visible && !h.object.isSprite && !h.object.isPoints && !h.object.isLine);
      if (hit) p = hit.point;
    }
    if (!p) { p = new THREE.Vector3(); if (!ray.ray.intersectPlane(new THREE.Plane(new THREE.Vector3(0, 0, 1), -controls.target.z), p)) return; }
    if (!home) home = { pos: camera.position.clone(), target: controls.target.clone() };
    const shift = p.clone().sub(controls.target);
    controls.target.add(shift); camera.position.add(shift);
    controls.update();
  });

  window.addEventListener("keydown", (e) => {
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    const tg = e.target;
    if (tg && (tg.tagName === "INPUT" || tg.tagName === "TEXTAREA" || tg.tagName === "SELECT" || tg.isContentEditable)) return;
    const k = e.key.toLowerCase();
    if (k === "d" || k === "h" || k in SIDE) { e.preventDefault(); setView(camera, controls, k); }
    else if (k === "home") { e.preventDefault(); setView(camera, controls, "h"); }
    else if (k === "+" || k === "=") { e.preventDefault(); zoomBy(camera, controls, 0.8); }
    else if (k === "-" || k === "_") { e.preventDefault(); zoomBy(camera, controls, 1.25); }
  });

  // view bar in the 3D view
  const host = dom.parentElement;
  if (host && !host.querySelector(".viewbar")) {
    const bar = document.createElement("div");
    bar.className = "viewbar";
    bar.innerHTML = [["d", "Plan", "Plan view, north up (D)"], ["n", "N", "Look north (N)"], ["s", "S", "Look south (S)"],
      ["e", "E", "Look east (E)"], ["w", "W", "Look west (W)"], ["h", "&#8962;", "Back to the start view (H / Home)"],
      ["+", "+", "Zoom in (+)"], ["-", "&minus;", "Zoom out (-)"]]
      .map(([k, t, tip]) => `<button data-k="${k}" title="${tip}">${t}</button>`).join("");
    bar.addEventListener("click", (e) => {
      const k = e.target.closest("button")?.dataset.k; if (!k) return;
      if (k === "+") zoomBy(camera, controls, 0.8); else if (k === "-") zoomBy(camera, controls, 1.25);
      else { if (!home && k !== "h") home = { pos: camera.position.clone(), target: controls.target.clone() }; setView(camera, controls, k); }
    });
    host.appendChild(bar);
  }
}
