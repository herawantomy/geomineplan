// Block-model layer for both pages: "dots" at the block centroids, or "blocks" drawn at each block's own size
// (dx, dy, dz from the model). Coloured by grade, by ore / waste, or by a code column of the model (domain,
// resource class...), with a legend in the view. Blocks use one instanced mesh, so tens of thousands stay fast.
// ore.o = 1 for ore, 0 for waste (below the cut-off); ore.cat = {column: {v: codes, labels: [...]}}.
import * as THREE from "three";

const CAT = ["#e6194b", "#3cb44b", "#4363d8", "#f58231", "#911eb4", "#42d4f4", "#f032e6", "#bfef45", "#fabed4",
  "#469990", "#dcbeff", "#9a6324", "#fffac8", "#800000", "#aaffc3", "#808000", "#ffd8b1", "#000075", "#a9a9a9", "#000000"];
const ORE = "#e8543a", WASTE = "#9aa3ad";
// grade classes as in mining software: cool colours for low grade, hot for high (blue - cyan - green - yellow - orange - red - magenta)
const CLASS = ["#3b4cc0", "#2a9df4", "#22b8a7", "#55c443", "#c3dd3a", "#ffd23f", "#ff9f1c", "#f0532d", "#d7191c", "#b3125f"];
const niceUp = (v) => { if (!(v > 0)) return 0; const e = 10 ** Math.floor(Math.log10(v)), m = v / e;
  return [1, 1.5, 2, 2.5, 3, 4, 5, 7.5, 10].map((k) => k * e).find((x) => x >= m * e * 0.999) || 10 * e; };
// rounded class limits from the ore grades (about 6 classes, more in the high grades)
export function defaultBreaks(g) {
  const v = g.filter((x) => x > 0).sort((a, b) => a - b);
  if (!v.length) return [1];
  const q = (p) => v[Math.min(v.length - 1, Math.floor(p * v.length))];
  const out = [...new Set([0.1, 0.3, 0.5, 0.7, 0.85, 0.95].map((p) => niceUp(q(p))))].filter((x) => x > 0).sort((a, b) => a - b);
  return out.length ? out : [niceUp(q(0.5))];
}
const classColour = (k, n) => CLASS[Math.round((k * (CLASS.length - 1)) / Math.max(n, 1))];
const rgb = (hex) => { const c = new THREE.Color(hex); return [c.r, c.g, c.b]; };
const CSS = `
.oleg { position:fixed; left:12px; bottom:100px; z-index:6; background:rgba(255,255,255,.9); border:1px solid #c8d3df;
  border-radius:8px; padding:6px 8px; font:12px system-ui, sans-serif; color:#17324f; max-width:220px; }
.oleg b { display:block; margin-bottom:3px; }
.oleg .ramp { display:flex; align-items:stretch; gap:6px; }
.oleg .bar { width:14px; height:120px; border-radius:3px; }
.oleg .ticks { display:flex; flex-direction:column; justify-content:space-between; height:120px; }
.oleg .sw { display:inline-block; width:12px; height:12px; border-radius:2px; margin-right:6px; vertical-align:-2px; }
.oleg .note { color:#5b7085; font-size:11px; margin-top:3px; }
.oleg .cl { display:grid; grid-template-columns:18px 1fr auto; gap:4px; align-items:center; line-height:17px; }
.oleg .cl .n { color:#5b7085; font-size:11px; text-align:right; padding-left:8px; }
.oleg .sw { border:1px solid rgba(0,0,0,.15); }
.oleg > b:first-child { display:flex; align-items:center; gap:8px; cursor:pointer; user-select:none; }
.oleg .olmin { margin-left:auto; border:0; background:none; font:16px/1 system-ui, sans-serif; color:inherit; cursor:pointer;
  padding:2px 4px; min-width:24px; min-height:24px; }
.oleg.min > :not(b:first-child) { display:none; }
.oleg.min > b:first-child { margin-bottom:0; }`;
// minimised legend: remembered in the browser; phones start minimised
const MIN_KEY = "geomineplan_legend_min";
const legendMin = () => { const v = localStorage.getItem(MIN_KEY); return v === null ? matchMedia("(max-width: 700px)").matches : v === "1"; };

export function createOreLayer(scene, ore, zRef, colourOf, { visible = true, opacity = 0.8 } = {}) {
  const n = ore.x.length;
  const isOre = (k) => !ore.o || ore.o[k] === 1;
  const og = ore.g.filter((_, k) => isOre(k)).sort((a, b) => a - b);
  const gmax = og[Math.floor(og.length * 0.98)] || Math.max(...ore.g, 1) || 1;
  const gradeT = (g) => Math.log1p(Math.max(g, 0)) / Math.log1p(gmax);
  const size = (k, a) => (ore[a] ? ore[a][k] : ore[a + "_all"] ?? ore.size) || ore.size;
  const hasWaste = !!ore.o && ore.o.some((v) => v === 0);
  let mode = "dots", gmin = 0, obj = null, shown = visible, by = "classes", waste = false;
  let breaks = defaultBreaks(ore.g.filter((_, k) => isOre(k)));
  const classOf = (g) => { let k = 0; while (k < breaks.length && g >= breaks[k]) k++; return k; };

  if (!document.getElementById("oleg-css")) {
    const st = document.createElement("style"); st.id = "oleg-css"; st.textContent = CSS; document.head.appendChild(st);
  }
  const leg = document.createElement("div"); leg.className = "oleg"; document.body.appendChild(leg);
  leg.addEventListener("click", (e) => {   // the title bar (or its button) minimises / opens the legend
    if (!e.target.closest(".oleg > b:first-child")) return;
    const min = !leg.classList.contains("min");
    localStorage.setItem(MIN_KEY, min ? "1" : "0");
    legend();
  });

  function colour(k) {
    if (by === "orewaste") return rgb(isOre(k) ? ORE : WASTE);
    if (by === "classes") return rgb(classColour(classOf(ore.g[k]), breaks.length));
    if (by.startsWith("cat:")) { const c = ore.cat[by.slice(4)]; return rgb(CAT[c.v[k] % CAT.length]); }
    return colourOf(gradeT(ore.g[k]));
  }
  function legend() {
    const fmt = (v) => String(+v.toFixed(v >= 10 ? 1 : v >= 1 ? 2 : 3));
    const what = waste ? "ore + waste blocks" : "ore blocks";
    if (by === "classes") {
      const n = breaks.length, lab = (k) => (k === 0 ? `&lt; ${fmt(breaks[0])}` : k === n ? `&ge; ${fmt(breaks[n - 1])}` : `${fmt(breaks[k - 1])} &ndash; ${fmt(breaks[k])}`);
      const cnt = new Array(n + 1).fill(0);
      for (let k = 0; k < ore.g.length; k++) if (ore.g[k] >= gmin && (waste || isOre(k))) cnt[classOf(ore.g[k])]++;
      leg.innerHTML = `<b>${ore.element} (${ore.unit})</b>` + [...Array(n + 1).keys()].reverse().map((k) =>
        `<div class="cl"><span class="sw" style="background:${classColour(k, n)}"></span><span>${lab(k)}</span><span class="n">${cnt[k].toLocaleString()}</span></div>`).join("")
        + `<div class="note">${what}${gmin > 0 ? `, grade &ge; ${gmin}` : ""}; limits editable in the panel</div>`;
    } else if (by === "orewaste") {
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
    const min = legendMin(), t = leg.querySelector("b");
    leg.classList.toggle("min", min);
    if (t) t.insertAdjacentHTML("beforeend", `<button class="olmin" type="button" title="${min ? "Show the legend" : "Minimise the legend"}" aria-label="${min ? "Show the legend" : "Minimise the legend"}">${min ? "+" : "&minus;"}</button>`);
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
    sel.innerHTML = `<option value="classes">Colour: grade classes</option><option value="grade">Colour: grade (continuous)</option><option value="orewaste">Colour: ore / waste</option>`
      + Object.keys(ore.cat || {}).map((c) => `<option value="cat:${c}">Colour: ${c}</option>`).join("");
    sel.onchange = () => { by = sel.value; if (by === "orewaste" && hasWaste && !waste) { waste = true; cb.checked = true; } if (!shown) api.toggle(); build(); };
    const lab = document.createElement("label");
    lab.title = "Also show the blocks below the cut-off (a sample when the model is large)";
    lab.style.cssText = "display:inline-flex;align-items:center;gap:4px;font-size:12px";
    const cb = document.createElement("input"); cb.type = "checkbox"; cb.id = "oreWaste"; cb.disabled = !hasWaste;
    cb.onchange = () => { waste = cb.checked; if (!shown) api.toggle(); build(); };
    lab.append(cb, document.createTextNode(hasWaste ? "waste blocks too" : "no waste blocks in model"));
    const lim = document.createElement("input");
    lim.type = "text"; lim.id = "oreBreaks"; lim.value = breaks.join(", ");
    lim.title = `Class limits in ${ore.unit}, separated by commas (e.g. 0.5, 1, 2, 5, 10); empty = automatic`;
    lim.style.cssText = "width:100%;margin-top:4px";
    lim.onchange = () => {
      const v = lim.value.split(/[,;\s]+/).map(Number).filter((x) => Number.isFinite(x) && x > 0).sort((a, b) => a - b);
      breaks = v.length ? [...new Set(v)].slice(0, 9) : defaultBreaks(ore.g.filter((_, k) => isOre(k)));
      lim.value = breaks.join(", ");
      by = "classes"; sel.value = "classes"; if (!shown) api.toggle(); build();
    };
    const limRow = document.createElement("div");
    limRow.className = "hint"; limRow.id = "oreBreaksRow"; limRow.style.flexBasis = "100%";
    limRow.append(document.createTextNode(`Grade class limits (${ore.unit}):`), lim);
    const showLim = () => { limRow.style.display = by === "classes" ? "" : "none"; };
    sel.addEventListener("change", showLim); showLim();
    after.after(sel, lab, limRow);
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
