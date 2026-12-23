// GeoMinePlan development layer: declines (spiral ramps), drives / crosscuts and shafts with arched profiles.
// Same geometry as development.py; the stope page owns the scene and passes a small context in.
import * as THREE from "three";

export function createDevelopment(ctx) {
  const { scene, $ } = ctx;
  let items = [], settings = null, dsel = -1, res = null, drag = null;
  let meshes = [], handles = [];
  const RAMP_STEP = 10;            // same as the server, so leg colours line up

  // ---------------------------------------------------------------------------------- geometry
  function profileOf(it) {
    if (it.kind === "shaft") return { width: it.diameter, wall_height: 0, arch_rise: 0, shape: "round" };
    return settings.profiles[it.profile] || settings.profiles.drive;
  }
  function outline(p, n = 11) {
    if (p.shape === "round") {
      const r = p.width / 2, out = [];
      for (let k = 0; k < 4 * n; k++) { const t = -Math.PI / 2 + (2 * Math.PI * k) / (4 * n); out.push([r * Math.cos(t), r + r * Math.sin(t)]); }
      return out;
    }
    const w = p.width, wall = p.wall_height, h = Math.max(p.arch_rise, 1e-3), r = (w * w / 4 + h * h) / (2 * h);
    const a0 = Math.asin(Math.min(1, w / 2 / r)), out = [[-w / 2, 0]];
    for (let k = 0; k < n; k++) { const t = -a0 + (2 * a0 * k) / (n - 1); out.push([r * Math.sin(t), wall + h - r + r * Math.cos(t)]); }
    out.push([w / 2, 0]);
    return out;
  }
  function areaOf(p) {
    if (p.shape === "round") return (Math.PI * p.width * p.width) / 4;
    const w = p.width, h = Math.max(p.arch_rise, 0);
    if (h <= 0) return w * p.wall_height;
    const r = (w * w / 4 + h * h) / (2 * h);
    return w * p.wall_height + r * r * Math.acos((r - h) / r) - (r - h) * Math.sqrt(Math.max(2 * r * h - h * h, 0));
  }
  function rampPath(it, step = RAMP_STEP) {
    const [px, py, pz] = it.portal, [cx, cy] = it.centre, R = Math.max(it.radius, 1), g = Math.max(it.grade, 0.1) / 100;
    const sgn = it.clockwise ? 1 : -1, vx = px - cx, vy = py - cy, D = Math.hypot(vx, vy), ang0 = Math.atan2(vx, vy);
    let th = ang0;
    if (D > R) {
      const phi = Math.acos(R / D); let best = -2;
      for (const c of [ang0 + phi, ang0 - phi]) {
        const tx = cx + R * Math.sin(c), ty = cy + R * Math.cos(c), dx = tx - px, dy = ty - py, n = Math.hypot(dx, dy) || 1;
        const dot = (dx * sgn * Math.cos(c) - dy * sgn * Math.sin(c)) / n;
        if (dot > best) { best = dot; th = c; }
      }
    }
    const sx = cx + R * Math.sin(th), sy = cy + R * Math.cos(th), lead = Math.hypot(sx - px, sy - py);
    const pts = [[px, py, pz]]; let z = pz;
    if (lead > 0.5) {
      const n = Math.max(1, Math.ceil(lead / step));
      for (let k = 1; k <= n; k++) { const f = k / n; pts.push([px + (sx - px) * f, py + (sy - py) * f, pz - g * lead * f]); }
      z = pz - g * lead;
    }
    if (z <= it.bottom) { pts[pts.length - 1][2] = Math.max(pts[pts.length - 1][2], it.bottom); return pts; }
    const dth = step / R, chord = 2 * R * Math.sin(dth / 2);
    for (let k = 0; k < 5000; k++) {
      th += sgn * dth; const zn = z - g * chord;
      if (zn <= it.bottom) { const f = (z - it.bottom) / (g * chord); th -= sgn * dth * (1 - f);
        pts.push([cx + R * Math.sin(th), cy + R * Math.cos(th), it.bottom]); break; }
      z = zn; pts.push([cx + R * Math.sin(th), cy + R * Math.cos(th), z]);
    }
    return pts;
  }
  function pathOf(it) {
    if (it.kind === "drive") return it.points;
    if (it.kind === "shaft") return [[it.collar[0], it.collar[1], it.collar[2]], [it.collar[0], it.collar[1], it.bottom]];
    return rampPath(it);
  }
  const L = (p) => new THREE.Vector3(p[0] - ctx.ox(), p[1] - ctx.oy(), p[2] - ctx.zRef());

  function tube(path, prof, colours, shaft) {
    const out = outline(prof), m = out.length, pos = [], col = [];
    const Z = new THREE.Vector3(0, 0, 1);
    const rings = path.map((p, k) => {
      const a = path[Math.max(k - 1, 0)], b = path[Math.min(k + 1, path.length - 1)];
      const t = L(b).sub(L(a)).normalize();
      let up = Z.clone().addScaledVector(t, -Z.dot(t));
      if (up.length() < 1e-6) up = new THREE.Vector3(0, 1, 0);
      up.normalize();
      const side = new THREE.Vector3().crossVectors(t, up), c = L(p);
      if (shaft) c.addScaledVector(up, -prof.width / 2);
      return out.map(([s, u]) => c.clone().addScaledVector(side, s).addScaledVector(up, u));
    });
    for (let k = 0; k < rings.length - 1; k++) {
      const cc = colours[Math.min(k, colours.length - 1)];
      for (let j = 0; j < m; j++) {
        const a = rings[k][j], b = rings[k][(j + 1) % m], c = rings[k + 1][j], d = rings[k + 1][(j + 1) % m];
        for (const v of [a, b, d, a, d, c]) { pos.push(v.x, v.y, v.z); col.push(...cc); }
      }
    }
    const g = new THREE.BufferGeometry();
    g.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3));
    g.setAttribute("color", new THREE.Float32BufferAttribute(col, 3));
    g.computeVertexNormals();
    return g;
  }

  // ---------------------------------------------------------------------------------- drawing
  const STONE = ctx.hex(0xb9a58c);
  function itemName(it, i) { return it.name || `${it.kind[0].toUpperCase()}${i + 1}`; }
  function legColours(it, i, nLegs) {
    const name = itemName(it, i), row = res && res.items ? res.items.find((r) => r.item === name) : null;
    const tint = (s) => (s && s !== "green" ? ctx.mix(STONE, ctx.hex(ctx.STATUS_HEX[s]), 0.65) : s ? ctx.mix(STONE, ctx.hex(ctx.STATUS_HEX.green), 0.25) : STONE);
    if (it.kind === "shaft" || !res) return [tint(row ? row.status : null)];
    const legs = res.legs.filter((r) => r.item === name), other = row && row.checks.includes("(red)") && !legs.some((l) => l.status === "red") ? "red" : null;
    const out = [];
    for (let k = 0; k < nLegs; k++) {
      const l = legs[k] ? legs[k].status : "green";
      out.push(tint(other || (row && row.status !== "green" && l === "green" ? row.status : l)));
    }
    return out;
  }
  function draw() {
    meshes.forEach((m) => { scene.remove(m); m.geometry.dispose(); }); meshes = [];
    items.forEach((it, i) => {
      const path = pathOf(it); if (path.length < 2) return;
      const ramp = it.kind === "ramp";
      const cols = legColours(it, i, path.length - 1);
      const geo = tube(path, profileOf(it), ramp && res ? expandRampColours(it, i, path.length - 1) : cols, it.kind === "shaft");
      const mesh = new THREE.Mesh(geo, new THREE.MeshStandardMaterial({ vertexColors: true, side: THREE.DoubleSide, roughness: 0.85,
        emissive: i === dsel ? 0x1e3f7f : 0x000000, emissiveIntensity: i === dsel ? 0.35 : 0 }));
      mesh.userData = { kind: "devbody", i };
      scene.add(mesh); meshes.push(mesh);
    });
    drawHandles();
  }
  // the server samples the ramp more finely than the display: colour display legs by the nearest server leg
  function expandRampColours(it, i, nLegs) {
    const name = itemName(it, i), legs = res.legs.filter((r) => r.item === name);
    if (!legs.length) return legColours(it, i, nLegs);
    const all = legColours({ ...it, kind: "drive" }, i, legs.length), out = [];
    for (let k = 0; k < nLegs; k++) out.push(all[Math.min(legs.length - 1, Math.floor((k / nLegs) * legs.length))]);
    return out;
  }

  // ---------------------------------------------------------------------------------- handles
  const mats = {
    node: new THREE.MeshStandardMaterial({ color: 0xffffff, emissive: 0x555555 }),
    mid: new THREE.MeshStandardMaterial({ color: 0xb8c4d6 }),
    portal: new THREE.MeshStandardMaterial({ color: 0x2f8cff, emissive: 0x0d2a5a }),
    centre: new THREE.MeshStandardMaterial({ color: 0xffd23f, emissive: 0x4a3a00 }),
    bottom: new THREE.MeshStandardMaterial({ color: 0xff9a2e, emissive: 0x4a2200 }),
  };
  const V = (p) => new THREE.Vector3(p[0], p[1], p[2]);
  const rotXY = (p, piv, d) => { // turn a point about a pivot by d radians (azimuth, clockwise from north)
    const x = p[0] - piv[0], y = p[1] - piv[1];
    return [piv[0] + x * Math.cos(d) + y * Math.sin(d), piv[1] - x * Math.sin(d) + y * Math.cos(d), p[2]];
  };
  const azOf = (a, b) => ((Math.atan2(b[0] - a[0], b[1] - a[1]) * 180) / Math.PI + 360) % 360;
  const hlen = (a, b) => Math.hypot(b[0] - a[0], b[1] - a[1]);
  const total = (P) => P.slice(1).reduce((s, p, k) => s + V(p).distanceTo(V(P[k])), 0);
  const snapA = (v) => ctx.snap(v, 1);

  function drawHandles() {
    handles.forEach((h) => scene.remove(h)); handles = [];
    const it = items[dsel]; if (!it) return;
    const r = 2.2, mode = ctx.mode();
    const add = (geo, mat, p, ud) => { const m = new THREE.Mesh(geo, mat); m.position.copy(p); m.userData = ud; scene.add(m); handles.push(m); return m; };
    const cone = (p, ud, up = true) => { const c = add(new THREE.ConeGeometry(r * 1.2, r * 3, 16), mats.bottom, p, ud); c.rotation.x = up ? Math.PI / 2 : -Math.PI / 2; return c; };
    const lift = new THREE.Vector3(0, 0, profileOf(it).wall_height ? profileOf(it).wall_height + 2 : 2);
    if (it.kind === "drive") {
      const P = it.points, ends = [0, P.length - 1];
      if (mode === "size") ends.forEach((k) => add(new THREE.SphereGeometry(r * 1.2, 14, 10), mats.node, L(P[k]).add(lift), { kind: "len", k }));
      else if (mode === "rotate") ends.forEach((k) => {
        add(new THREE.SphereGeometry(r * 1.2, 14, 10), mats.centre, L(P[k]).add(lift), { kind: "turn", k });
        cone(L(P[k]).add(lift).add(new THREE.Vector3(0, 0, r * 3)), { kind: "tilt", k });
      });
      else P.forEach((p, k) => {
        add(new THREE.SphereGeometry(r, 14, 10), mats.node, L(p).add(lift), { kind: "node", k });
        if (k < P.length - 1) {
          const q = P[k + 1];
          add(new THREE.SphereGeometry(r * 0.6, 10, 8), mats.mid, L([(p[0] + q[0]) / 2, (p[1] + q[1]) / 2, (p[2] + q[2]) / 2]).add(lift), { kind: "mid", k });
        }
      });
    } else if (it.kind === "ramp") {
      const pth = rampPath(it), last = pth[pth.length - 1];
      if (mode === "size") {
        cone(L(last).add(new THREE.Vector3(0, 0, -r * 2)), { kind: "bottom" }, false);
        const d = hlen(it.centre, last) || 1, ux = (last[0] - it.centre[0]) / d, uy = (last[1] - it.centre[1]) / d;
        add(new THREE.SphereGeometry(r * 1.2, 14, 10), mats.node, L([it.centre[0] + ux * it.radius, it.centre[1] + uy * it.radius, last[2]]).add(lift),
          { kind: "radius", u: [ux, uy] });
      } else if (mode === "rotate") {
        add(new THREE.TorusGeometry(it.radius + 8, r * 0.45, 8, 64), mats.centre, L([it.centre[0], it.centre[1], it.portal[2]]), { kind: "spin" });
      } else {
        add(new THREE.SphereGeometry(r * 1.4, 16, 12), mats.portal, L(it.portal).add(lift), { kind: "portal" });
        add(new THREE.SphereGeometry(r * 1.3, 16, 12), mats.centre, L([it.centre[0], it.centre[1], last[2]]).add(lift), { kind: "centre" });
      }
    } else {
      if (mode === "size") cone(L([it.collar[0], it.collar[1], it.bottom]).add(new THREE.Vector3(0, 0, -r * 2)), { kind: "bottom" }, false);
      else if (mode === "move") add(new THREE.SphereGeometry(r * 1.4, 16, 12), mats.portal, L(it.collar).add(new THREE.Vector3(0, 0, 3)), { kind: "collar" });
    }
    if (mode === "move") {          // move the whole item: big white disc (drag freely) + east / north / up arrows
      const c = anchorOf(it), R = r * 3.2;
      const disc = add(new THREE.CylinderGeometry(R, R, r * 0.8, 32), mats.grab, c, { kind: "body" });
      disc.rotation.x = Math.PI / 2;
      for (const [ax, mat] of [[new THREE.Vector3(1, 0, 0), mats.ax], [new THREE.Vector3(0, 1, 0), mats.ay], [new THREE.Vector3(0, 0, 1), mats.az]]) {
        for (const sg of [1, -1]) {
          const a = add(new THREE.ConeGeometry(r * 1.2, r * 3.2, 16), mat, c.clone().addScaledVector(ax, sg * (R + r * 3)), { kind: "axis", axis: ax.clone() });
          a.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), ax.clone().multiplyScalar(sg));
        }
      }
    }
  }
  function anchorOf(it) { // where the whole-move handles sit: above the item's middle
    if (it.kind === "ramp") return L([it.centre[0], it.centre[1], it.portal[2]]).add(new THREE.Vector3(0, 0, 12));
    if (it.kind === "shaft") return L(it.collar).add(new THREE.Vector3(0, 0, 14));
    const P = it.points, n = P.length;
    const m = P.reduce((a, q) => [a[0] + q[0] / n, a[1] + q[1] / n, a[2] + q[2] / n], [0, 0, 0]);
    return L(m).add(new THREE.Vector3(0, 0, profileOf(it).wall_height + profileOf(it).arch_rise + 8));
  }
  mats.grab = new THREE.MeshStandardMaterial({ color: 0xffffff, emissive: 0x666666, transparent: true, opacity: 0.85 });
  mats.ax = new THREE.MeshStandardMaterial({ color: 0xff5a4a, emissive: 0x4a1008 });
  mats.ay = new THREE.MeshStandardMaterial({ color: 0x48d16a, emissive: 0x0d3a18 });
  mats.az = new THREE.MeshStandardMaterial({ color: 0x2f8cff, emissive: 0x0d2a5a });

  // ---------------------------------------------------------------------------------- dragging (called by the page)
  function startDrag(u, e, ray, hitPoint) {
    const it = items[dsel];
    drag = { u, it0: structuredClone(it), recorded: false };
    const camera = ctx.camera;
    const vertical = e.shiftKey || u.kind === "bottom" || u.kind === "tilt";
    const anchor = hitPoint.clone();
    if (vertical) {
      const n = new THREE.Vector3().subVectors(camera.position, anchor); n.z = 0; n.normalize();
      drag.plane = new THREE.Plane().setFromNormalAndCoplanarPoint(n, anchor); drag.vertical = true;
    } else drag.plane = new THREE.Plane(new THREE.Vector3(0, 0, 1), -anchor.z);
    drag.start = new THREE.Vector3(); ray.ray.intersectPlane(drag.plane, drag.start);
    if (u.kind === "len") {          // slide the end along its own leg
      const P = it.points, k = u.k, nb = P[k === 0 ? 1 : P.length - 2];
      drag.nb = nb; drag.dir = V(P[k]).sub(V(nb)).normalize(); drag.leg0 = V(P[k]).distanceTo(V(nb));
      drag.p0 = hitPoint.clone(); drag.t0 = ctx.axisParam(drag.p0, drag.dir);
    }
    if (u.kind === "turn" || u.kind === "tilt") drag.pivot = it.points[u.k === 0 ? it.points.length - 1 : 0];
    if (u.kind === "turn") drag.a0 = Math.atan2(drag.start.x - L(drag.pivot).x, drag.start.y - L(drag.pivot).y);
    if (u.kind === "axis") { drag.dir = u.axis.clone(); drag.p0 = hitPoint.clone(); drag.t0 = ctx.axisParam(drag.p0, drag.dir); }
    if (u.kind === "radius") { drag.dir = new THREE.Vector3(u.u[0], u.u[1], 0); drag.p0 = hitPoint.clone(); drag.t0 = ctx.axisParam(drag.p0, drag.dir); }
    if (u.kind === "spin") drag.a0 = Math.atan2(drag.start.x - L([...it.centre, 0]).x, drag.start.y - L([...it.centre, 0]).y);
    if (u.kind === "mid") {           // insert a node and drag it
      ctx.record(); drag.recorded = true;
      const p = it.points[u.k], q = it.points[u.k + 1];
      it.points.splice(u.k + 1, 0, [(p[0] + q[0]) / 2, (p[1] + q[1]) / 2, (p[2] + q[2]) / 2]);
      drag.u = { kind: "node", k: u.k + 1 }; drag.it0 = structuredClone(it);
    }
  }
  function startBodyDrag(e, ray, hitPoint) { startDrag({ kind: "body" }, e, ray, hitPoint); }

  // returns the text for the value tip, or null when nothing moved
  function moveDrag(ray) {
    if (!drag) return null;
    const p = new THREE.Vector3(); if (!ray.ray.intersectPlane(drag.plane, p)) return null;
    const d = p.clone().sub(drag.start), it = items[dsel], s0 = drag.it0, u = drag.u, snap = ctx.snap;
    if (!drag.recorded) { if (d.length() < 0.2) return null; ctx.record(); drag.recorded = true; }
    let t = "";
    const surf = (x, y, z) => ctx.surfaceZ(x, y) ?? z;
    if (u.kind === "len") {
      const leg = Math.max(1, snap(drag.leg0 + ctx.axisParam(drag.p0, drag.dir) - drag.t0));
      const q = V(drag.nb).addScaledVector(drag.dir, leg);
      it.points[u.k] = [q.x, q.y, q.z];
      t = `Length ${total(it.points).toFixed(1)} m (leg ${leg.toFixed(1)} m)`;
    } else if (u.kind === "turn") {
      const piv = drag.pivot, end = s0.points[u.k], a = Math.atan2(p.x - L(piv).x, p.y - L(piv).y);
      const az0 = azOf(piv, end), az = (snapA(az0 + ((a - drag.a0) * 180) / Math.PI) % 360 + 360) % 360;
      const dr = ((az - az0) * Math.PI) / 180;
      it.points = s0.points.map((q) => rotXY(q, piv, dr));
      t = `Azimuth ${az.toFixed(0)}°`;
    } else if (u.kind === "tilt") {
      const piv = drag.pivot, P = s0.points, order = u.k === 0 ? [...P.keys()].reverse() : [...P.keys()];
      const ch = new Array(P.length).fill(0);
      for (let n = 1; n < order.length; n++) ch[order[n]] = ch[order[n - 1]] + hlen(P[order[n - 1]], P[order[n]]);
      const far = ch[u.k] || 1, zEnd = P[u.k][2] + d.z;
      const g = ctx.snap(((zEnd - piv[2]) / far) * 100, 0.5);
      it.points = P.map((q, n) => [q[0], q[1], piv[2] + (g / 100) * ch[n]]);
      t = `Grade ${g >= 0 ? "+" : ""}${g.toFixed(1)} %`;
    } else if (u.kind === "node") {
      const q = s0.points[u.k];
      it.points[u.k] = drag.vertical ? [q[0], q[1], snap(q[2] + d.z)] : [snap(q[0] + d.x), snap(q[1] + d.y), q[2]];
      t = drag.vertical ? `RL ${it.points[u.k][2].toFixed(1)}` : `E ${(it.points[u.k][0] - q[0]).toFixed(1)} m  N ${(it.points[u.k][1] - q[1]).toFixed(1)} m`;
    } else if (u.kind === "portal") {
      if (drag.vertical) it.portal = [s0.portal[0], s0.portal[1], snap(s0.portal[2] + d.z)];
      else { const x = snap(s0.portal[0] + d.x), y = snap(s0.portal[1] + d.y); it.portal = [x, y, surf(x, y, s0.portal[2])]; }
      t = `Portal RL ${it.portal[2].toFixed(1)}`;
    } else if (u.kind === "centre") {
      it.centre = [snap(s0.centre[0] + d.x), snap(s0.centre[1] + d.y)];
      t = `Spiral centre E ${(it.centre[0] - s0.centre[0]).toFixed(1)} m  N ${(it.centre[1] - s0.centre[1]).toFixed(1)} m`;
    } else if (u.kind === "radius") {
      it.radius = Math.max(5, snap(s0.radius + ctx.axisParam(drag.p0, drag.dir) - drag.t0));
      t = `Radius ${it.radius.toFixed(1)} m`;
    } else if (u.kind === "spin") {
      const c = L([...s0.centre, 0]), a = Math.atan2(p.x - c.x, p.y - c.y);
      const dr = (snapA(((a - drag.a0) * 180) / Math.PI) * Math.PI) / 180;
      const q = rotXY(s0.portal, s0.centre, dr);
      it.portal = [q[0], q[1], surf(q[0], q[1], s0.portal[2])];
      t = `Portal turned ${((dr * 180) / Math.PI).toFixed(0)}°`;
    } else if (u.kind === "collar") {
      const x = snap(s0.collar[0] + d.x), y = snap(s0.collar[1] + d.y); it.collar = [x, y, surf(x, y, s0.collar[2])];
      t = `Collar RL ${it.collar[2].toFixed(1)}`;
    } else if (u.kind === "bottom") {
      it.bottom = snap(s0.bottom + d.z);
      t = `Bottom RL ${it.bottom.toFixed(1)}`;
    } else if (u.kind === "body" || u.kind === "axis") {    // move the whole item
      let dx, dy, dz, vert;
      if (u.kind === "axis") {
        const dt = snap(ctx.axisParam(drag.p0, drag.dir) - drag.t0);
        [dx, dy, dz] = [drag.dir.x * dt, drag.dir.y * dt, drag.dir.z * dt]; vert = !!drag.dir.z;
      } else {
        vert = !!drag.vertical;
        [dx, dy, dz] = vert ? [0, 0, snap(d.z)] : [snap(d.x), snap(d.y), 0];
      }
      translate(it, s0, dx, dy, dz, vert, surf);
      t = vert ? `Up ${dz >= 0 ? "+" : ""}${dz.toFixed(1)} m` : `E ${dx >= 0 ? "+" : ""}${dx.toFixed(1)} m  N ${dy >= 0 ? "+" : ""}${dy.toFixed(1)} m`;
    }
    syncPanel(); draw(); ctx.requestEval();
    return t;
  }
  // whole-item move; a horizontal move keeps ramp portals and shaft collars on the ground surface
  function translate(it, s0, dx, dy, dz, vert, surf) {
    if (it.kind === "drive") it.points = s0.points.map((q) => [q[0] + dx, q[1] + dy, q[2] + dz]);
    if (it.kind === "ramp") {
      it.centre = [s0.centre[0] + dx, s0.centre[1] + dy];
      const x = s0.portal[0] + dx, y = s0.portal[1] + dy;
      it.portal = [x, y, vert ? s0.portal[2] + dz : surf(x, y, s0.portal[2])];
      it.bottom = s0.bottom + dz;
    }
    if (it.kind === "shaft") {
      const x = s0.collar[0] + dx, y = s0.collar[1] + dy;
      it.collar = [x, y, vert ? s0.collar[2] + dz : surf(x, y, s0.collar[2])];
      it.bottom = s0.bottom + dz;
    }
  }
  function endDrag() { const was = !!drag; drag = null; return was; }
  function removeNode(u) {
    const it = items[dsel];
    if (it && it.kind === "drive" && u.kind === "node" && it.points.length > 2) { ctx.record(); it.points.splice(u.k, 1); draw(); ctx.requestEval(); }
  }

  // ---------------------------------------------------------------------------------- panel
  const ITEM_KEYS = { ramp: ["radius", "grade", "bottom"], shaft: ["diameter", "bottom"], drive: [] };
  const PROF_KEYS = ["width", "wall_height", "arch_rise", "cost_per_m"];
  const SET_KEYS = ["max_ramp_grade", "max_drive_grade", "min_turn_radius", "truck_width", "truck_height", "ramp_standoff", "shaft_standoff", "shaft_cost_per_m"];
  function bindRow(key, onSet) {
    const s = $(key), n = $(key + "_n");
    const set = (v) => { const x = parseFloat(v); if (Number.isFinite(x)) { ctx.record("dev:" + key); onSet(key, x); } };
    s.addEventListener("input", () => set(s.value)); n.addEventListener("change", () => set(n.value));
  }
  const setRow = (k, v) => { $(k).value = v; $(k + "_n").value = v; };
  function syncPanel() {
    const it = items[dsel];
    $("devsel").style.display = it ? "" : "none";
    if (!it) return;
    $("dname").textContent = itemName(it, dsel) + ` (${it.kind})`;
    $("dprofile").value = it.kind === "shaft" ? "raise" : it.profile;
    $("dprofile").disabled = it.kind === "shaft";
    for (const k of ["radius", "grade", "bottom", "diameter"]) $("row_" + k).style.display = ITEM_KEYS[it.kind].includes(k) ? "" : "none";
    $("row_cw").style.display = it.kind === "ramp" ? "" : "none";
    $("row_leg").style.display = it.kind === "drive" ? "" : "none";
    if (it.kind === "drive") {
      const P = it.points, a = P[P.length - 2], b = P[P.length - 1], h = hlen(a, b);
      $("leglabel").textContent = P.length > 2 ? `Last leg (${P.length - 1} legs, total ${total(P).toFixed(1)} m)` : "Drive";
      setRow("d_leglen", +V(a).distanceTo(V(b)).toFixed(2));
      setRow("d_legaz", +azOf(a, b).toFixed(1));
      setRow("d_leggrade", h > 1e-6 ? +(((b[2] - a[2]) / h) * 100).toFixed(2) : 0);
    }
    for (const k of ITEM_KEYS[it.kind]) setRow("d_" + k, +(+it[k]).toFixed(2));
    $("d_clockwise").checked = !!it.clockwise;
    const p = profileOf(it);
    $("profbox").style.display = it.kind === "shaft" ? "none" : "";
    if (it.kind !== "shaft") for (const k of PROF_KEYS) setRow("p_" + k, p[k]);
    drawProfile(p);
  }
  function drawProfile(p) {
    const o = outline(p, 16), W = 150, H = 110, s = Math.min((W - 40) / p.width, (H - 30) / Math.max(p.wall_height + p.arch_rise, p.width));
    const pts = o.map(([x, y]) => `${(W / 2 + x * s).toFixed(1)},${(H - 12 - y * s).toFixed(1)}`).join(" ");
    const tw = settings.truck_width * s, th = settings.truck_height * s;
    const fits = p.width >= settings.truck_width + 2 * settings.side_clearance && (p.wall_height + p.arch_rise) >= settings.truck_height + settings.head_clearance;
    $("profsvg").innerHTML = `<svg width="${W}" height="${H}" viewBox="0 0 ${W} ${H}">
      <polygon points="${pts}" fill="#e8d6b8" stroke="#6b5235" stroke-width="2"/>
      <rect x="${W / 2 - tw / 2}" y="${H - 12 - th}" width="${tw}" height="${th}" rx="3" fill="${fits ? "#ffc93c" : "#ff5a4a"}" opacity=".85"/>
      <text x="${W / 2}" y="${H - 1}" font-size="10" text-anchor="middle" fill="#17324f">${p.width} m wide · ${(p.wall_height + p.arch_rise).toFixed(1)} m high · ${areaOf(p).toFixed(1)} m²</text></svg>`;
  }
  function showPanel(r) {
    res = r;
    const s = r.summary, money = ctx.money, fx = ctx.fx, chip = ctx.chip;
    const k = [["Decline", `${fx(s.ramp_m, 0)} m`], ["Drives", `${fx(s.drive_m, 0)} m`], ["Shafts / raises", `${fx(s.shaft_m, 0)} m`],
      ["Development cost", `${ctx.cur()} ${money(s.cost)}`], ["Rock broken", `${money(s.rock_t)} t`], ["Ore credit", `${ctx.cur()} ${money(s.ore_credit)}`]];
    $("devkpis").innerHTML = k.map(([a, b]) => `<div class="kpi"><span>${a}</span><b>${b}</b></div>`).join("")
      + (s.stopes_without_access.length ? `<div class="kpi" style="grid-column:1/3"><span>No access drive within ${settings.access_reach} m</span><b>${s.stopes_without_access.join(", ")}</b></div>` : "");
    $("devitems").innerHTML = "<tr><th>Item</th><th>Kind</th><th>Metres</th><th>Cost</th><th></th></tr>"
      + r.items.map((x, i) => `<tr class="wallrow${i === dsel ? " sel" : ""}" data-d="${i}" title="${x.checks}"><td>${x.item}</td><td>${x.kind}</td>`
        + `<td>${fx(x.length_m, 0)}</td><td>${money(x.cost)}</td><td>${chip(x.status)}</td></tr>`).join("");
    document.querySelectorAll("#devitems tr[data-d]").forEach((tr) => tr.addEventListener("click", () => { ctx.onSelectDev(+tr.dataset.d); }));
    const it = items[dsel];
    $("devchecks").innerHTML = it ? (r.items[dsel] ? r.items[dsel].checks.split("; ").map((c) => {
      const m = c.match(/^(.*?): (.*) \((green|yellow|red)\)$/); return m ? `<tr><td>${m[1]}</td><td>${m[2]}</td><td>${chip(m[3])}</td></tr>` : "";
    }).join("") : "") : "";
    draw();
  }

  // ---------------------------------------------------------------------------------- add / delete
  function nextName(prefix) { let k = 1; while (items.some((x) => x.name === `${prefix} ${k}`)) k++; return `${prefix} ${k}`; }
  function add(kind, near) {
    const [x, y, z] = near;
    let it;
    if (kind === "drive") it = { kind, name: nextName("Drive"), profile: "drive", points: [[x - 15, y, z], [x + 15, y, z]] };
    if (kind === "ramp") { const sz = ctx.surfaceZ(x, y) ?? z + 100;
      it = { kind, name: nextName("Ramp"), profile: "decline", portal: [x, y, sz], centre: [x + 40, y], radius: 25, grade: 14, bottom: z, clockwise: true }; }
    if (kind === "shaft") { const sz = ctx.surfaceZ(x, y) ?? z + 100;
      it = { kind, name: nextName("Raise"), profile: "raise", collar: [x, y, sz], bottom: z, diameter: 4 }; }
    items.push(it); dsel = items.length - 1; syncPanel(); draw(); ctx.requestEval();
  }
  // copy the picked tunnel: "level" = one sublevel lower (ramps and shafts get deeper instead), "beside" = a copy
  // next to it. Returns a message for the page.
  function copy(mode, levelStep) {
    const it = items[dsel]; if (!it) return null;
    const L = levelStep;
    ctx.record();
    if (mode === "level") {
      if (it.kind === "drive") {
        const c = structuredClone(it); c.name = nextName(it.name.replace(/ \(copy.*$/, "") + " (copy)");
        c.points = it.points.map((q) => [q[0], q[1], q[2] - L]);
        items.push(c); dsel = items.length - 1;
      } else { it.bottom -= L; }
      syncPanel(); draw(); ctx.requestEval();
      return it.kind === "drive" ? `Copied ${it.name} one level down (${L} m).` : `${it.name} now goes ${L} m deeper (bottom RL ${it.bottom.toFixed(1)}).`;
    }
    const c = structuredClone(it); c.name = nextName(it.name.replace(/ \(copy.*$/, "") + " (copy)");
    if (mode === "next") {                   // drive: continue along its own line; ramp / shaft: along the stope strike
      const surf = (x, y, z) => ctx.surfaceZ(x, y) ?? z;
      let dx, dy;
      if (it.kind === "drive") {
        const P = it.points, a = P[0], b = P[P.length - 1], h = Math.hypot(b[0] - a[0], b[1] - a[1]) || 1;
        const k = h + (ctx.pillar ? ctx.pillar() : 6);
        dx = ((b[0] - a[0]) / h) * k; dy = ((b[1] - a[1]) / h) * k;
      } else {
        const sa = ((ctx.strike ? ctx.strike() : 90) * Math.PI) / 180, k = it.kind === "ramp" ? 2 * it.radius + 30 : 30;
        dx = Math.sin(sa) * k; dy = Math.cos(sa) * k;
      }
      translate(c, structuredClone(it), dx, dy, 0, false, surf);
      items.push(c); dsel = items.length - 1;
      syncPanel(); draw(); ctx.requestEval();
      return `Added ${c.name} along strike.`;
    }
    if (it.kind === "drive") {                 // beside = parallel, one drive width + 20 m to the side
      const P = it.points, a = P[0], b = P[P.length - 1], h = Math.hypot(b[0] - a[0], b[1] - a[1]) || 1;
      const nx = (b[1] - a[1]) / h, ny = -(b[0] - a[0]) / h, off = profileOf(it).width + 20;
      c.points = P.map((q) => [q[0] + nx * off, q[1] + ny * off, q[2]]);
    } else if (it.kind === "ramp") {          // a second spiral, two radii + 30 m east
      const dx = 2 * it.radius + 30;
      c.centre = [it.centre[0] + dx, it.centre[1]];
      const x = it.portal[0] + dx, y = it.portal[1];
      c.portal = [x, y, ctx.surfaceZ(x, y) ?? it.portal[2]];
    } else {
      const x = it.collar[0] + 30, y = it.collar[1];
      c.collar = [x, y, ctx.surfaceZ(x, y) ?? it.collar[2]];
    }
    items.push(c); dsel = items.length - 1;
    syncPanel(); draw(); ctx.requestEval();
    return `Added ${c.name}.`;
  }
  // paste a copied tunnel moved by (dx, dy) in plan; ramp portals and shaft collars sit on the ground
  function paste(item, dx, dy) {
    ctx.record();
    const c = structuredClone(item);
    c.name = nextName(String(item.name || item.kind).replace(/ \(copy.*$/, "") + " (copy)");
    translate(c, structuredClone(item), dx, dy, 0, false, (x, y, z) => ctx.surfaceZ(x, y) ?? z);
    items.push(c); dsel = items.length - 1;
    syncPanel(); draw(); ctx.requestEval();
    return c.name;
  }
  function refPoint(it) { // plan point and level the paste is aimed at
    if (it.kind === "ramp") return [it.centre[0], it.centre[1], it.bottom];
    if (it.kind === "shaft") return [it.collar[0], it.collar[1], it.bottom];
    const P = it.points, n = P.length;
    return P.reduce((a, q) => [a[0] + q[0] / n, a[1] + q[1] / n, a[2] + q[2] / n], [0, 0, 0]);
  }
  function del() { if (dsel < 0) return; items.splice(dsel, 1); dsel = -1; syncPanel(); draw(); ctx.requestEval(); }

  // ---------------------------------------------------------------------------------- wiring
  function wire() {
    for (const k of ["radius", "grade", "bottom", "diameter"]) bindRow("d_" + k, (key, v) => {
      const it = items[dsel]; if (!it) return; it[key.slice(2)] = v; draw(); ctx.requestEval(); });
    for (const k of ["leglen", "legaz", "leggrade"]) bindRow("d_" + k, (key, v) => {
      const it = items[dsel]; if (!it || it.kind !== "drive") return;
      const P = it.points, a = P[P.length - 2], b = P[P.length - 1];
      let h = hlen(a, b), az = azOf(a, b), g = h > 1e-6 ? (b[2] - a[2]) / h : 0;
      if (key === "d_leglen") h = v / Math.sqrt(1 + g * g);
      if (key === "d_legaz") az = v;
      if (key === "d_leggrade") g = v / 100;
      const r = (az * Math.PI) / 180;
      P[P.length - 1] = [a[0] + h * Math.sin(r), a[1] + h * Math.cos(r), a[2] + g * h];
      syncPanel(); draw(); ctx.requestEval();
    });
    $("d_clockwise").addEventListener("change", () => { const it = items[dsel]; if (it) { ctx.record(); it.clockwise = $("d_clockwise").checked; draw(); ctx.requestEval(); } });
    $("dprofile").addEventListener("change", () => { const it = items[dsel]; if (it && it.kind !== "shaft") { ctx.record(); it.profile = $("dprofile").value; syncPanel(); draw(); ctx.requestEval(); } });
    for (const k of PROF_KEYS) bindRow("p_" + k, (key, v) => {
      const it = items[dsel]; if (!it || it.kind === "shaft") return; settings.profiles[it.profile][key.slice(2)] = v; syncPanel(); draw(); ctx.requestEval(); });
    for (const k of SET_KEYS) bindRow("s_" + k, (key, v) => { settings[key.slice(2)] = v; ctx.requestEval(); });
  }

  return {
    load(list, sets) { items = structuredClone(list); if (sets) { settings = structuredClone(sets); for (const k of SET_KEYS) setRow("s_" + k, settings[k]); } dsel = -1; syncPanel(); draw(); },
    payload() { return { development: items, dev_settings: settings }; },
    bodies: () => meshes, handles: () => handles,
    select(i) { dsel = i; syncPanel(); draw(); }, deselect() { if (dsel !== -1) { dsel = -1; syncPanel(); draw(); } },
    selected: () => dsel, startDrag, startBodyDrag, moveDrag, endDrag, removeNode, showPanel, add, del, wire, copy,
    paste, refPoint, item: (i) => items[i],
    redrawHandles: () => drawHandles(),
    dragging: () => !!drag, items: () => items,
  };
}
