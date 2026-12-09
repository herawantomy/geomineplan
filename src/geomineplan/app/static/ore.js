// Ore (block model) layer for both pages: "dots" at the block centroids, or "blocks" drawn at each block's own size
// (dx, dy, dz from the model), coloured by grade. Blocks use one instanced mesh, so tens of thousands stay fast.
import * as THREE from "three";

export function createOreLayer(scene, ore, zRef, colourOf, { visible = true, opacity = 0.8 } = {}) {
  const n = ore.x.length;
  const gs = [...ore.g].sort((a, b) => a - b), gmax = gs[Math.floor(gs.length * 0.98)] || 1;
  const colour = (g) => colourOf(Math.log1p(g) / Math.log1p(gmax));
  const size = (k, a) => (ore[a] ? ore[a][k] : ore[a + "_all"] ?? ore.size) || ore.size;
  let mode = "dots", gmin = 0, obj = null, shown = visible;

  function build() {
    if (obj) { scene.remove(obj); obj.geometry.dispose(); obj.material.dispose(); obj = null; }
    const keep = [];
    for (let k = 0; k < n; k++) if (ore.g[k] >= gmin) keep.push(k);
    if (mode === "dots") {
      const pos = new Float32Array(keep.length * 3), col = new Float32Array(keep.length * 3);
      keep.forEach((k, i) => { pos.set([ore.x[k], ore.y[k], ore.z[k] - zRef], 3 * i); col.set(colour(ore.g[k]), 3 * i); });
      const g = new THREE.BufferGeometry();
      g.setAttribute("position", new THREE.BufferAttribute(pos, 3));
      g.setAttribute("color", new THREE.BufferAttribute(col, 3));
      obj = new THREE.Points(g, new THREE.PointsMaterial({ size: ore.size * 0.8, vertexColors: true, transparent: true, opacity }));
    } else {
      obj = new THREE.InstancedMesh(new THREE.BoxGeometry(1, 1, 1),
        new THREE.MeshStandardMaterial({ roughness: 0.7, transparent: opacity < 1, opacity }), Math.max(keep.length, 1));
      const m = new THREE.Matrix4(), q = new THREE.Quaternion(), p = new THREE.Vector3(), s = new THREE.Vector3(), c = new THREE.Color();
      keep.forEach((k, i) => {
        p.set(ore.x[k], ore.y[k], ore.z[k] - zRef);
        s.set(size(k, "dx") * 0.96, size(k, "dy") * 0.96, size(k, "dz") * 0.96);   // a hairline gap shows the block edges
        obj.setMatrixAt(i, m.compose(p, q, s));
        obj.setColorAt(i, c.setRGB(...colour(ore.g[k])));
      });
      obj.count = keep.length;
      obj.instanceMatrix.needsUpdate = true;
      if (obj.instanceColor) obj.instanceColor.needsUpdate = true;
    }
    obj.visible = shown;
    scene.add(obj);
  }
  build();
  return {
    setMode(m) { mode = m; build(); },
    mode: () => mode,
    setMin(v) { gmin = v || 0; build(); },
    toggle() { shown = !shown; if (obj) obj.visible = shown; return shown; },
    get visible() { return shown; },
  };
}
