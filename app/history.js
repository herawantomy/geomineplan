// Undo / redo for the GeoMinePlan pages: snapshots of the editable state, Ctrl+Z / Ctrl+Y / Ctrl+Shift+Z and
// two buttons. Call record(key) BEFORE a change. Repeated records with the same key within `mergeMs` (one slider
// drag, typing in one box) merge into one step, so one undo takes back the whole gesture.
export function createHistory({ get, set, limit = 50, mergeMs = 800, undoBtn, redoBtn }) {
  const past = [], future = [];
  let lastKey = null, lastTime = 0;

  function refresh() {
    if (undoBtn) { undoBtn.disabled = !past.length; undoBtn.title = `Undo (Ctrl+Z) - ${past.length} step${past.length === 1 ? "" : "s"}`; }
    if (redoBtn) { redoBtn.disabled = !future.length; redoBtn.title = `Redo (Ctrl+Y) - ${future.length} step${future.length === 1 ? "" : "s"}`; }
  }
  function record(key = null) {
    const now = Date.now();
    if (key && key === lastKey && now - lastTime < mergeMs) { lastTime = now; return; }
    past.push(structuredClone(get()));
    if (past.length > limit) past.shift();
    future.length = 0;
    lastKey = key; lastTime = now;
    refresh();
  }
  function step(from, to) {
    if (!from.length) return;
    to.push(structuredClone(get()));
    set(structuredClone(from.pop()));
    lastKey = null;
    refresh();
  }
  const undo = () => step(past, future);
  const redo = () => step(future, past);

  if (undoBtn) undoBtn.addEventListener("click", undo);
  if (redoBtn) redoBtn.addEventListener("click", redo);
  window.addEventListener("keydown", (e) => {
    if (!(e.ctrlKey || e.metaKey)) return;
    const k = e.key.toLowerCase();
    // inside a text / number box, leave Ctrl+Z to the box itself
    const t = e.target;
    if (t && (t.tagName === "INPUT" && t.type !== "range" && t.type !== "checkbox" || t.tagName === "TEXTAREA" || t.tagName === "SELECT")) return;
    if (k === "z" && !e.shiftKey) { e.preventDefault(); undo(); }
    else if (k === "y" || (k === "z" && e.shiftKey)) { e.preventDefault(); redo(); }
  });
  refresh();
  return { record, undo, redo, clear() { past.length = 0; future.length = 0; refresh(); } };
}
