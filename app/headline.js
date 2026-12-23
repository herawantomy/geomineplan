// Headline figure: EBITDA (with the EBITDA settings) or margin (revenue minus mining, processing and G&A, as before).
// Click the headline to switch; the choice is remembered in this browser.
const KEY = "geomineplan_headline";
export function headMode() { return localStorage.getItem(KEY) === "margin" ? "margin" : "ebitda"; }
export function headLabel() { return headMode() === "margin" ? "Margin" : "EBITDA"; }
export function headValue(s) { return headMode() === "margin" ? s.margin : s.ebitda; }
export function headToggle(el, redraw) {
  el.style.cursor = "pointer";
  el.title = "Click to switch the headline between EBITDA and margin (revenue minus mining, processing and G&A, no EBITDA settings)";
  el.onclick = () => { localStorage.setItem(KEY, headMode() === "margin" ? "ebitda" : "margin"); redraw(); };
}
