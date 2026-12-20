// "Open" button (both pages): open a project from the projects folder, the demo, or make a new project from a
// block-model file and a topography file chosen on this computer. The files are copied into the projects folder.
const STD = [["x", "X centre"], ["y", "Y centre"], ["z", "Z centre"], ["dx", "Block size X"], ["dy", "Block size Y"],
  ["dz", "Block size Z"], ["density", "Density"], ["domain", "Geotech domain"]];

const CSS = `
.odlg { position:fixed; inset:0; z-index:30; background:rgba(23,50,79,.35); display:flex; align-items:center; justify-content:center; }
.odlg .box { width:560px; max-height:88vh; overflow-y:auto; background:var(--panel); border:1px solid var(--line); border-radius:10px;
  box-shadow:0 12px 36px rgba(16,32,56,.3); padding:14px 16px; }
.odlg h3 { margin:12px 0 6px; font-size:11px; text-transform:uppercase; letter-spacing:.08em; color:#34465a;
  background:var(--sec, #eef2f7); border-left:3px solid var(--accent); border-radius:4px; padding:5px 9px; }
.odlg .plist { display:flex; flex-wrap:wrap; gap:6px; }
.odlg .plist button.cur { border-color:var(--accent); color:var(--accent); font-weight:600; }
.odlg .f { display:grid; grid-template-columns:150px 1fr; gap:6px; align-items:center; margin:4px 0; }
.odlg select, .odlg input[type=text], .odlg input[type=number] { width:100%; background:#fff; color:var(--text);
  border:1px solid var(--line); border-radius:5px; padding:3px 6px; font:inherit; }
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
    <div class="top"><b style="font-size:16px;color:var(--text)">Open project</b><button data-x="close">Close</button></div>
    <div class="hint" id="o_root"></div>
    <h3>Projects</h3><div class="plist" id="o_list"><span class="hint">loading...</span></div>
    <h3>New project from your files</h3>
    <div class="hint">Block model: CSV with one row per block (centre, size, grade, density) or a .DAT file.
      Topography: CSV of x, y, z grid points, ASCII grid (.asc), DXF (triangles or contours) or a .tridb wireframe; without one the ground is the top of the block model
      (full models only). Files are copied into the projects folder; nothing else on your computer changes.</div>
    <div class="f"><label>Block model</label><input type="file" id="o_bm" accept=".csv,.dat"></div>
    <div class="hint" id="o_bminfo"></div>
    <div class="f"><label>Topography (optional)</label><input type="file" id="o_topo" accept=".csv,.asc,.dxf,.tridb"></div>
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
  const demo = document.createElement("button"); demo.textContent = "Demo"; demo.title = "A made-up deposit to try the app"; L.appendChild(demo);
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

// ---- side panel: put a new block model and / or topography into the open project (not a new project)
const RCSS = `
.rpl .f { display:grid; grid-template-columns:110px 1fr; gap:6px; align-items:center; margin:3px 0; font-size:12px; }
.rpl .f input[type=file] { font-size:11px; max-width:100%; }
.rpl .cols .f { grid-template-columns:110px 1fr auto; }
.rpl .cols select { max-width:120px; }
.rpl .err { color:#c0392b; } .rpl .ok { color:#1e7e34; }`;
export async function addReplacePanel() {
  const link = document.querySelector("#panel a.mode");
  if (!link || document.getElementById("r_box")) return;
  const r0 = await fetch("/api/projects/needs").then((r) => r.json()).catch(() => ({ error: "x" }));
  const box = document.createElement("div"); box.id = "r_box"; box.className = "rpl";
  if (r0.error) {
    box.innerHTML = `<h2>Block model &amp; topography</h2><div class="hint">The demo keeps its own data: use Open to make a project from your files.</div>`;
    link.after(box); return;
  }
  const st = document.createElement("style"); st.textContent = RCSS; document.head.appendChild(st);
  const cur = r0.files || {};
  box.innerHTML = `<h2>Block model &amp; topography</h2>
    <div class="hint">Now: ${cur.blocks || "?"} &middot; ${cur.topography || "?"}. Choose a new file to replace it in this project;
      design, costs, EBITDA settings and saves stay, old files are kept. Press Save first.</div>
    <div class="f"><label>New block model</label><input type="file" id="r_bm" accept=".csv,.dat"></div>
    <div class="hint" id="r_bminfo"></div>
    <div class="cols" id="r_cols"></div>
    <div class="f"><label>New topography</label><input type="file" id="r_topo" accept=".csv,.asc,.dxf,.tridb"></div>
    <div class="hint" id="r_topoinfo"></div>
    <div class="btns"><button class="primary" id="r_go" disabled>Replace and reload</button></div>
    <div class="hint" id="r_msg"></div>`;
  link.after(box);
  const q = (id) => box.querySelector("#" + id);
  const msg = (t, cls = "") => { q("r_msg").className = "hint " + cls; q("r_msg").textContent = t; };
  const post = (url, body) => fetch(url, { method: "POST", body: JSON.stringify(body) }).then((r) => r.json());
  const upload = async (kind, file) => {
    msg(`uploading ${file.name} (${(file.size / 1e6).toFixed(1)} MB)...`);
    try { const r = await uploadFile(kind, file); msg(""); return r; } catch (e) { msg(e.message, "err"); return null; }
  };
  // ---- replace the block model / topography of the open project
  let rbm = null, rtopo = null;
  const needs = r0.needs;
  const rReady = () => { q("r_go").disabled = !(rbm || rtopo); };
  q("r_bm").onchange = async (e) => {
    const f = e.target.files[0]; rbm = null; q("r_cols").innerHTML = ""; q("r_bminfo").textContent = ""; rReady();
    if (!f) return;
    rbm = await upload("blocks", f); if (!rbm) return;
    q("r_bminfo").textContent = `${rbm.rows.toLocaleString()} blocks, ${rbm.columns.length} columns - match the columns the project uses:`;
    const low = (c) => String(c).toLowerCase();
    const guess = (n) => rbm.guess[n] || rbm.columns.find((c) => low(c) === low(n))
      || (n === "mined" ? null : rbm.columns.find((c) => low(c).startsWith(low(n)))) || "";
    q("r_cols").innerHTML = needs.map((n) => {
      const g = guess(n.name);
      const num = ["dx", "dy", "dz"].includes(n.name) ? (rbm.block_size[n.name] ?? "") : n.label.startsWith("density") ? 2.7 : null;
      const extra = num === null ? "" : `<input type="number" step="any" id="r_n_${n.name}" value="${num}" title="used when no column is picked" style="width:70px">`;
      const opts = `<option value="">(none)</option>` + rbm.columns.map((c) => `<option${c === g ? " selected" : ""}>${c}</option>`).join("");
      return `<div class="f" style="grid-template-columns:130px 1fr auto"><label>${n.label}${n.required ? "" : " (optional)"}</label><select id="r_c_${n.name}" data-n="${n.name}">${opts}</select>${extra}</div>`;
    }).join("");
    rReady();
  };
  q("r_topo").onchange = async (e) => {
    const f = e.target.files[0]; rtopo = null; q("r_topoinfo").textContent = ""; rReady();
    if (!f) return;
    rtopo = await upload("topo", f);
    q("r_topoinfo").textContent = rtopo ? `${rtopo.name} (${rtopo.mb} MB) ready` : ""; rReady();
  };
  q("r_go").onclick = async () => {
    const body = { blocks: rbm ? rbm.file : null, topo: rtopo ? rtopo.file : null };
    if (rbm) {
      const columns = {}, size = [];
      let density = null;
      for (const n of needs) {
        const v = q(`r_c_${n.name}`).value, numEl = q(`r_n_${n.name}`);
        if (v) { columns[n.name] = v; continue; }
        if (["dx", "dy", "dz"].includes(n.name) && parseFloat(numEl.value) > 0) continue;
        if (numEl && n.label.startsWith("density") && parseFloat(numEl.value) > 0) { density = parseFloat(numEl.value); continue; }
        if (n.required) { msg(`pick the column for ${n.label}`, "err"); return; }
      }
      for (const k of ["dx", "dy", "dz"]) size.push(parseFloat(q(`r_n_${k}`).value) || 0);
      const dn = needs.find((n) => n.label.startsWith("density"));
      if (density && dn && dn.name !== "density") { msg(`the project reads density from the column '${dn.name}': pick a column`, "err"); return; }
      Object.assign(body, { columns, block_size: size.every((v) => v > 0) ? size : null, density });
    }
    msg("replacing (reading the files, checking they overlap)...");
    q("r_go").disabled = true;
    const r = await post("/api/projects/replace", body);
    q("r_go").disabled = false;
    if (r.error) msg(r.error, "err"); else { msg("replaced - loading...", "ok"); location.reload(); }
  };

}
