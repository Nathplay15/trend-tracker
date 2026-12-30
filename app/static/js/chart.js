// Line chart of a video's views over time (single series, crosshair on hover).
import { locale, t } from "./i18n.js";
import { esc, fmt } from "./ui.js";

const H = 150, PAD = { top: 12, right: 14, bottom: 22, left: 44 };

const toTime = iso => new Date(/[zZ]|[+-]\d\d:?\d\d$/.test(iso) ? iso : iso + "Z").getTime();
const full = ms => new Date(ms).toLocaleString(locale, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
const short = (ms, span) => new Date(ms).toLocaleString(locale, span < 2 * 864e5
  ? { hour: "2-digit", minute: "2-digit" } : { day: "numeric", month: "short" });

function ticks(min, max) {
  const raw = (max - min || max || 1) / 3;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const step = Math.max([1, 2, 5, 10].find(m => m * mag >= raw) * mag, 1);
  const out = [];
  for (let v = Math.floor(min / step) * step; v < max + step; v += step) out.push(v);
  return out;
}

export function growthChart(box, history) {
  const pts = history.map(h => ({ x: toTime(h.at), y: h.reach }));
  if (pts.length < 2) {
    box.innerHTML = `<p class="hint">${t("The curve will appear after the next check.")}</p>`;
    return;
  }
  const W = Math.max(box.clientWidth, 240);
  const x0 = pts[0].x, span = pts[pts.length - 1].x - x0 || 1;
  const ys = ticks(Math.min(...pts.map(p => p.y)), Math.max(...pts.map(p => p.y)));
  const y0 = ys[0], yr = ys[ys.length - 1] - y0;
  const X = v => PAD.left + (v - x0) / span * (W - PAD.left - PAD.right);
  const Y = v => H - PAD.bottom - (v - y0) / yr * (H - PAD.top - PAD.bottom);
  const first = pts[0], last = pts[pts.length - 1];
  box.innerHTML = `<div class="gchart">
    <svg width="${W}" height="${H}" role="img" aria-label="${esc(`${t("Views")}: ${full(first.x)} ${fmt(first.y)} → ${full(last.x)} ${fmt(last.y)}`)}">
      ${ys.map(v => `<line class="grid-line" x1="${PAD.left}" x2="${W - PAD.right}" y1="${Y(v)}" y2="${Y(v)}"/>
        <text class="tick" x="${PAD.left - 8}" y="${Y(v) + 4}" text-anchor="end">${fmt(v)}</text>`).join("")}
      <text class="tick" x="${PAD.left}" y="${H - 5}">${esc(short(first.x, span))}</text>
      <text class="tick" x="${W - PAD.right}" y="${H - 5}" text-anchor="end">${esc(short(last.x, span))}</text>
      <path class="series" d="${pts.map((p, i) => `${i ? "L" : "M"}${X(p.x).toFixed(1)},${Y(p.y).toFixed(1)}`).join("")}"/>
      <line class="cross" y1="${PAD.top}" y2="${H - PAD.bottom}" visibility="hidden"/>
      <circle class="mark" r="4" cx="${X(last.x)}" cy="${Y(last.y)}"/>
    </svg><div class="gtip" hidden></div></div>`;
  const svg = box.querySelector("svg"), tip = box.querySelector(".gtip");
  const cross = box.querySelector(".cross"), mark = box.querySelector(".mark");
  const put = p => { mark.setAttribute("cx", X(p.x)); mark.setAttribute("cy", Y(p.y)); };
  svg.onpointermove = e => {
    const mx = e.clientX - svg.getBoundingClientRect().left;
    const p = pts.reduce((a, b) => Math.abs(X(b.x) - mx) < Math.abs(X(a.x) - mx) ? b : a);
    put(p);
    cross.setAttribute("x1", X(p.x)); cross.setAttribute("x2", X(p.x)); cross.setAttribute("visibility", "visible");
    tip.hidden = false;
    tip.innerHTML = `<strong>${p.y.toLocaleString(locale)}</strong><span>${esc(full(p.x))}</span>`;
    tip.style.left = Math.min(Math.max(X(p.x) - tip.offsetWidth / 2, 0), W - tip.offsetWidth) + "px";
  };
  svg.onpointerleave = () => { put(last); cross.setAttribute("visibility", "hidden"); tip.hidden = true; };
}
