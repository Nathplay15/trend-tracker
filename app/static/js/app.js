import { api, getToken, setToken } from "./api.js";
import { initI18n, lang, LANGUAGES, languageOptions, setLanguage, t } from "./i18n.js";
import { $, $$, avatarColor, closeMenus, esc, icon, initials, openMenu, ROLES, toast } from "./ui.js";
import { renderExplore } from "./views/explore.js";
import { renderWatches, renderWatchEditor } from "./views/watches.js";
import { renderUsers } from "./views/users.js";
import { renderSettings } from "./views/settings.js";
import { renderAccount } from "./views/account.js";
import { renderBoard } from "./views/board.js";
import { renderRadar, renderResults } from "./views/insights.js";

export const state = {
  me: null,
  watches: [],
  platforms: {},
  currentWatch: null,
};

try { state.currentWatch = Number(localStorage.getItem("tt_watch")) || null; } catch {}

export function can(role) {
  const lvl = { viewer: 1, editor: 2, admin: 3 };
  return (lvl[state.me?.role] || 0) >= lvl[role];
}

export function setCurrentWatch(id) {
  state.currentWatch = id || null;
  try { id ? localStorage.setItem("tt_watch", id) : localStorage.removeItem("tt_watch"); } catch {}
}

export async function refreshWatches() {
  state.watches = await api("/api/watches");
  if (state.currentWatch && !state.watches.some(w => w.id === state.currentWatch)) setCurrentWatch(null);
  renderSidebar();
}

export function navigate(hash) {
  if (location.hash === hash) route();
  else location.hash = hash;
}

// ---------- Theme ----------
function applyTheme(theme) {
  document.documentElement.dataset.theme = theme;
  try { localStorage.setItem("tt_theme", theme); } catch {}
}
function toggleTheme() {
  applyTheme(document.documentElement.dataset.theme === "dark" ? "light" : "dark");
}
(() => {
  let saved = null;
  try { saved = localStorage.getItem("tt_theme"); } catch {}
  applyTheme(saved || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light"));
})();

// ---------- Sign in ----------
function renderLogin() {
  document.body.innerHTML = `
  <main class="login">
    <form class="card" id="login-form" autocomplete="on">
      <div class="brand" style="padding:0"><span class="brand-mark">${icon("trend", 16)}</span>Trend Tracker</div>
      <div class="stack-sm">
        <h1>${t("Sign in")}</h1>
        <p class="muted">${t("Spot the music videos that are taking off, in the West and in China.")}</p>
      </div>
      <div class="field"><label for="lu">${t("Username")}</label>
        <input class="input" id="lu" name="username" autocomplete="username" required autofocus></div>
      <div class="field"><label for="lp">${t("Password")}</label>
        <input class="input" id="lp" name="password" type="password" autocomplete="current-password" required></div>
      <button class="btn btn-primary" type="submit">${t("Sign in")}</button>
      <p class="hint" id="login-err" role="alert"></p>
      <select class="select" id="login-lang" aria-label="${t("Language")}">${languageOptions()}</select>
    </form>
  </main>`;
  $("#login-lang").onchange = e => setLanguage(e.target.value);
  $("#login-form").onsubmit = async e => {
    e.preventDefault();
    const btn = e.target.querySelector("button");
    btn.disabled = true;
    try {
      const r = await api("/api/login", { method: "POST", body: { username: $("#lu").value.trim(), password: $("#lp").value } });
      setToken(r.access_token);
      await initI18n();
      boot();
    } catch (err) {
      $("#login-err").textContent = err.message;
      $("#login-err").style.color = "var(--danger)";
      btn.disabled = false;
    }
  };
}

export function logout() {
  setToken("");
  state.me = null;
  renderLogin();
}
window.addEventListener("tt:logout", () => { if (state.me) { toast(t("Session expired, please sign in again"), "error"); logout(); } });

// ---------- Shell ----------
function renderShell() {
  document.body.innerHTML = `
  <div class="shell" id="shell">
    <aside class="sidebar" id="sidebar"></aside>
    <div class="main">
      <header class="topbar">
        <button class="btn btn-ghost btn-icon" id="nav-open" aria-label="${t("Menu")}">${icon("menu", 18)}</button>
        <div class="brand" style="padding:0"><span class="brand-mark">${icon("trend", 14)}</span>Trend Tracker</div>
      </header>
      <div id="view"></div>
    </div>
  </div>`;
  $("#nav-open").onclick = () => $("#shell").classList.add("nav-open");
  $("#shell").addEventListener("click", e => {
    if (e.target.id === "shell") $("#shell").classList.remove("nav-open");
  });
  renderSidebar();
}

function navLink(hash, ic, label, extra = "") {
  const active = location.hash.split("?")[0] === hash.split("?")[0] ? " active" : "";
  return `<a class="nav-item${active}" href="${hash}">${icon(ic)}<span class="truncate">${esc(label)}</span>${extra}</a>`;
}

export function renderSidebar() {
  const sb = $("#sidebar");
  if (!sb || !state.me) return;
  const me = state.me;
  const path = location.hash.split("?")[0] || "#/explore";
  const qWatch = new URLSearchParams(location.hash.split("?")[1] || "").get("watch");
  sb.innerHTML = `
    <div class="brand"><span class="brand-mark">${icon("trend", 16)}</span>Trend Tracker</div>
    ${navLink("#/explore", "compass", t("Explore"), "")}
    ${navLink("#/radar", "layers", t("Format radar"))}
    ${navLink("#/board", "board", t("Production board"))}
    ${navLink("#/results", "trend", t("My artist"))}
    ${navLink("#/favorites", "star", t("My favorites"))}
    ${navLink("#/watches", "radar", t("Watches"), `<span class="count">${state.watches.length}</span>`)}
    <div class="nav-label">${t("Watches")}</div>
    ${state.watches.map(w => {
      const active = path === "#/explore" && Number(qWatch) === w.id ? " active" : "";
      return `<a class="nav-item watch-link${active}" href="#/explore?watch=${w.id}">
        ${w.running ? icon("loader", 14, "spin") : `<span class="dot" style="color:${avatarColor(w.name)}"></span>`}
        <span class="truncate">${esc(w.name)}</span><span class="count">${w.new_24h ? "+" + w.new_24h : ""}</span></a>`;
    }).join("") || `<p class="hint" style="padding:4px 10px">${t("No watches")}</p>`}
    ${can("editor") ? `<a class="nav-item" href="#/watches/new">${icon("plus")}<span>${t("New watch")}</span></a>` : ""}
    ${can("admin") ? `<div class="nav-label">${t("Administration")}</div>
      ${navLink("#/admin/users", "users", t("Users"))}
      ${navLink("#/admin/settings", "key", t("API keys & sources"))}` : ""}
    <div class="sidebar-foot">
      <div class="user-chip" id="user-chip" role="button" tabindex="0">
        <span class="avatar" style="background:${avatarColor(me.username)}">${esc(initials(me.display_name))}</span>
        <div style="min-width:0;flex:1">
          <div class="truncate" style="font-weight:600">${esc(me.display_name)}</div>
          <div class="faint small">${esc(ROLES[me.role]?.label || me.role)}</div>
        </div>
        ${icon("more")}
      </div>
      <a class="version faint small" href="https://github.com/Nathplay15/trend-tracker/releases" target="_blank" rel="noopener noreferrer">${state.version ? `v${esc(state.version)}` : ""}</a>
    </div>`;
  if (!state.version) api("/api/health").then(h => {
    state.version = h.version;
    const link = $(".version");
    if (link) link.textContent = `v${h.version}`;
  }).catch(() => {});
  $("#user-chip").onclick = e => openMenu(e.currentTarget, [
    { label: t("My account"), icon: "user", onClick: () => navigate("#/account") },
    { label: document.documentElement.dataset.theme === "dark" ? t("Light theme") : t("Dark theme"),
      icon: document.documentElement.dataset.theme === "dark" ? "sun" : "moon", onClick: () => { toggleTheme(); renderSidebar(); } },
    "-",
    { label: `${t("Language")}: ${LANGUAGES[lang]}`, icon: "globe", onClick: () => openMenu($("#user-chip"),
      Object.entries(LANGUAGES).map(([code, label]) => ({ label, icon: code === lang ? "check" : "", onClick: () => setLanguage(code) }))) },
    { label: t("Sign out"), icon: "logout", danger: true, onClick: logout },
  ]);
}

// ---------- Router ----------
// "#/watches/1?go=delivery": opens the page at the right place
function showSection(params) {
  const id = params.get("go");
  if (id && /^[\w-]+$/.test(id)) document.getElementById(id)?.scrollIntoView({ block: "start" });
}

let routeToken = 0;

async function route() {
  if (!state.me) return;
  const myToken = ++routeToken;
  $("#shell")?.classList.remove("nav-open");
  $$(".modal-backdrop").forEach(m => m.remove());
  closeMenus();
  const [path, qs] = (location.hash || "#/explore").split("?");
  const params = new URLSearchParams(qs || "");
  const view = $("#view");
  renderSidebar();
  window.scrollTo(0, 0);
  const isCurrent = () => myToken === routeToken;

  try {
    let m;
    if (path === "#/explore" || path === "#/" || path === "") await renderExplore(view, { params, isCurrent });
    else if (path === "#/favorites") await renderExplore(view, { params, favorites: true, isCurrent });
    else if (path === "#/board") await renderBoard(view, params);
    else if (path === "#/radar") await renderRadar(view, params);
    else if (path === "#/results") await renderResults(view, params);
    else if (path === "#/watches") await renderWatches(view);
    else if (path === "#/watches/new") await renderWatchEditor(view, null);
    else if ((m = path.match(/^#\/watches\/(\d+)$/))) await renderWatchEditor(view, Number(m[1])).then(() => showSection(params));
    else if (path === "#/admin/users" && can("admin")) await renderUsers(view);
    else if (path === "#/admin/settings" && can("admin")) await renderSettings(view).then(() => showSection(params));
    else if (path === "#/account") await renderAccount(view);
    else navigate("#/explore");
  } catch (e) {
    if (e.status === 401) return;
    view.innerHTML = `<div class="page"><div class="card empty"><div class="icon">${icon("alert", 20)}</div>
      <h2>${t("This page could not be loaded")}</h2><p class="muted">${esc(e.message)}</p>
      <button class="btn" data-reload>${t("Reload")}</button></div></div>`;
  }
}

window.addEventListener("hashchange", route);
// Inline handlers are blocked by the content security policy: everything goes through here
document.addEventListener("error", e => {
  if (e.target.matches?.("img[data-img]")) e.target.style.visibility = "hidden";  // expired thumbnail
}, true);
document.addEventListener("click", e => { if (e.target.closest?.("[data-reload]")) location.reload(); });

export async function reloadMe() {
  state.me = await api("/api/me");
  renderSidebar();
}

async function boot() {
  if (!getToken()) return renderLogin();
  try {
    const [me, watches, platforms] = await Promise.all([api("/api/me"), api("/api/watches"), api("/api/platforms")]);
    state.me = me;
    state.watches = watches;
    state.platforms = platforms;
  } catch {
    return renderLogin();
  }
  renderShell();
  if (!location.hash) location.replace("#/explore" + (state.currentWatch ? `?watch=${state.currentWatch}` : ""));
  await route();
  if (state.me.default_password) {
    toast(t("You are still using a default password: change it under My account"), "error");
  }
}

await initI18n();
boot();
