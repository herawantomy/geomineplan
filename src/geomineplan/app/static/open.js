// "Open" button (both pages): open a project from the projects folder, the demo, or make a new project from a
// block-model file and a topography file chosen on this computer. The files are copied into the projects folder.
const STD = [["x", "X centre"], ["y", "Y centre"], ["z", "Z centre"], ["dx", "Block size X"], ["dy", "Block size Y"],
  ["dz", "Block size Z"], ["density", "Density"], ["domain", "Geotech domain"]];

const CSS = `
.odlg { position:fixed; inset:0; z-index:30; background:rgba(23,50,79,.35); display:flex; align-items:center; justify-content:center; }
.odlg .box { width:560px; max-height:88vh; overflow-y:auto; background:var(--panel); border:3px solid #fff; border-radius:16px;
  box-shadow:0 8px 30px rgba(23,50,79,.35); padding:14px 16px; }
.odlg h3 { margin:10px 0 6px; font-size:12px; text-transform:uppercase; letter-spacing:.06em; color:#fff;
  background:linear-gradient(#4aa3ff,#2f7fe0); border-radius:10px; padding:4px 10px; }
.odlg .plist { display:flex; flex-wrap:wrap; gap:6px; }
.odlg .plist button.cur { border-color:var(--green); }
.odlg .f { display:grid; grid-template-columns:150px 1fr; gap:6px; align-items:center; margin:4px 0; }
.odlg select, .odlg input[type=text], .odlg input[type=number] { width:100%; background:#fff; color:var(--text);
  border:2px solid var(--line); border-radius:8px; padding:3px 5px; font:inherit; }
.odlg .cols { display:grid; grid-template-columns:1fr 1fr; gap:2px 12px; }
.odlg .err { color:#c0392b; font-weight:600; } .odlg .ok { color:#1d8a2e; font-weight:600; }
.odlg .top { display:flex; justify-content:space-between; align-items:center; }`;

// upload one file to <projects>/_uploads; returns the server's description or throws with its error
export async function uploadFile(kind, file) {
  const r = await fetch(`/api/upload?kind=${kind}&name=${encodeURIComponent(file.name)}`, { method: "POST", body: file })
    .then((x) => x.json()).catch(() => ({ error: "upload failed" }));
  if (r.error) throw new Error(r.error);
  return r;
}

export function addOpenButton() {
  const bar = document.getElementById("undobar");
  if (!bar || document.getElementById("openProj")) return;
  const st = document.createElement("style"); st.textContent = CSS; document.head.appendChild(st);
  const btn = document.createElement("button");
  btn.id = "openProj"; btn.innerHTML = "&#128193; Open"; btn.title = "Open a project, the demo, or a new block model + topography";
  bar.insertBefore(btn, bar.firstChild);
  btn.addEventListener("click", openDialog);
}

async function openDialog() {
  const dlg = document.createElement("div"); dlg.className = "odlg";
  dlg.innerHTML = `<div class="box">
    <div class="top"><b style="font-size:16px;color:#1e5fbf">Open project</b><button data-x="close">Close</button></div>
    <div class="hint" id="o_root"></div>
    <h3>Projects</h3><div class="plist" id="o_list"><span class="hint">loading...</span></div>
    <h3>New project from your files</h3>
    <div class="hint">Block model: CSV with one row per block (centre, size, grade, density) or a .DAT file.
      Topography: CSV of x, y, z grid points or a .tridb wireframe; without one the ground is the top of the block model
      (full models only). Files are copied into the projects folder; nothing else on your computer changes.</div>
    <div class="f"><label>Block model</label><input type="file" id="o_bm" accept=".csv,.dat"></div>
    <div class="hint" id="o_bminfo"></div>
    <div class="f"><label>Topography (optional)</label><input type="file" id="o_topo" accept=".csv,.tridb"></div>
    <div class="hint" id="o_topoinfo"></div>
    <div id="o_map" style="display:none">
      <div class="f"><label>Grade column</label><select id="o_grade"></select></div>
      <div class="f"><label>Grade unit</label><select id="o_unit"><option value="g/t">g/t (price per ounce)</option><option value="%">% (price per tonne of metal)</option></select></div>
      <div class="f"><label>Price / Recovery</label><div style="display:flex;gap:6px"><input type="number" id="o_price" step="any"><input type="number" id="o_rec" step="0.01" min="0" max="1" value="0.9"></div></div>
      <div class="f"><label>Block model holds</label><select id="o_type"><option value="full">every block (ore and waste)</option><option value="ore_only">ore blocks only</option></select></div>
      <div class="hint">Columns (pick yours; size and density can be numbers if the model has no column):</div>
      <div class="cols" id="o_cols"></div>
      <div class="f"><label>Project name</label><input type="text" id="o_name"></div>
      <div class="btns"><button class="primary" id="o_create">Create and open</button></div>
    </div>
    <div class="hint" id="o_msg"></div></div>`;
  document.body.appendChild(dlg);
  const q = (id) => dlg.querySelector("#" + id);
  const close = () => dlg.remove();
  dlg.addEventListener("click", (e) => { if (e.target === dlg || e.target.dataset.x === "close") close(); });
  const msg = (t, cls = "") => { q("o_msg").className = "hint " + cls; q("o_msg").textContent = t; };
  const post = (url, body) => fetch(url, { method: "POST", body: JSON.stringify(body) }).then((r) => r.json());

  const list = await fetch("/api/projects").then((r) => r.json()).catch(() => ({ projects: [] }));
  q("o_root").textContent = list.root ? `Projects folder: ${list.root}` : "";
  const L = q("o_list"); L.innerHTML = "";
  const demo = document.createElement("button"); demo.textContent = "Demo (made-up deposit)"; L.appendChild(demo);
  demo.onclick = async () => { msg("opening the demo..."); const r = await post("/api/projects/open", { demo: true });
    if (r.error) msg(r.error, "err"); else location.reload(); };
  for (const p of list.projects || []) {
    if (p.file.startsWith("demo/")) continue;
    const b = document.createElement("button"); b.textContent = p.name; b.title = p.file;
    if (p.file === list.current) b.className = "cur";
    b.onclick = async () => { msg(`opening ${p.name}...`); const r = await post("/api/projects/open", { file: p.file });
      if (r.error) msg(r.error, "err"); else location.reload(); };
    L.appendChild(b);
  }

  let bm = null, topo = null;
  const upload = async (kind, file) => {
    msg(`uploading ${file.name} (${(file.size / 1e6).toFixed(1)} MB)...`);
    const r = await fetch(`/api/upload?kind=${kind}&name=${encodeURIComponent(file.name)}`, { method: "POST", body: file })
      .then((x) => x.json()).catch(() => ({ error: "upload failed" }));
    if (r.error) { msg(r.error, "err"); return null; }
    msg(""); return r;
  };
  q("o_bm").onchange = async (e) => {
    const f = e.target.files[0]; if (!f) return;
    bm = await upload("blocks", f); if (!bm) return;
    const ex = bm.extent || {};
    const span = (k) => (ex[k] ? `${k} ${ex[k][0].toFixed(0)}-${ex[k][1].toFixed(0)}` : "");
    q("o_bminfo").textContent = `${bm.rows.toLocaleString()} blocks, ${bm.columns.length} columns; ${["x", "y", "z"].map(span).join(", ")}`;
    q("o_grade").innerHTML = bm.grades.map((c) => `<option>${c}</option>`).join("");
    q("o_unit").value = bm.unit; setPrice();
    const opts = (sel) => `<option value="">(none)</option>` + bm.columns.map((c) => `<option${c === sel ? " selected" : ""}>${c}</option>`).join("");
    q("o_cols").innerHTML = STD.map(([k, lab]) => {
      const num = ["dx", "dy", "dz"].includes(k) ? (bm.block_size[k] ?? "") : k === "density" ? 2.7 : null;
      const extra = num === null ? "" : `<input type="number" step="any" id="o_n_${k}" value="${num}" title="used when no column is picked" style="width:70px">`;
      return `<div class="f" style="grid-template-columns:96px 1fr auto"><label>${lab}</label><select id="o_c_${k}">${opts(bm.guess[k])}</select>${extra}</div>`;
    }).join("");
    q("o_name").value = f.name.replace(/\.[^.]+$/, "").replace(/[^A-Za-z0-9_-]+/g, "_");
    q("o_map").style.display = "block";
  };
  const setPrice = () => { q("o_price").value = q("o_unit").value === "g/t" ? 2300 : 9000; };
  q("o_unit").onchange = setPrice;
  q("o_topo").onchange = async (e) => {
    const f = e.target.files[0]; if (!f) { topo = null; return; }
    topo = await upload("topo", f);
    q("o_topoinfo").textContent = topo ? `${topo.name} (${topo.mb} MB) ready` : "";
  };
  q("o_create").onclick = async () => {
    if (!bm) return;
    const columns = {};
    for (const [k] of STD) {
      const v = q(`o_c_${k}`).value;
      if (v) columns[k] = v;
      else if (["x", "y", "z"].includes(k)) { msg(`pick the ${k} column`, "err"); return; }
    }
    // numbers fill in only where no column is picked
    const size = ["dx", "dy", "dz"].map((k) => parseFloat(q(`o_n_${k}`).value) || 0);
    if (["dx", "dy", "dz"].some((k, i) => !columns[k] && !(size[i] > 0))) { msg("give the block size where there is no column", "err"); return; }
    const density = columns.density ? null : parseFloat(q("o_n_density").value);
    msg("building the project (reading the model, making a starting pit)...");
    q("o_create").disabled = true;
    const r = await post("/api/projects/create", {
      blocks: bm.file, blocks_name: bm.name, topo: topo ? topo.file : null, name: q("o_name").value,
      grade: q("o_grade").value, unit: q("o_unit").value, price: parseFloat(q("o_price").value),
      recovery: parseFloat(q("o_rec").value), model_type: q("o_type").value, columns,
      block_size: size.length ? size : null, density });
    q("o_create").disabled = false;
    if (r.error) msg(r.error, "err"); else { msg("opened - loading...", "ok"); location.reload(); }
  };
}
