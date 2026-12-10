// Block-model layer for both pages: "dots" at the block centroids, or "blocks" drawn at each block's own size
// (dx, dy, dz from the model). Coloured by grade, by ore / waste, or by a code column of the model (domain,
// resource class...), with a legend in the view. Blocks use one instanced mesh, so tens of thousands stay fast.
// ore.o = 1 for ore, 0 for waste (below the cut-off); ore.cat = {column: {v: codes, labels: [...]}}.
import * as THREE from "three";

const CAT = ["#e6194b", "#3cb44b", "#4363d8", "#f58231", "#911eb4", "#42d4f4", "#f032e6", "#bfef45", "#fabed4",
  "#469990", "#dcbeff", "#9a6324", "#fffac8", "#800000", "#aaffc3", "#808000", "#ffd8b1", "#000075", "#a9a9a9", "#000000"];
const ORE = "#e8543a", WASTE = "#9aa3ad";
const rgb = (hex) => { const c = new THREE.Color(hex); return [c.r, c.g, c.b]; };
const CSS = `
.oleg { position:fixed; left:12px; bottom:100px; z-index:6; background:rgba(255,255,255,.9); border:1px solid #c8d3df;
  border-radius:8px; padding:6px 8px; font:12px system-ui, sans-serif; color:#17324f; max-width:220px; }
.oleg b { display:block; margin-bottom:3px; }
.oleg .ramp { display:flex; align-items:stretch; gap:6px; }
.oleg .bar { width:14px; height:120px; border-radius:3px; }
.oleg .ticks { display:flex; flex-direction:column; justify-content:space-between; height:120px; }
.oleg .sw { display:inline-block; width:12px; height:12px; border-radius:2px; margin-right:6px; vertical-align:-2px; }
.oleg .note { color:#5b7085; font-size:11px; margin-top:3px; }`;

export function createOreLayer(scene, ore, zRef, colourOf, { visible = true, opacity = 0.8 } = {}) {
  const n = ore.x.length;
  const isOre = (k) => !ore.o || ore.o[k] === 1;
  const og = ore.g.filter((_, k) => isOre(k)).sort((a, b) => a - b);
  const gmax = og[Math.floor(og.length * 0.98)] || Math.max(...ore.g, 1) || 1;
  const gradeT = (g) => Math.log1p(Math.max(g, 0)) / Math.log1p(gmax);
  const size = (k, a) => (ore[a] ? ore[a][k] : ore[a + "_all"] ?? ore.size) || ore.size;
  const hasWaste = !!ore.o && ore.o.some((v) => v === 0);
  let mode = "dots", gmin = 0, obj = null, shown = visible, by = "grade", waste = false;

  if (!document.getElementById("oleg-css")) {
    const st = document.createElement("style"); st.id = "oleg-css"; st.textContent = CSS; document.head.appendChild(st);
  }
  const leg = document.createElement("div"); leg.className = "oleg"; document.body.appendChild(leg);

  function colour(k) {
    if (by === "orewaste") return rgb(isOre(k) ? ORE : WASTE);
    if (by.startsWith("cat:")) { const c = ore.cat[by.slice(4)]; return rgb(CAT[c.v[k] % CAT.length]); }
    return colourOf(gradeT(ore.g[k]));
  }
  function legend() {
    const fmt = (v) => (v >= 10 ? v.toFixed(0) : v >= 1 ? v.toFixed(1) : v.toFixed(2));
    const what = waste ? "ore + waste blocks" : "ore blocks";
    if (by === "orewaste") {
      leg.innerHTML = `<b>Ore / waste</b><div><span class="sw" style="background:${ORE}"></span>ore</div>`
        + `<div><span class="sw" style="background:${WASTE}"></span>waste (below cut-off)</div>`
        + `<div class="note">${hasWaste ? "" : "the model holds ore blocks only; "}cut-off at the prices when the project opened</div>`;
    } else if (by.startsWith("cat:")) {
      const c = ore.cat[by.slice(4)];
      leg.innerHTML = `<b>${by.slice(4)}</b>` + c.labels.map((l, i) => `<div><span class="sw" style="background:${CAT[i % CAT.length]}"></span>${l}</div>`).join("")
        + `<div class="note">${what}</div>`;
    } else {
      const stops = [0, 0.25, 0.5, 0.75, 1].map((t) => `rgb(${colourOf(t).map((v) => Math.round(v * 255)).join(",")})`);
      const ticks = [1, 0.75, 0.5, 0.25, 0].map((t) => (t === 1 ? "&ge; " : "") + fmt(Math.expm1(t * Math.log1p(gmax))));
      leg.innerHTML = `<b>${ore.element} (${ore.unit})</b><div class="ramp"><div class="bar" style="background:linear-gradient(to top,${stops.join(",")})"></div>`
        + `<div class="ticks">${ticks.map((t) => `<span>${t}</span>`).join("")}</div></div>`
        + `<div class="note">${what}${gmin > 0 ? `, grade &ge; ${gmin}` : ""}</div>`;
    }
    leg.style.display = shown ? "" : "none";
  }

  function build() {
    if (obj) { scene.remove(obj); obj.geometry.dispose(); obj.material.dispose(); obj = null; }
    const keep = [];
    for (let k = 0; k < n; k++) if (ore.g[k] >= gmin && (waste || isOre(k))) keep.push(k);
    if (mode === "dots") {
      const pos = new Float32Array(keep.length * 3), col = new Float32Array(keep.length * 3);
      keep.forEach((k, i) => { pos.set([ore.x[k], ore.y[k], ore.z[k] - zRef], 3 * i); col.set(colour(k), 3 * i); });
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
        obj.setColorAt(i, c.setRGB(...colour(k)));
      });
      obj.count = keep.length;
      obj.instanceMatrix.needsUpdate = true;
      if (obj.instanceColor) obj.instanceColor.needsUpdate = true;
    }
    obj.visible = shown;
    scene.add(obj);
    legend();
  }

  // "Colour by" and "waste too" controls, put after the given element (the show-as-blocks button)
  function addControls(after) {
    if (!after || document.getElementById("oreBy")) return;
    const sel = document.createElement("select");
    sel.id = "oreBy"; sel.title = "Colour the blocks by grade, by ore / waste, or by a code column of the block model";
    sel.innerHTML = `<option value="grade">Colour: grade</option><option value="orewaste">Colour: ore / waste</option>`
      + Object.keys(ore.cat || {}).map((c) => `<option value="cat:${c}">Colour: ${c}</option>`).join("");
    sel.onchange = () => { by = sel.value; if (by === "orewaste" && hasWaste && !waste) { waste = true; cb.checked = true; } if (!shown) api.toggle(); build(); };
    const lab = document.createElement("label");
    lab.title = "Also show the blocks below the cut-off (a sample when the model is large)";
    lab.style.cssText = "display:inline-flex;align-items:center;gap:4px;font-size:12px";
    const cb = document.createElement("input"); cb.type = "checkbox"; cb.id = "oreWaste"; cb.disabled = !hasWaste;
    cb.onchange = () => { waste = cb.checked; if (!shown) api.toggle(); build(); };
    lab.append(cb, document.createTextNode(hasWaste ? "waste blocks too" : "no waste blocks in model"));
    after.after(sel, lab);
  }

  build();
  const api = {
    setMode(m) { mode = m; build(); },
    mode: () => mode,
    setMin(v) { gmin = v || 0; build(); },
    setColourBy(v) { by = v; build(); },
    setWaste(v) { waste = !!v; build(); },
    addControls,
    toggle() { shown = !shown; if (obj) obj.visible = shown; leg.style.display = shown ? "" : "none"; return shown; },
    get visible() { return shown; },
  };
  return api;
}
