// Pit wall picker: click a wall (its marker or the wall itself) and drag the arrow to push it out or pull it in.
// A wall is one floor edge with its benches; moving it shifts that floor edge parallel to itself, so the whole
// wall (every bench) moves while its batter, berm and ramp stay the same. Snaps to 0.5 m, Esc drops the pick.
import * as THREE from "three";

export function createWallEditor(ctx) {
  // ctx: scene, design(), ox(), oy(), floorZ(), handleSize(), axisParam(p0, u), record(), changed(), tip(text, e),
  //      walls() -> last evaluation's wall rows (for the crest reach)
  const { scene } = ctx;
  let sel = -1, drag = null, objs = [];
  const arrowMat = new THREE.MeshStandardMaterial({ color: 0xff8c1a, emissive: 0x5a2a00, roughness: 0.35 });
  const lineMat = new THREE.LineBasicMaterial({ color: 0xff8c1a });

  function edge(i) {
    const F = ctx.design().floor, n = F.length, p = F[i], q = F[(i + 1) % n];
    let area = 0;
    for (let k = 0; k < n; k++) { const a = F[k], b = F[(k + 1) % n]; area += a[0] * b[1] - b[0] * a[1]; }
    const tx = q[0] - p[0], ty = q[1] - p[1], len = Math.hypot(tx, ty) || 1;
    const s = area >= 0 ? 1 : -1;                       // outward normal for either winding
    return { p, q, len, n: new THREE.Vector3((s * ty) / len, (-s * tx) / len, 0), mid: [(p[0] + q[0]) / 2, (p[1] + q[1]) / 2] };
  }
  function clear() { objs.forEach((o) => scene.remove(o)); objs = []; }
  function draw() {
    clear();
    if (sel < 0 || sel >= ctx.design().floor.length) { sel = -1; return; }
    const e = edge(sel), z = ctx.floorZ(), r = ctx.handleSize() * 1.8;     // big enough to grab at the pit bottom
    const P = (x, y, h = 0) => new THREE.Vector3(x - ctx.ox(), y - ctx.oy(), z + h);
    const line = new THREE.Line(new THREE.BufferGeometry().setFromPoints([P(e.p[0], e.p[1], 0.5), P(e.q[0], e.q[1], 0.5)]), lineMat);
    line.material.linewidth = 3;
    objs.push(line);
    // arrow on the wall face itself, halfway between the floor edge and the crest
    const w = (ctx.walls() || []).find((x) => x.wall === sel + 1);
    let c = P(e.mid[0], e.mid[1], r * 1.5);
    if (w && w.crest_distance_m) {
      const half = w.crest_distance_m / 2, zc = (ctx.floorZ() + (w.crest_z - ctx.zRef())) / 2;
      c = new THREE.Vector3(e.mid[0] + e.n.x * half - ctx.ox(), e.mid[1] + e.n.y * half - ctx.oy(), zc + r);
    }
    for (const sg of [1, -1]) {                         // double arrow: out and in
      const a = new THREE.Mesh(new THREE.ConeGeometry(r * 0.9, r * 2.4, 18), arrowMat);
      a.position.copy(c).addScaledVector(e.n, sg * r * 1.8);
      a.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), e.n.clone().multiplyScalar(sg));
      a.userData = { kind: "wallarrow" };
      objs.push(a);
    }
    const stem = new THREE.Mesh(new THREE.CylinderGeometry(r * 0.3, r * 0.3, r * 2.2, 12), arrowMat);
    stem.position.copy(c); stem.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), e.n); stem.userData = { kind: "wallarrow" };
    objs.push(stem);
    objs.forEach((o) => scene.add(o));
  }

  // which wall a 3D point on the pit belongs to: the nearest floor edge in plan, if the point is inside the pit
  function wallAt(pt) {
    const F = ctx.design().floor, x = pt.x + ctx.ox(), y = pt.y + ctx.oy();
    let best = -1, bd = Infinity;
    for (let i = 0; i < F.length; i++) {
      const p = F[i], q = F[(i + 1) % F.length], tx = q[0] - p[0], ty = q[1] - p[1];
      const t = Math.max(0, Math.min(1, ((x - p[0]) * tx + (y - p[1]) * ty) / (tx * tx + ty * ty || 1)));
      const d = Math.hypot(x - p[0] - t * tx, y - p[1] - t * ty);
      if (d < bd) { bd = d; best = i; }
    }
    const reach = Math.max(0, ...(ctx.walls() || []).map((w) => w.crest_distance_m || 0)) + 5;
    return bd <= reach ? best : -1;
  }

  return {
    selected: () => sel,
    select(i) { sel = i; draw(); },
    clear() { sel = -1; clear(); },
    redraw: draw,
    wallAt,
    handles: () => objs.filter((o) => o.userData.kind === "wallarrow"),
    dragging: () => !!drag,
    start(e, hitPoint) {
      const ed = edge(sel);
      drag = { e0: ed, floor0: structuredClone(ctx.design().floor), p0: hitPoint.clone(), recorded: false };
      drag.t0 = ctx.axisParam(drag.p0, ed.n);
    },
    move(e) {
      if (!drag) return;
      const raw = ctx.axisParam(drag.p0, drag.e0.n) - drag.t0, d = Math.round(raw * 2) / 2;
      if (!drag.recorded) { if (Math.abs(raw) < 0.25) return; ctx.record(); drag.recorded = true; }
      const F = structuredClone(drag.floor0), n = F.length, a = sel, b = (sel + 1) % n;
      F[a] = [F[a][0] + drag.e0.n.x * d, F[a][1] + drag.e0.n.y * d];
      F[b] = [F[b][0] + drag.e0.n.x * d, F[b][1] + drag.e0.n.y * d];
      ctx.design().floor = F;
      ctx.tip(`Wall ${sel + 1}: ${d >= 0 ? "+" : ""}${d.toFixed(1)} m ${d >= 0 ? "out" : "in"}`, e);
      ctx.changed();
    },
    end() { const was = !!drag; drag = null; ctx.tip(null); return was; },
  };
}
