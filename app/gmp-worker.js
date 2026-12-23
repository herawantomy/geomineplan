// GeoMinePlan in the browser - Web Worker: starts Pyodide (self-hosted in ./pyodide/), installs the package wheels,
// opens the project and answers the page's /api/... requests with the package's own Python routing (gmp_web.py).
import { loadPyodide } from "./pyodide/pyodide.mjs";

const MANIFEST = "./pyodide/site-manifest.json";
let py = null, web = null;
const say = (m) => postMessage({ type: "progress", ...m });

async function boot(project, work) {
  const t0 = performance.now();
  const man = await (await fetch(MANIFEST)).json();
  say({ text: "Starting Python (WebAssembly)...", done: 0, total: man.total_mb });
  py = await loadPyodide({ indexURL: new URL("./pyodide/", import.meta.url).href });
  let done = man.core_mb;
  say({ text: "Python is running - loading numpy, pandas, scipy, shapely...", done, total: man.total_mb });
  const load = man.load.map((w) => w.endsWith(".whl") ? new URL("./pyodide/" + w, import.meta.url).href : w);
  await py.loadPackage(load, {
    messageCallback: (m) => {
      const k = /Loaded (.+)/.exec(m);
      if (k) for (const n of k[1].split(",").map((s) => s.trim())) { done += man.sizes[n] || man.sizes[n.replace(/-/g, "_")] || 0; }
      say({ text: m, done, total: man.total_mb });
    },
    errorCallback: (m) => say({ text: m, error: true }),
  });
  // projects folder kept in the browser (IndexedDB) so new projects and saved versions survive a reload
  py.FS.mkdirTree("/gmp/Input");
  try {
    py.FS.mount(py.FS.filesystems.IDBFS, {}, "/gmp/Input");
    await new Promise((ok) => py.FS.syncfs(true, () => ok()));
  } catch (e) { say({ text: "browser storage not available - projects are kept until the tab closes" }); }
  say({ text: "Opening the project...", done: man.total_mb, total: man.total_mb });
  try {   // Demo Mine shells solved at build time (used only for the default optimiser settings)
    const r = await fetch("./demo_opt.npz");
    if (r.ok) { py.FS.mkdirTree("/gmp/cache"); py.FS.writeFile("/gmp/cache/demo_opt.npz", new Uint8Array(await r.arrayBuffer())); }
  } catch (e) { /* solve in the browser instead */ }
  const src = await (await fetch("./gmp_web.py")).text();
  py.FS.writeFile("/home/pyodide/gmp_web.py", src);
  web = py.pyimport("gmp_web");
  const info = JSON.parse(web.start(project || null, work || null));
  info.boot_seconds = Math.round((performance.now() - t0) / 100) / 10;
  postMessage({ type: "ready", info });
}

let queue = Promise.resolve();
async function answer(id, method, path, body) {
  const t0 = performance.now();
  let out;
  try {
    const arg = body instanceof ArrayBuffer ? new Uint8Array(body) : body;
    const res = web.request(method, path, arg);
    const [json, name, data] = res.toJs();
    res.destroy?.();
    out = { type: "reply", id, json, name, data: data ? data.slice() : null };
    if (method === "POST") await new Promise((ok) => py.FS.syncfs(false, () => ok()));
  } catch (e) {
    out = { type: "reply", id, json: JSON.stringify({ code: 500, body: { error: String(e.message || e).split("\n").slice(-2).join(" ") } }) };
  }
  out.ms = Math.round(performance.now() - t0);
  postMessage(out, out.data ? [out.data.buffer] : []);
}

onmessage = (e) => {
  const m = e.data;
  if (m.type === "boot") {
    boot(m.project, m.work).catch((err) => postMessage({ type: "failed", error: String(err && err.message || err) }));
  } else if (m.type === "request") {
    queue = queue.then(() => answer(m.id, m.method, m.path, m.body));
  }
};
