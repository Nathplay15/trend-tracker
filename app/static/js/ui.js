// Small interface helpers shared by all views.
import { locale, t } from "./i18n.js";

export const PLATFORMS = {
  tiktok: { label: "TikTok", region: "west" },
  instagram: { label: "Instagram", region: "west" },
  youtube: { label: "YouTube", region: "west" },
  douyin: { label: "Douyin", region: "cn" },
  xiaohongshu: { label: "Xiaohongshu", region: "cn" },
  bilibili: { label: "Bilibili", region: "cn" },
};

export const SOURCES = {
  // Getters: the texts are read after the translations are loaded
  watch: { get label() { return t("Followed artist"); }, get short() { return t("Artist"); } },
  song: { get label() { return t("Song usage"); }, get short() { return t("Usage"); } },
  manual: { get label() { return t("Added by the team"); }, get short() { return t("Added"); } },
  own: { get label() { return t("Our artist"); }, get short() { return t("Our artist"); } },
  discovery: { get label() { return t("Discovery"); }, get short() { return t("Discovery"); } },
};

const formatNames = {
  street: () => t("Street performance"), duet: () => t("Duet or collaboration"), language: () => t("Audience's language"),
  reaction: () => t("Reaction"), pov: () => t("POV"), songwriting: () => t("Song presentation"), teaser: () => t("Teaser"),
  cover: () => t("Cover"), live: () => t("Concert"), vlog: () => t("Vlog, behind the scenes"), lyrics: () => t("Lyrics on screen"),
  clip: () => t("Music video"), acoustic: () => t("Acoustic session"), humor: () => t("Humor"), other: () => t("Other"),
};
export const FORMATS = new Proxy({}, { get: (_, k) => formatNames[k]?.() || "" });
export const FORMAT_KEYS = Object.keys(formatNames).filter(k => k !== "other");

export const ROLES = {
  admin: { get label() { return t("Admin"); }, get desc() { return t("Everything, including users and API keys"); } },
  editor: { get label() { return t("Editor"); }, get desc() { return t("Creates, edits and runs watches"); } },
  viewer: { get label() { return t("Viewer"); }, get desc() { return t("Browses trends and manages their favorites"); } },
};

export function esc(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;").replace(/'/g, "&#039;");
}

export function $(sel, root = document) { return root.querySelector(sel); }
export function $$(sel, root = document) { return [...root.querySelectorAll(sel)]; }

export function fmt(n) {
  return new Intl.NumberFormat(locale, { notation: "compact", maximumFractionDigits: 1 }).format(Number(n) || 0);
}

function toDate(iso) {
  if (!iso) return null;
  return new Date(/[zZ]|[+-]\d\d:?\d\d$/.test(iso) ? iso : iso + "Z");
}

export function ago(iso) {
  const d = toDate(iso);
  if (!d) return "—";
  const s = (Date.now() - d) / 1000;
  const rel = new Intl.RelativeTimeFormat(locale, { numeric: "auto", style: "short" });
  if (s < 60) return rel.format(0, "second");
  if (s < 3600) return rel.format(-Math.round(s / 60), "minute");
  if (s < 86400) return rel.format(-Math.round(s / 3600), "hour");
  if (s < 86400 * 30) return rel.format(-Math.round(s / 86400), "day");
  return d.toLocaleDateString(locale, { day: "numeric", month: "short", year: "numeric" });
}

export function when(iso) {
  const d = toDate(iso);
  if (!d) return "—";
  return d.toLocaleString(locale, { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
}

export function initials(name) {
  return (name || "?").split(/[\s._-]+/).filter(Boolean).slice(0, 2).map(s => s[0].toUpperCase()).join("");
}

export function avatarColor(name) {
  let h = 0;
  for (const c of name || "") h = (h * 31 + c.charCodeAt(0)) % 360;
  return `hsl(${h} 55% 52%)`;
}

// ---------- Icons (strokes, 24px viewBox) ----------
const PATHS = {
  thumbup: '<path d="M7 10v11"/><path d="M15 5.9 14 10h5.8a2 2 0 0 1 2 2.6l-2.4 7A2 2 0 0 1 17.500 21H4a2 2 0 0 1-2-2v-7a2 2 0 0 1 2-2h3l3.500-7A3 3 0 0 1 15 5.900Z"/>',
  thumbdown: '<path d="M17 14V3"/><path d="M9 18.100 10 14H4.200a2 2 0 0 1-2-2.600l2.400-7A2 2 0 0 1 6.500 3H20a2 2 0 0 1 2 2v7a2 2 0 0 1-2 2h-3l-3.500 7A3 3 0 0 1 9 18.100Z"/>',
  board: '<rect x="3" y="3" width="5" height="18" rx="1"/><rect x="10" y="3" width="5" height="12" rx="1"/><rect x="17" y="3" width="4" height="8" rx="1"/>',
  layers: '<path d="m12 2 10 5-10 5L2 7z"/><path d="m2 12 10 5 10-5"/><path d="m2 17 10 5 10-5"/>',
  link: '<path d="M10 13a5 5 0 0 0 7.500.500l3-3a5 5 0 0 0-7-7l-1.700 1.700"/><path d="M14 11a5 5 0 0 0-7.500-.500l-3 3a5 5 0 0 0 7 7l1.700-1.700"/>',
  compass: '<circle cx="12" cy="12" r="10"/><path d="m16.24 7.76-2.12 6.36-6.36 2.12 2.12-6.36z"/>',
  star: '<path d="m12 2 3.09 6.26L22 9.27l-5 4.87 1.18 6.88L12 17.77l-6.18 3.25L7 14.14 2 9.27l6.91-1.01z"/>',
  radar: '<path d="M19.07 4.93A10 10 0 1 0 22 12"/><path d="M16.24 7.76A6 6 0 1 0 18 12"/><circle cx="12" cy="12" r="2"/><path d="m13.4 10.6 5.65-5.65"/>',
  users: '<path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M22 21v-2a4 4 0 0 0-3-3.87"/><path d="M16 3.13a4 4 0 0 1 0 7.75"/>',
  key: '<circle cx="7.5" cy="15.5" r="5.5"/><path d="m21 2-9.6 9.6"/><path d="m15.5 7.5 3 3L22 7l-3-3"/>',
  user: '<circle cx="12" cy="8" r="4"/><path d="M4 21v-1a6 6 0 0 1 6-6h4a6 6 0 0 1 6 6v1"/>',
  logout: '<path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4"/><path d="m16 17 5-5-5-5"/><path d="M21 12H9"/>',
  moon: '<path d="M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9z"/>',
  sun: '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M6.34 17.66l-1.41 1.41M19.07 4.93l-1.41 1.41"/>',
  search: '<circle cx="11" cy="11" r="7"/><path d="m21 21-4.3-4.3"/>',
  play: '<polygon points="6 3 20 12 6 21 6 3"/>',
  zap: '<path d="M13 2 3 14h9l-1 8 10-12h-9l1-8z"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  x: '<path d="M18 6 6 18M6 6l12 12"/>',
  more: '<circle cx="12" cy="12" r="1"/><circle cx="19" cy="12" r="1"/><circle cx="5" cy="12" r="1"/>',
  edit: '<path d="M12 20h9"/><path d="M16.5 3.5a2.12 2.12 0 0 1 3 3L7 19l-4 1 1-4z"/>',
  trash: '<path d="M3 6h18"/><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6"/><path d="M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/>',
  copy: '<rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/>',
  external: '<path d="M15 3h6v6"/><path d="M10 14 21 3"/><path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/>',
  grid: '<rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="7" rx="1"/><rect x="3" y="14" width="7" height="7" rx="1"/><rect x="14" y="14" width="7" height="7" rx="1"/>',
  list: '<path d="M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01"/>',
  chevron: '<path d="m9 18 6-6-6-6"/>',
  menu: '<path d="M4 6h16M4 12h16M4 18h16"/>',
  sparkles: '<path d="M12 3l1.9 5.8L20 11l-6.1 2.2L12 19l-1.9-5.8L4 11l6.1-2.2z"/><path d="M19 3v4M17 5h4"/>',
  music: '<path d="M9 18V5l12-2v13"/><circle cx="6" cy="18" r="3"/><circle cx="18" cy="16" r="3"/>',
  eye: '<path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>',
  heart: '<path d="M19 14c1.49-1.46 3-3.21 3-5.5A5.5 5.5 0 0 0 16.5 3c-1.76 0-3 .5-4.5 2-1.5-1.5-2.74-2-4.5-2A5.5 5.5 0 0 0 2 8.5c0 2.3 1.5 4.05 3 5.5l7 7Z"/>',
  trend: '<path d="m22 7-8.5 8.5-5-5L2 17"/><path d="M16 7h6v6"/>',
  clock: '<circle cx="12" cy="12" r="10"/><path d="M12 6v6l4 2"/>',
  send: '<path d="m22 2-7 20-4-9-9-4z"/><path d="M22 2 11 13"/>',
  refresh: '<path d="M21 12a9 9 0 1 1-3-6.7L21 8"/><path d="M21 3v5h-5"/>',
  loader: '<path d="M21 12a9 9 0 1 1-6.22-8.56"/>',
  check: '<path d="M20 6 9 17l-5-5"/>',
  alert: '<circle cx="12" cy="12" r="10"/><path d="M12 8v4M12 16h.01"/>',
  info: '<circle cx="12" cy="12" r="10"/><path d="M12 16v-4M12 8h.01"/>',
  globe: '<circle cx="12" cy="12" r="10"/><path d="M2 12h20M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10z"/>',
  bookmark: '<path d="m19 21-7-4-7 4V5a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2z"/>',
};

export function icon(name, size = 16, cls = "") {
  return `<svg class="${cls}" width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${PATHS[name] || ""}</svg>`;
}

export function pfDot(p) { return `<span class="pf-dot pf-${esc(p)}"></span>`; }

export function pfBadge(p) {
  return `<span class="badge pf-${esc(p)}">${pfDot(p)}${esc(PLATFORMS[p]?.label || p)}</span>`;
}

// ---------- Toasts ----------
export function toast(msg, type = "ok") {
  let box = $(".toasts");
  if (!box) { box = document.createElement("div"); box.className = "toasts"; document.body.append(box); }
  const el = document.createElement("div");
  el.className = "toast" + (type === "error" ? " error" : "");
  el.setAttribute("role", type === "error" ? "alert" : "status");
  el.innerHTML = `${icon(type === "error" ? "alert" : "check")}<span>${esc(msg)}</span>`;
  box.append(el);
  setTimeout(() => el.remove(), type === "error" ? 6000 : 3500);
}

// ---------- Modals ----------
export function openModal({ title = "", body = "", foot = "", cls = "", onMount, onClose, raw = false } = {}) {
  const bd = document.createElement("div");
  bd.className = "modal-backdrop";
  bd.innerHTML = raw ? `<div class="modal ${cls}" role="dialog" aria-modal="true">${body}</div>` : `
    <div class="modal ${cls}" role="dialog" aria-modal="true" aria-label="${esc(title)}">
      <div class="modal-head"><h2>${esc(title)}</h2><span class="spacer"></span>
        <button class="btn btn-ghost btn-sm btn-icon" data-close aria-label="${t("Close")}">${icon("x")}</button></div>
      <div class="modal-body">${body}</div>
      ${foot ? `<div class="modal-foot">${foot}</div>` : ""}
    </div>`;
  const prevFocus = document.activeElement;
  const close = () => {
    if (!bd.isConnected) return;
    bd.remove();
    onClose?.();
    document.removeEventListener("keydown", onKey);
    prevFocus?.focus?.();
  };
  const onKey = e => { if (e.key === "Escape") close(); };
  bd.addEventListener("mousedown", e => { if (e.target === bd) close(); });
  bd.addEventListener("click", e => { if (e.target.closest("[data-close]")) close(); });
  document.addEventListener("keydown", onKey);
  document.body.append(bd);
  const m = bd.querySelector(".modal");
  onMount?.(m, close);
  (m.querySelector("input, select, textarea, [autofocus]") || m.querySelector("button"))?.focus();
  return { el: m, close };
}

export function confirmDialog({ title, message, confirm = t("Confirm"), danger = false }) {
  return new Promise(resolve => {
    let ok = false;
    openModal({
      title,
      body: `<p class="muted">${message}</p>`,
      foot: `<button class="btn" data-close>${t("Cancel")}</button>
             <button class="btn ${danger ? "btn-danger" : "btn-primary"}" data-ok>${esc(confirm)}</button>`,
      onMount: (m, close) => { m.querySelector("[data-ok]").onclick = () => { ok = true; close(); }; },
      onClose: () => resolve(ok),
    });
  });
}

// ---------- Context menus ----------
export function openMenu(anchor, items) {
  closeMenus();
  const m = document.createElement("div");
  m.className = "menu";
  m.innerHTML = items.map((it, i) => it === "-" ? "<hr>" :
    `<button data-i="${i}" class="${it.danger ? "danger" : ""}">${it.icon ? icon(it.icon) : ""}${esc(it.label)}</button>`).join("");
  document.body.append(m);
  const r = anchor.getBoundingClientRect();
  const w = m.offsetWidth, h = m.offsetHeight;
  m.style.left = Math.max(8, Math.min(r.right - w, innerWidth - w - 8)) + "px";
  m.style.top = (r.bottom + h + 8 > innerHeight ? r.top - h - 6 : r.bottom + 6) + "px";
  m.addEventListener("click", e => {
    const b = e.target.closest("button[data-i]");
    if (!b) return;
    closeMenus();
    items[+b.dataset.i].onClick?.();
  });
  setTimeout(() => document.addEventListener("click", closeMenus, { once: true }), 0);
}

export function closeMenus() { $$(".menu").forEach(m => m.remove()); }

export function busy(btn, on, label) {
  if (!btn) return;
  if (on) {
    if (!btn.disabled) btn.dataset.html = btn.innerHTML;  // already busy: keep the original label
    btn.disabled = true;
    btn.innerHTML = `${icon("loader", 16, "spin")}${label ? `<span>${esc(label)}</span>` : ""}`;
  } else {
    btn.disabled = false;
    if (btn.dataset.html) btn.innerHTML = btn.dataset.html;
  }
}

export function debounce(fn, ms = 250) {
  let t;
  return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); };
}
