// Side panel in collapsible groups (one per task), and the light / dark theme.
// The page HTML keeps its plain <h2> sections; organisePanel() moves them (the same nodes, so every control keeps
// its handlers) into <details> groups in the order of the spec. Open / closed is remembered per page.
import { icon } from "./icons.js";

const CSS = `
#panel details.grp { border:1px solid var(--line); border-radius:8px; margin:8px 0; background:var(--panel); }
#panel details.grp > summary { list-style:none; cursor:pointer; user-select:none; display:flex; align-items:center; gap:8px;
  padding:8px 10px; font-weight:650; font-size:12.5px; letter-spacing:.02em; color:var(--text); border-radius:8px; }
#panel details.grp > summary::-webkit-details-marker { display:none; }
#panel details.grp > summary:hover { background:var(--btn-h); }
#panel details.grp > summary .chev { margin-left:auto; transition:transform .15s; color:var(--mute); }
#panel details.grp[open] > summary { border-bottom:1px solid var(--line); border-radius:8px 8px 0 0; background:var(--sec); }
#panel details.grp[open] > summary .chev { transform:rotate(180deg); }
#panel details.grp > summary .gi { color:var(--accent); display:flex; }
#panel details.grp > summary .badge { font-weight:500; color:var(--mute); font-size:11.5px; }
#panel .gbody { padding:6px 10px 10px; }
#panel .gbody h3.subh { font-size:10.5px; text-transform:uppercase; letter-spacing:.08em; color:var(--mute);
  margin:12px 0 5px; padding-bottom:3px; border-bottom:1px dashed var(--line); font-weight:700; }
#panel .gbody > .btns:first-child { margin-top:2px; }
#panel .grpbar { display:flex; justify-content:flex-end; gap:6px; margin:6px 0 2px; }
#panel .grpbar button { padding:2px 8px; font-size:11.5px; }`;

const GROUP_ICON = {
  design: '<path d="M3 20l6-14 4 8 3-5 5 11z"/>', results: '<path d="M4 20V10M10 20V4M16 20v-7M22 20H2"/>',
  view: '<path d="M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>',
  cost: '<path d="M12 2v20M17 6H9.5a3.5 3.5 0 0 0 0 7h5a3.5 3.5 0 0 1 0 7H6"/>',
  opt: '<path d="M12 3l9 16H3z"/><path d="M12 10v4"/>', compare: '<path d="M8 3v18M16 3v18M3 8h5M16 16h5"/>',
  data: '<ellipse cx="12" cy="5" rx="8" ry="3"/><path d="M4 5v14c0 1.7 3.6 3 8 3s8-1.3 8-3V5M4 12c0 1.7 3.6 3 8 3s8-1.3 8-3"/>',
  stope: '<rect x="5" y="4" width="14" height="16" rx="1"/><path d="M5 10h14M5 15h14"/>',
  dev: '<path d="M4 20c0-6 4-8 8-8s8-2 8-8"/>', rock: '<path d="M3 18l5-9 4 5 3-4 6 8z"/>',
};

function sectionsOf(panel) {
  const secs = new Map();
  let cur = null;
  for (const el of [...panel.children]) {
    if (el.tagName === "H2") {
      const name = (el.firstChild && el.firstChild.nodeType === 3 ? el.firstChild.textContent : el.textContent).trim();
      cur = { h2: el, nodes: [] };
      secs.set(name, cur);
    } else if (cur) cur.nodes.push(el);
  }
  return secs;
}

/**
 * spec: [{ key, title, open, parts: [{ sec: "Design" } | { sec: "Walls", sub: "Walls" } | { ids: [...], sub?, row? }] }]
 * ids: element ids moved as they are; with row: true the id's closest .row / label / .btns parent is moved.
 */
export function organisePanel(page, spec) {
  const panel = document.getElementById("panel");
  if (!panel || panel.dataset.organised) return;
  panel.dataset.organised = "1";
  if (!document.getElementById("panel-css")) {
    const st = document.createElement("style"); st.id = "panel-css"; st.textContent = CSS; document.head.appendChild(st);
  }
  const take = (id, row) => {
    const el = document.getElementById(id);
    if (!el) return null;
    return row ? el.closest(".row, label, .hint") || el : el;
  };
  // pull the named elements out first, so they are not also moved with their section
  const pulled = new Map();
  for (const g of spec) for (const p of g.parts) for (const id of p.ids || []) {
    const el = take(id, p.row);
    if (el) { if (p.strip) el.querySelectorAll(":scope > h2").forEach((h) => h.remove()); pulled.set(id, el); el.remove(); }
  }
  const secs = sectionsOf(panel);
  const used = new Set();
  const bar = document.createElement("div"); bar.className = "grpbar";
  bar.innerHTML = `<button data-a="open" title="Open every group">Open all</button><button data-a="close" title="Close every group">Close all</button>`;
  const anchor = panel.querySelector("a.mode") || panel.querySelector("h1");
  const groups = [];
  let last = anchor;
  last.after(bar); last = bar;
  for (const g of spec) {
    const d = document.createElement("details"); d.className = "grp"; d.dataset.key = g.key;
    const saved = localStorage.getItem(`gmp_grp_${page}_${g.key}`);
    d.open = saved === null ? !!g.open : saved === "1";
    d.innerHTML = `<summary><span class="gi">${GROUP_ICON[g.key] ? `<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">${GROUP_ICON[g.key]}</svg>` : ""}</span>`
      + `<span>${g.title}</span><span class="badge"></span><span class="chev">${icon("chev", 14)}</span></summary><div class="gbody"></div>`;
    const body = d.querySelector(".gbody");
    for (const p of g.parts) {
      const nodes = [];
      if (p.sec) {
        const s = [...secs.entries()].find(([n]) => n === p.sec || n.startsWith(p.sec));
        if (!s) continue;
        used.add(s[0]);
        const [, sec] = s;
        if (g.badgeFrom === p.sec) for (const c of [...sec.h2.children]) d.querySelector(".badge").appendChild(c);
        sec.h2.remove();
        nodes.push(...sec.nodes);
      }
      for (const id of p.ids || []) if (pulled.has(id)) nodes.push(pulled.get(id));
      if (!nodes.length) continue;
      if (p.sub) { const h = document.createElement("h3"); h.className = "subh"; h.textContent = p.sub; body.appendChild(h); }
      if (p.btns) { const b = document.createElement("div"); b.className = "btns"; nodes.forEach((n) => b.appendChild(n)); body.appendChild(b); }
      else nodes.forEach((n) => body.appendChild(n));
    }
    d.addEventListener("toggle", () => localStorage.setItem(`gmp_grp_${page}_${g.key}`, d.open ? "1" : "0"));
    last.after(d); last = d; groups.push(d);
  }
  // any section the spec does not name keeps its own group, so nothing goes missing
  for (const [name, sec] of secs) {
    if (used.has(name)) continue;
    const d = document.createElement("details"); d.className = "grp"; d.open = true;
    d.innerHTML = `<summary><span>${name}</span><span class="chev">${icon("chev", 14)}</span></summary><div class="gbody"></div>`;
    sec.h2.remove(); sec.nodes.forEach((n) => d.querySelector(".gbody").appendChild(n));
    last.after(d); last = d; groups.push(d);
  }
  const msg = document.getElementById("msg"); if (msg) panel.appendChild(msg);
  bar.onclick = (e) => { const a = e.target.closest("button")?.dataset.a; if (a) groups.forEach((d) => { d.open = a === "open"; }); };
  // a group opens itself when something inside asks for attention (e.g. an optimiser run or a message)
  return { open: (key) => { const d = groups.find((x) => x.dataset.key === key); if (d) d.open = true; } };
}

// ------------------------------------------------------------------------------------------ theme
export function initTheme() {
  const saved = localStorage.getItem("geomineplan_theme");
  const dark = saved ? saved === "dark" : window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches;
  document.documentElement.dataset.theme = dark ? "dark" : "light";
}
export function addThemeButton() {
  const bar = document.getElementById("undobar");
  if (!bar || document.getElementById("themeBtn")) return;
  const b = document.createElement("button"); b.id = "themeBtn";
  const paint = () => {
    const dark = document.documentElement.dataset.theme === "dark";
    b.innerHTML = icon(dark ? "sun" : "moon"); b.title = dark ? "Light mode" : "Dark mode";
  };
  b.onclick = () => {
    const dark = document.documentElement.dataset.theme !== "dark";
    document.documentElement.dataset.theme = dark ? "dark" : "light";
    localStorage.setItem("geomineplan_theme", dark ? "dark" : "light");
    paint();
    window.dispatchEvent(new Event("themechange"));
  };
  paint(); bar.appendChild(b);
}
