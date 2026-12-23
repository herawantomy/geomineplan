// "Load" button next to Save (both pages): lists every saved version (newest first, with its time) and loads the
// one you pick into both pages. The project file itself only changes when you press Save again.
export function addLoadButton() {
  const bar = document.getElementById("undobar");
  if (!bar || document.getElementById("loadState")) return;
  const btn = document.createElement("button");
  btn.id = "loadState"; btn.innerHTML = "&#128194; Load"; btn.title = "Load a saved version (every Save is kept with its time)";
  bar.insertBefore(btn, document.getElementById("undo"));
  const box = document.createElement("div");
  box.className = "savelist"; box.style.display = "none";
  document.body.appendChild(box);
  const close = () => { box.style.display = "none"; };
  btn.addEventListener("click", async () => {
    if (box.style.display !== "none") { close(); return; }
    const r = btn.getBoundingClientRect();
    box.style.top = `${r.bottom + 6}px`; box.style.left = `${Math.max(8, r.right - 300)}px`;
    box.innerHTML = "<div class='hint'>loading...</div>"; box.style.display = "block";
    const res = await fetch("/api/saves").then((x) => x.json()).catch(() => ({ error: "no answer" }));
    if (res.error || !res.saves.length) { box.innerHTML = `<div class="hint">${res.error || "No saved versions yet - press Save first."}</div>`; return; }
    box.innerHTML = "<b>Saved versions</b><div class='hint'>Click one to load it into both pages; press Save to make it the project file again.</div>"
      + res.saves.map((v) => `<button data-f="${v.file}" title="${v.file}">${v.time}${v.time === "original" ? " (before the first Save)" : ""}</button>`).join("");
  });
  box.addEventListener("click", async (e) => {
    const f = e.target.closest("button")?.dataset.f; if (!f) return;
    box.innerHTML = "<div class='hint'>loading version...</div>";
    const r = await fetch("/api/saves/load", { method: "POST", body: JSON.stringify({ file: f }) }).then((x) => x.json());
    if (r.error) { box.innerHTML = `<div class="hint">${r.error}</div>`; return; }
    location.reload();
  });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") close(); });
}
