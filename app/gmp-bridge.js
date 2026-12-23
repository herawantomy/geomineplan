// GeoMinePlan in the browser - page side. Loaded first by index.html and stope.html of the site copy of the app.
// The app's own pages call fetch("/api/..."); here those calls go to a Web Worker that runs the package's Python
// (Pyodide) instead of the local server. Exports come back as browser downloads.
(function () {
  "use strict";
  if (!localStorage.getItem("geomineplan_theme")) localStorage.setItem("geomineplan_theme", "dark");  // dark by default
  document.documentElement.dataset.theme = localStorage.getItem("geomineplan_theme");

  // ------------------------------------------------------------------ loading screen
  const css = `
  #gmpLoad { position:fixed; inset:0; z-index:9999; display:flex; align-items:center; justify-content:center;
             background:#0d1520; color:#e7eef8; font:15px/1.45 "Segoe UI", system-ui, sans-serif; padding:20px; }
  #gmpLoad .box { width:min(440px, 100%); }
  #gmpLoad h1 { font-size:22px; margin:0 0 4px; color:#8cc8ff; }
  #gmpLoad .bar { height:10px; border-radius:6px; background:#22324a; overflow:hidden; margin:14px 0 8px; }
  #gmpLoad .bar i { display:block; height:100%; width:2%; background:linear-gradient(90deg,#4aa3ff,#38d14f); transition:width .3s; }
  #gmpLoad .st { color:#b9c8dc; font-size:13px; min-height:2.9em; word-break:break-word; }
  #gmpLoad .note { color:#9fb2c9; font-size:12.5px; margin-top:14px; }
  #gmpLoad a { color:#8cc8ff; }
  #gmpLoad.err .bar i { background:#ff5a4a; }
  #gmpAtlas { display:inline-block; margin:2px 0 6px; font-size:12.5px; font-weight:600; color:#1d5fb8; text-decoration:none; }
  html[data-theme=dark] #gmpAtlas { color:#8cc8ff; } #gmpAtlas:hover { text-decoration:underline; }`;
  const st = document.createElement("style"); st.textContent = css; document.head.appendChild(st);
  const box = document.createElement("div"); box.id = "gmpLoad";
  box.innerHTML = `<div class="box"><h1>GeoMinePlan</h1>
    <div>Starting the full app in your browser: Python, numpy, pandas and scipy run here, on this device.</div>
    <div class="bar"><i></i></div><div class="st">Starting...</div>
    <div class="note">First visit downloads about <b id="gmpMB">40</b> MB (cached by the browser afterwards).
    Nothing you do here leaves this device. <a href="../">Back to the atlas</a></div></div>`;
  const show = () => { if (!box.isConnected) document.body.prepend(box); };
  if (document.body) show(); else document.addEventListener("DOMContentLoaded", show);
  const bar = box.querySelector(".bar i"), line = box.querySelector(".st");
  const t0 = performance.now();

  // ------------------------------------------------------------------ worker
  const worker = new Worker(new URL("./gmp-worker.js", document.currentScript.src), { type: "module" });
  let ready, failed;
  const whenReady = new Promise((ok, bad) => { ready = ok; failed = bad; });
  const pending = new Map();
  let next = 1;
  worker.onmessage = (e) => {
    const m = e.data;
    if (m.type === "progress") {
      if (m.total) { box.querySelector("#gmpMB").textContent = Math.round(m.total); bar.style.width = Math.max(2, Math.min(100, 100 * m.done / m.total)) + "%"; }
      if (m.text) line.textContent = m.text;
    } else if (m.type === "ready") {
      if (m.info.project) sessionStorage.setItem("gmp_project", m.info.project);
      window.gmpInfo = { ...m.info, page_seconds: Math.round((performance.now() - t0) / 100) / 10 };
      console.info("GeoMinePlan in the browser ready", window.gmpInfo);
      box.remove(); ready();
    } else if (m.type === "failed") {
      box.classList.add("err"); line.textContent = "Could not start: " + m.error; failed(new Error(m.error));
    } else if (m.type === "reply") {
      const p = pending.get(m.id); pending.delete(m.id); if (p) p(m);
    }
  };
  worker.postMessage({ type: "boot", project: sessionStorage.getItem("gmp_project"), work: sessionStorage.getItem("gmp_work") });

  function download(name, data) {
    const url = URL.createObjectURL(new Blob([data], { type: "application/octet-stream" }));
    const a = document.createElement("a"); a.href = url; a.download = name; document.body.appendChild(a); a.click();
    setTimeout(() => { URL.revokeObjectURL(url); a.remove(); }, 4000);
  }

  // ------------------------------------------------------------------ fetch("/api/...") -> worker
  const realFetch = window.fetch.bind(window);
  window.fetch = async function (input, init) {
    const url = typeof input === "string" ? input : input.url;
    const i = url.indexOf("/api/");
    if (i < 0) return realFetch(input, init);
    const path = url.slice(i);
    const method = ((init && init.method) || "GET").toUpperCase();
    let body = init && init.body !== undefined ? init.body : null, transfer = [];
    if (body instanceof Blob) { body = await body.arrayBuffer(); transfer = [body]; }
    await whenReady;
    const id = next++;
    const m = await new Promise((ok) => { pending.set(id, ok); worker.postMessage({ type: "request", id, method, path, body }, transfer); });
    const r = JSON.parse(m.json);
    if (r.project) sessionStorage.setItem("gmp_project", r.project);
    if (r.work) { try { sessionStorage.setItem("gmp_work", JSON.stringify(r.work)); } catch (e) { /* storage full: keep going */ } }
    if (m.name && m.data) download(m.name, m.data);
    return new Response(JSON.stringify(r.body), { status: r.code || 200, headers: { "Content-Type": "application/json" } });
  };

  // ------------------------------------------------------------------ link back to the atlas
  document.addEventListener("DOMContentLoaded", () => {
    const h = document.querySelector("#panel h1");
    if (h && !document.getElementById("gmpAtlas")) {
      const a = document.createElement("a"); a.id = "gmpAtlas"; a.href = "../"; a.textContent = "\u2190 Atlas";
      a.title = "Back to the GeoMinePlan atlas"; h.after(a);
    }
  });
})();
