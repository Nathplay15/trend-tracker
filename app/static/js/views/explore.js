import { api } from "../api.js";
import { locale, t, tn } from "../i18n.js";
import { growthChart } from "../chart.js";
import { addToBoard } from "./board.js";
import { can, navigate, refreshWatches, setCurrentWatch, state } from "../app.js";
import {
  $, $$, ago, busy, debounce, esc, fmt, FORMAT_KEYS, FORMATS, icon, openModal, PLATFORMS, pfBadge, pfDot, SOURCES, toast, when,
} from "../ui.js";

const PAGE = 48;
let pollTimer = null;

const DEFAULTS = { pf: "", src: "", days: "7", sort: "score", q: "", view: "grid", up: "", fmt: "" };

function readFilters(params) {
  const f = { ...DEFAULTS };
  for (const k of Object.keys(DEFAULTS)) if (params.get(k) !== null) f[k] = params.get(k);
  try { if (!params.get("view")) f.view = localStorage.getItem("tt_view") || "grid"; } catch {}
  return f;
}

function writeFilters(watchId, f, favorites) {
  const qs = new URLSearchParams();
  if (watchId) qs.set("watch", watchId);
  for (const [k, v] of Object.entries(f)) if (v && v !== DEFAULTS[k]) qs.set(k, v);
  const s = qs.toString();
  history.replaceState(null, "", (favorites ? "#/favorites" : "#/explore") + (s ? "?" + s : ""));
}

export async function renderExplore(view, { params, favorites = false, isCurrent }) {
  clearTimeout(pollTimer);
  const watchId = favorites ? Number(params.get("watch")) || null : Number(params.get("watch")) || null;
  if (!favorites && !params.get("watch") && state.currentWatch && state.watches.some(w => w.id === state.currentWatch)) {
    return navigate(`#/explore?watch=${state.currentWatch}`);
  }
  if (!favorites) setCurrentWatch(watchId);
  const watch = state.watches.find(w => w.id === watchId) || null;
  const guided = favorites ? null : watch || (state.watches.length === 1 ? state.watches[0] : null);
  const f = readFilters(params);
  if (favorites) f.days = "0";

  const title = favorites ? t("My favorites") : watch ? watch.name : t("All watches");
  const subtitle = favorites
    ? t("The videos you kept for inspiration.")
    : watch
      ? [tn("{n} followed artist", "{n} followed artists", watch.artists.length),
         tn("{n} platform", "{n} platforms", watch.platforms.length),
         t("by {name}", { name: esc(watch.owner || "—") })].join(" · ")
      : t("Trends from all the team's watches.");

  view.innerHTML = `
  <div class="page">
    <div class="page-head">
      <div class="titles">
        <h1>${esc(title)}</h1>
        <p class="muted">${subtitle}</p>
      </div>
      <div class="row wrap">
        <select class="select" id="watch-select" aria-label="${t("Watch")}">
          <option value="">${t("All watches")}</option>
          ${state.watches.map(w => `<option value="${w.id}" ${w.id === watchId ? "selected" : ""}>${esc(w.name)}</option>`).join("")}
        </select>
        ${watch && can("editor") ? `
          <a class="btn" href="#/watches/${watch.id}">${icon("edit")}${t("Configure")}</a>
          <button class="btn" id="add-link">${icon("link")}${t("Add a link")}</button>
          <button class="btn btn-primary" id="run-btn">${icon("zap")}${t("Run")}</button>` : ""}
      </div>
    </div>

    ${watch ? `<div id="run-banner"></div>` : ""}
    ${watch?.failing?.length ? `<div class="callout">${icon("alert")}<div>${t("No video from {platforms} for two runs in a row. Check the keys and the accounts, or the run log.", { platforms: watch.failing.map(p => PLATFORMS[p]?.label || p).join(", ") })}</div></div>` : ""}
    ${guided && can("editor") ? `<div id="guide"></div>` : ""}
    ${watch ? kpisHtml(watch) : ""}
    ${watch ? `<div id="insights"></div>` : ""}
    ${!state.watches.length && !favorites ? noWatchHtml() : ""}

    <div class="card card-pad stack" style="gap:14px">
      <div class="toolbar">
        <div class="input-icon search">${icon("search")}
          <input class="input" id="q" type="search" placeholder="${t("Search for a title, an artist, a sound…")}" value="${esc(f.q)}" aria-label="${t("Search")}">
        </div>
        <div class="segmented" id="src" role="tablist" aria-label="${t("Type")}">
          ${[["", t("All")], ["watch", t("Followed artists")], ["song", t("Song usage")], ["discovery", t("Discovery")]]
            .map(([v, l]) => `<button data-v="${v}" class="${f.src === v ? "active" : ""}" title="${esc(sourceHelp(v))}">${l}</button>`).join("")}
        </div>
        <span class="spacer"></span>
        ${favorites ? "" : `<select class="select" id="days" aria-label="${t("Period")}">
          ${[["1", t("Last 24 hours")], ["7", t("Last 7 days")], ["30", t("Last 30 days")], ["0", t("All time")]]
            .map(([v, l]) => `<option value="${v}" ${f.days === v ? "selected" : ""}>${l}</option>`).join("")}
        </select>`}
        <select class="select" id="fmt" aria-label="${t("Format")}"><option value="">${t("All formats")}</option>
          ${FORMAT_KEYS.map(k => `<option value="${k}" ${f.fmt === k ? "selected" : ""}>${FORMATS[k]}</option>`).join("")}</select>
        <select class="select" id="sort" aria-label="${t("Sort")}">
          ${[["score", t("Best for you")], ["growth", t("Growth")], ["velocity", t("Views per day")], ["views", t("Total views")], ["likes", t("Likes")], ["recent", t("Recently published")], ["new", t("Newly found")]]
            .map(([v, l]) => `<option value="${v}" ${f.sort === v ? "selected" : ""}>${l}</option>`).join("")}
        </select>
        <div class="segmented" id="viewmode" aria-label="${t("Layout")}">
          <button data-v="grid" class="${f.view === "grid" ? "active" : ""}" title="${t("Grid")}">${icon("grid")}</button>
          <button data-v="list" class="${f.view === "list" ? "active" : ""}" title="${t("List")}">${icon("list")}</button>
        </div>
      </div>
      <div class="chips" id="pf-chips"></div>
    </div>

    <div class="results-meta" id="meta"></div>
    <div id="results"></div>
    <div class="row" style="justify-content:center"><button class="btn" id="more" hidden>${t("Load more")}</button></div>
  </div>`;

  // --- local state ---
  let offset = 0;
  let items = [];
  let loading = false;

  const sync = () => writeFilters(watchId, f, favorites);

  async function load(reset = true) {
    if (loading) return;
    loading = true;
    if (reset) {
      offset = 0;
      items = [];
      $("#results").innerHTML = skeleton(f.view);
    }
    try {
      const data = await api("/api/videos", {
        query: {
          watch_id: watchId || "", platforms: f.pf, source: f.src, days: f.days, q: f.q, sort: f.sort,
          favorites: favorites ? "true" : "", rising: f.up ? "true" : "", video_format: f.fmt, offset, limit: PAGE,
        },
      });
      if (!isCurrent()) return;
      items = reset ? data.items : items.concat(data.items);
      offset = items.length;
      renderChips(data.facets);
      $("#meta").innerHTML = tn("{n} video", "{n} videos", data.total, `<strong style="color:var(--text)">${fmt(data.total)}</strong>`)
        + (f.q ? ` · “${esc(f.q)}”` : "");
      renderResults();
      $("#more").hidden = items.length >= data.total;
    } catch (e) {
      $("#results").innerHTML = `<div class="card empty">${esc(e.message)}</div>`;
    } finally {
      loading = false;
    }
  }

  function renderChips(facets) {
    const total = Object.values(facets || {}).reduce((a, b) => a + b, 0);
    const active = new Set(f.pf ? f.pf.split(",") : []);
    const groups = ["west", "cn"];
    $("#pf-chips").innerHTML =
      `<button class="chip rise ${f.up ? "active" : ""}" data-up aria-pressed="${!!f.up}">${icon("trend", 13)}${t("Taking off")}</button><span style="width:1px;background:var(--border);margin:4px 4px"></span>` +
      `<button class="chip ${!active.size ? "active" : ""}" data-pf="">${t("All")} <span class="n">${fmt(total)}</span></button>` +
      groups.map(g => Object.entries(PLATFORMS).filter(([, p]) => p.region === g).map(([k, p]) => {
        const n = facets?.[k] || 0;
        const off = state.platforms[k] && !state.platforms[k].ok;
        return `<button class="chip pf-${k} ${active.has(k) ? "active" : ""}" data-pf="${k}" ${off && !n ? `title="${esc(t(state.platforms[k].note))}"` : ""} style="${off && !n ? "opacity:.55" : ""}">
          ${pfDot(k)}${p.label} <span class="n">${fmt(n)}</span></button>`;
      }).join("")).join(`<span style="width:1px;background:var(--border);margin:4px 4px"></span>`);
  }

  function renderResults() {
    const box = $("#results");
    if (!items.length) {
      box.innerHTML = emptyHtml(watch, favorites, f);
      return;
    }
    box.innerHTML = f.view === "list" ? listHtml(items, !watchId) : `<div class="vgrid">${items.map(cardHtml).join("")}</div>`;
  }

  // --- events ---
  $("#watch-select").onchange = e => {
    const v = e.target.value;
    setCurrentWatch(Number(v) || null);
    navigate((favorites ? "#/favorites" : "#/explore") + (v ? `?watch=${v}` : "?watch=0"));
  };
  $("#q").oninput = debounce(e => { f.q = e.target.value.trim(); sync(); load(); }, 300);
  $("#src").onclick = e => {
    const b = e.target.closest("button"); if (!b) return;
    f.src = b.dataset.v; $$("#src button").forEach(x => x.classList.toggle("active", x === b)); sync(); load();
  };
  $("#viewmode").onclick = e => {
    const b = e.target.closest("button"); if (!b) return;
    f.view = b.dataset.v; $$("#viewmode button").forEach(x => x.classList.toggle("active", x === b));
    try { localStorage.setItem("tt_view", f.view); } catch {}
    sync(); renderResults();
  };
  $("#days")?.addEventListener("change", e => { f.days = e.target.value; sync(); load(); });
  $("#fmt").onchange = e => { f.fmt = e.target.value; sync(); load(); };
  $("#sort").onchange = e => { f.sort = e.target.value; sync(); load(); };
  $("#pf-chips").onclick = e => {
    if (e.target.closest("[data-up]")) { f.up = f.up ? "" : "1"; sync(); load(); return; }
    const b = e.target.closest("[data-pf]"); if (!b) return;
    const set = new Set(f.pf ? f.pf.split(",") : []);
    const k = b.dataset.pf;
    if (!k) set.clear(); else set.has(k) ? set.delete(k) : set.add(k);
    f.pf = [...set].join(","); sync(); load();
  };
  $("#more").onclick = async e => { busy(e.target, true); await load(false); busy(e.target, false); };
  $("#results").onclick = e => {
    const vote = e.target.closest("[data-vote]");
    if (vote) { e.stopPropagation(); return sendVote(items.find(i => i.id === Number(vote.dataset.id)), Number(vote.dataset.vote), vote.closest("[data-open]")); }
    const fav = e.target.closest("[data-fav]");
    if (fav) { e.stopPropagation(); return toggleFav(Number(fav.dataset.fav), fav, items); }
    const open = e.target.closest("[data-open]");
    if (open) openVideo(items.find(i => i.id === Number(open.dataset.open)), items);
  };
  $("#results").onkeydown = e => {
    if (e.key === "Enter" && e.target.matches("[data-open]")) e.target.click();
  };

  if (watch) {
    const rerender = () => { if (isCurrent()) navigate(location.hash); };
    $("#add-link")?.addEventListener("click", () => addLink(watch, () => load()));
    $("#run-btn")?.addEventListener("click", () => runWatch(watch, rerender, isCurrent));
    loadInsights(watch);
    if (watch.running) pollRun(watch, rerender, isCurrent);
  }
  if (guided) loadGuide(guided);

  await load();
}

function sourceHelp(v) {
  return {
    "": t("Every type of video"),
    watch: t("Videos posted by the watch's artists"),
    song: t("Other creators who use or mention a followed artist's song"),
    discovery: t("New creators found through keywords and hashtags"),
  }[v];
}

function kpisHtml(w) {
  const last = w.last_run;
  const status = w.running ? `<span class="badge accent">${icon("loader", 12, "spin")}${t("Running")}</span>`
    : !last ? `<span class="badge">${t("Never run")}</span>`
    : last.status === "ok" ? `<span class="badge success"><span class="dot"></span>OK</span>`
    : `<span class="badge danger"><span class="dot"></span>${t("Error")}</span>`;
  return `<div class="kpis">
    <div class="card kpi"><span class="label">${t("Taking off")}</span><span class="value" ${w.rising ? `style="color:var(--hot)"` : ""}>${fmt(w.rising)}</span><span class="sub">${w.last_check ? t("Last check: {date}", { date: ago(w.last_check) }) : t("No check yet")}</span></div>
    <div class="card kpi"><span class="label">${t("New (24 h)")}</span><span class="value">${fmt(w.new_24h)}</span><span class="sub">${t("{n} videos stored", { n: fmt(w.total) })}</span></div>
    <div class="card kpi"><span class="label">${t("Last run")}</span><span class="value" style="font-size:16px;margin:5px 0 3px">${status}</span><span class="sub">${last ? ago(last.finished_at || last.started_at) + (last.found ? ` · ${tn("{n} video", "{n} videos", last.found, fmt(last.found))}` : "") : "—"}</span></div>
    <div class="card kpi"><span class="label">${t("Next recap")}</span><span class="value" style="font-size:16px;margin:5px 0 3px">${w.schedule_enabled ? icon("clock") + " " + String(w.scheduled_hour).padStart(2, "0") + ":" + String(w.scheduled_minute).padStart(2, "0") : t("Disabled")}</span><span class="sub">${w.next_run ? when(w.next_run) : t("manual runs only")}</span></div>
  </div>`;
}

function noWatchHtml() {
  return `<div class="card empty"><div class="icon">${icon("radar", 20)}</div>
    <h2>${t("Create your first watch")}</h2>
    <p class="muted" style="max-width:460px">${t("A watch = an artist (or a style) to follow, the platforms to search and where to send the recap.")}</p>
    ${can("editor") ? `<a class="btn btn-primary" href="#/watches/new">${icon("plus")}${t("New watch")}</a>` : ""}</div>`;
}

function emptyHtml(watch, favorites, f) {
  if (favorites) return `<div class="card empty"><div class="icon">${icon("star", 20)}</div><h2>${t("No favorites")}</h2>
    <p class="muted">${t("Click the star on a video to keep it here.")}</p></div>`;
  const filtered = f.fmt || f.up || f.q || f.pf || f.src || f.days !== "0";
  return `<div class="card empty"><div class="icon">${icon("search", 20)}</div>
    <h2>${filtered ? t("No videos match these filters") : t("No videos yet")}</h2>
    <p class="muted">${filtered ? t("Widen the period or remove filters.") : watch && can("editor") ? t("Start a first run with the Run button.") : t("Results will appear after the next run.")}</p></div>`;
}

function skeleton(view) {
  if (view === "list") return `<div class="card skeleton" style="height:420px"></div>`;
  return `<div class="vgrid">${Array.from({ length: 10 }, () => `<div class="skeleton" style="aspect-ratio:4/6.2"></div>`).join("")}</div>`;
}

function perfLabel(i) {
  if (i.vs_median && i.vs_median >= 1.5) return t("{n}× their usual", { n: fmt(i.vs_median) });
  if (i.follower_ratio && i.follower_ratio >= 0.5) return t("{n}× their followers", { n: fmt(i.follower_ratio) });
  return "";
}

function voteButtons(i) {
  const b = (v, cls, ic, label) => `<button class="vote ${cls} ${i.vote === v ? "on" : ""}" data-vote="${v}" data-id="${i.id}" aria-label="${label}" title="${label}" aria-pressed="${i.vote === v}">${icon(ic, 14)}</button>`;
  return b(1, "up", "thumbup", t("More like this")) + b(-1, "down", "thumbdown", t("Less like this"));
}

// The vote changes the ranking of the whole watch; a disliked video leaves the list
async function sendVote(i, value, cardEl) {
  const next = i.vote === value ? 0 : value;
  try {
    await api(`/api/videos/${i.id}/vote`, { method: "POST", body: { value: next } });
    i.vote = next;
    $$(`[data-vote][data-id="${i.id}"]`).forEach(b => {
      b.classList.toggle("on", Number(b.dataset.vote) === next);
      b.setAttribute("aria-pressed", Number(b.dataset.vote) === next);
    });
    if (next < 0 && cardEl) cardEl.remove();
    toast(next > 0 ? t("Noted: more videos like this one") : next < 0 ? t("Noted: this video is hidden") : t("Opinion removed"));
  } catch (e) { toast(e.message, "error"); }
}

function addLink(watch, done) {
  openModal({
    title: t("Add a link"),
    body: `<div class="field"><label for="l-url">${t("Video links, one per line")}</label><textarea class="textarea" id="l-url" rows="4" placeholder="https://www.tiktok.com/@…/video/…"></textarea>
      <span class="hint">${t("TikTok, YouTube and Bilibili: the numbers are read automatically. A TikTok creator is then followed for free. Instagram, Douyin and Xiaohongshu: only the link is kept.")}</span></div>`,
    foot: `<button class="btn" data-close>${t("Cancel")}</button><button class="btn btn-primary" id="l-ok">${t("Add")}</button>`,
    onMount: (m, close) => {
      const ok = m.querySelector("#l-ok");
      ok.onclick = async () => {
        const box = m.querySelector("#l-url"), left = [];
        const urls = [...new Set(box.value.split(/\s+/).filter(Boolean))].slice(0, 30);
        let last = null, added = 0, problem = "";
        for (const [n, url] of urls.entries()) {
          busy(ok, true, `${n + 1}/${urls.length}`);
          try { last = await api("/api/videos/link", { method: "POST", body: { watch_id: watch.id, url } }); added++; }
          catch (e) { left.push(url); problem = e.message; }
        }
        busy(ok, false);
        if (added) { toast(t("Videos added: {n}", { n: added })); done(); }
        if (!left.length && last) { close(); if (urls.length === 1) openVideo(last, [last]); return; }
        box.value = left.join("\n");  // only the ones that failed stay
        if (problem) toast(problem, "error");
      };
    },
  });
}

function riseBadge(i) {
  const pace = i.rising_reason === "growth" ? "+" + t("{n}/day", { n: fmt(i.growth_day) }) : t("Taking off");
  return `<span class="rise-badge" title="${t("Taking off")}">${icon("trend", 12)}${pace}</span>`;
}

function reachHtml(i) {
  return i.views
    ? `<span>${icon("eye", 13)} ${fmt(i.views)}</span><span>${icon("zap", 13)} ${t("{n}/day", { n: fmt(i.views_per_day) })}</span>`
    : `<span>${icon("heart", 13)} ${fmt(i.likes)}</span><span>${icon("bookmark", 13)} ${fmt(i.saves)}</span>`;
}

function cardHtml(i) {
  const perf = perfLabel(i);
  const hot = (i.score || 0) >= 12;
  return `<article class="vcard" data-open="${i.id}" tabindex="0" aria-label="${esc(i.artist)} — ${esc(i.title)}">
    <div class="vthumb pf-${esc(i.platform)}">
      <div class="ph">${esc(PLATFORMS[i.platform]?.label || "")}</div>
      ${i.thumbnail ? `<img src="${esc(i.thumbnail)}" alt="" loading="lazy" referrerpolicy="no-referrer" data-img>` : ""}
      <span class="tl ov-badge">${pfDot(i.platform)}${esc(PLATFORMS[i.platform]?.label || i.platform)}</span>
      <span class="tr score-badge ${hot ? "hot" : ""}" title="${t("Outperformance score")}">${(i.score || 0).toFixed(1)}</span>
      ${i.rising ? riseBadge(i) : ""}
      <div class="bl">${reachHtml(i)}</div>
    </div>
    <div class="vbody">
      <div class="who"><strong class="truncate">${esc(i.artist || "—")}</strong>
        ${voteButtons(i)}
        <button class="fav-btn ${i.is_favorite ? "on" : ""}" data-fav="${i.id}" aria-label="${t("Favorite")}" aria-pressed="${i.is_favorite}">${icon("star", 15)}</button></div>
      <p class="title">${esc(i.title || i.caption || "")}</p>
      <div class="meta">
        <span class="src-tag">${esc(FORMATS[i.format && i.format !== "other" ? i.format : ""] || SOURCES[i.source]?.short || "")}</span>
        ${perf ? `<span class="perf">${icon("trend", 12)} ${perf}</span>` : ""}
        <span class="spacer"></span><span class="nowrap">${i.published_at ? ago(i.published_at) : ""}</span>
      </div>
    </div>
  </article>`;
}

function listHtml(items, showWatch) {
  return `<div class="card table-wrap"><table class="vtable">
    <thead><tr><th></th><th>${t("Video")}</th><th>${t("Platform")}</th><th>${t("Type")}</th>${showWatch ? `<th>${t("Watch")}</th>` : ""}
      <th class="num">${t("Score")}</th><th class="num">${t("Views")}</th><th class="num">${t("Views/day")}</th><th class="num">${t("Likes")}</th><th>${t("Perf.")}</th><th>${t("Published")}</th><th></th></tr></thead>
    <tbody>${items.map(i => `<tr data-open="${i.id}" tabindex="0">
      <td>${i.thumbnail ? `<img class="mini" src="${esc(i.thumbnail)}" alt="" loading="lazy" referrerpolicy="no-referrer" data-img>` : `<div class="mini"></div>`}</td>
      <td style="max-width:340px"><div class="truncate" style="font-weight:600">${esc(i.artist)}</div><div class="truncate muted small">${esc(i.title)}</div></td>
      <td>${pfBadge(i.platform)}</td>
      <td class="small muted nowrap">${esc(SOURCES[i.source]?.short || "")}</td>
      ${showWatch ? `<td class="small muted">${esc(i.watch_name)}</td>` : ""}
      <td class="num" style="font-weight:700">${(i.score || 0).toFixed(1)}</td>
      <td class="num">${i.views ? fmt(i.views) : "—"}</td>
      <td class="num">${fmt(i.views_per_day)}</td>
      <td class="num">${fmt(i.likes)}</td>
      <td class="perf small nowrap">${i.rising ? riseBadge(i) + " " : ""}${perfLabel(i)}</td>
      <td class="small muted nowrap">${i.published_at ? ago(i.published_at) : "—"}</td>
      <td class="row" style="gap:2px;border:0">${voteButtons(i)}<button class="fav-btn ${i.is_favorite ? "on" : ""}" data-fav="${i.id}" aria-label="${t("Favorite")}">${icon("star", 15)}</button></td>
    </tr>`).join("")}</tbody></table></div>`;
}

async function toggleFav(id, btn, items) {
  try {
    const r = await api(`/api/videos/${id}/favorite`, { method: "POST" });
    const it = items.find(i => i.id === id);
    if (it) it.is_favorite = r.is_favorite;
    $$(`[data-fav="${id}"]`).forEach(b => { b.classList.toggle("on", r.is_favorite); b.setAttribute("aria-pressed", r.is_favorite); });
    toast(r.is_favorite ? t("Added to your favorites") : t("Removed from your favorites"));
  } catch (e) { toast(e.message, "error"); }
}

// ---------- Video player ----------
export function openVideo(i, items) {
  if (!i) return;
  const metric = (v, l) => `<div class="metric"><div class="v">${v}</div><div class="l">${l}</div></div>`;
  const perf = perfLabel(i);
  const player = i.embed_url
    ? `<iframe src="${esc(i.embed_url)}" allow="autoplay; encrypted-media; picture-in-picture; fullscreen" allowfullscreen referrerpolicy="strict-origin-when-cross-origin" title="${t("Player")}"></iframe>`
    : `${i.thumbnail ? `<img src="${esc(i.thumbnail)}" alt="" referrerpolicy="no-referrer">` : ""}
       <div class="no-embed"><span class="small" style="opacity:.8">${t("{platform} does not allow embedded playback", { platform: esc(PLATFORMS[i.platform]?.label) })}</span>
       <a class="btn btn-primary" href="${esc(i.url)}" target="_blank" rel="noopener noreferrer">${icon("external")}${t("Open the video")}</a></div>`;
  openModal({
    raw: true,
    cls: "player-modal",
    body: `
      <div class="player-pane">${player}</div>
      <div class="detail-pane">
        <div class="row">${pfBadge(i.platform)}<span class="badge">${esc(SOURCES[i.source]?.label || "")}</span>
          ${FORMATS[i.format] && i.format !== "other" ? `<span class="badge">${FORMATS[i.format]}</span>` : ""}
          <span class="spacer"></span><button class="btn btn-ghost btn-sm btn-icon" data-close aria-label="${t("Close")}">${icon("x")}</button></div>
        <div class="stack-sm">
          <h2>${esc(i.artist || "—")}</h2>
          <p class="muted">${esc(i.title)}</p>
        </div>
        <div class="metric-grid">
          ${metric(`<span style="color:var(--accent)">${(i.score || 0).toFixed(1)}</span>`, t("Score"))}
          ${metric(i.views ? fmt(i.views) : t("n/a"), t("Views"))}
          ${metric(fmt(i.views_per_day) + (i.views ? "" : "*"), t("Views/day"))}
          ${metric(fmt(i.likes), t("Likes"))}
          ${metric(fmt(i.comments), t("Comments"))}
          ${metric(fmt(i.saves || i.shares), i.saves ? t("Saves") : t("Shares"))}
        </div>
        ${!i.views ? `<p class="hint">* ${t("Estimated from interactions: {platform} does not publish view counts.", { platform: esc(PLATFORMS[i.platform]?.label) })}</p>` : ""}
        ${i.rising ? `<div class="row wrap">${riseBadge(i)}${i.rising_reason === "growth" && i.acceleration ? `<span class="small">${t("{n}× faster than before", { n: fmt(i.acceleration) })}</span>` : ""}</div>` : ""}
        <div class="stack-sm"><span class="label">${i.views ? t("View growth") : t("View growth (estimated)")}</span><div data-chart style="min-height:20px"></div></div>
        ${perf ? `<div class="callout info">${icon("trend")}<div><strong>${perf}</strong> — ${t("this video does much better than usual for this creator: the format or the hook is worth studying.")}</div></div>` : ""}
        ${i.sound && !/^original sound/i.test(i.sound) ? `<div class="row">${icon("music")}<span>${esc(i.sound)}</span></div>` : ""}
        ${i.caption ? `<div class="stack-sm"><span class="label">${t("Caption")}</span><div class="caption-box">${esc(i.caption)}</div>
          ${!locale.startsWith("zh") && /[\u4e00-\u9fff]/.test(i.caption + i.title) ? `<a class="small" target="_blank" rel="noopener noreferrer" href="https://translate.google.com/?sl=zh-CN&tl=${locale.slice(0, 2)}&op=translate&text=${encodeURIComponent((i.title + "\n" + i.caption).slice(0, 1500))}">${icon("globe", 13)} ${t("Translate")}</a>` : ""}</div>` : ""}
        <div class="stack-sm" data-analysis hidden></div>
        <div class="small muted stack-sm" style="gap:4px">
          ${i.creator_subscribers ? `<span>${icon("users", 13)} ${t("{n} followers", { n: fmt(i.creator_subscribers) })}</span>` : ""}
          ${i.duration ? `<span>${icon("clock", 13)} ${t("Length: {n} s", { n: i.duration })}</span>` : ""}
          <span>${icon("clock", 13)} ${t("Published: {date}", { date: i.published_at ? when(i.published_at) : "—" })} · ${t("Found: {date}", { date: ago(i.first_seen_at) })}</span>
          ${i.watch_name ? `<span>${icon("radar", 13)} ${t("Watch: {name}", { name: esc(i.watch_name) })}</span>` : ""}
        </div>
        <div class="row wrap">
          <a class="btn btn-primary" href="${esc(i.url)}" target="_blank" rel="noopener noreferrer">${icon("external")}${t("Open on {platform}", { platform: esc(PLATFORMS[i.platform]?.label) })}</a>
          ${can("editor") && i.source !== "own" ? `<button class="btn" data-board>${icon("board")}${t("Add to the board")}</button>` : ""}
          <button class="btn" data-fav-modal>${icon("star")}${i.is_favorite ? t("Remove from favorites") : t("Add to favorites")}</button>
          ${i.source !== "own" ? voteButtons(i) : ""}
          <button class="btn btn-ghost btn-icon" data-copy title="${t("Copy link")}">${icon("copy")}</button>
        </div>
      </div>`,
    onMount: m => {
      const chart = m.querySelector("[data-chart]");
      api(`/api/videos/${i.id}/history`).then(h => { if (chart.isConnected) growthChart(chart, h); }).catch(() => {});
      loadAnalysis(m.querySelector("[data-analysis]"), i);
      m.querySelector("[data-board]")?.addEventListener("click", () => addToBoard(i));
      m.querySelectorAll("[data-vote]").forEach(b => b.onclick = () => sendVote(i, Number(b.dataset.vote)));
      m.querySelector("[data-copy]").onclick = async () => {
        try { await navigator.clipboard.writeText(i.url); toast(t("Link copied")); } catch { toast(t("Could not copy"), "error"); }
      };
      m.querySelector("[data-fav-modal]").onclick = async e => {
        await toggleFav(i.id, null, items);
        e.currentTarget.innerHTML = `${icon("star")}${i.is_favorite ? t("Remove from favorites") : t("Add to favorites")}`;
      };
    },
  });
}

async function loadAnalysis(box, video) {
  let r;
  try { r = await api(`/api/videos/${video.id}/analysis`); } catch { return; }
  const show = () => {
    const a = r.analysis, write = can("editor") && r.ai_ready;
    if (!box.isConnected || (!a && !write)) return;
    box.hidden = false;
    box.innerHTML = `<div class="row"><span class="label">${t("Why it works")}</span><span class="spacer"></span>
        ${write ? `<button class="btn btn-sm">${icon("sparkles", 14)}${a ? t("Analyse again") : t("Analyse with AI")}</button>` : ""}</div>
      ${a ? `<div class="caption-box" style="max-height:none">${esc(a.content)}</div>
        <p class="hint">${t("Pictures seen by the AI: {n}. Comments read: {m}. It does not hear the sound.", { n: a.pictures, m: a.comments })}</p>`
        : `<p class="hint">${t("The AI looks at the first seconds and reads the comments.")}</p>`}`;
    box.querySelector("button")?.addEventListener("click", async e => {
      const btn = e.currentTarget;
      busy(btn, true, t("Analysing…"));
      try { r = await api(`/api/videos/${video.id}/analysis`, { method: "POST" }); show(); }
      catch (err) { toast(err.message, "error"); busy(btn, false); }
    });
  };
  show();
}

// ---------- Getting started ----------
async function loadGuide(watch) {
  const box = $("#guide"), key = `tt_guide_${watch.id}`;
  if (!box) return;
  try { if (localStorage.getItem(key) === "hidden") return; } catch {}
  let done;
  try { done = await api(`/api/watches/${watch.id}/setup`); } catch { return; }
  const page = go => `#/watches/${watch.id}?go=s-${go}`, admin = can("admin");
  const steps = [
    ["description", t("Describe your artist"), t("Style, voice, tracks to push: without it, the AI ideas stay general."), page("general")],
    ["own", t("Add your artist's accounts"), t("To see what works for them, and to learn from it."), page("general")],
    ["artists", t("Follow at least 3 similar artists"), t("Their videos and the use of their songs are the best source of ideas."), page("artists")],
    ["run", t("Start the first run"), t("It collects the first videos, in 1 to 5 minutes."), "run"],
    ["ai", t("Choose an AI"), t("For the video ideas, the shooting plans and the questions. Gemini has a free plan."), admin && "#/admin/settings?go=ai-card"],
    ["bot", t("Connect the Telegram bot"), t("For the daily recap, the alerts and the questions from your phone."), admin && "#/admin/settings?go=key-telegram_bot_token"],
    ["chat", t("Choose the Telegram group of this watch"), t("Add the bot to it, then write /id to get its number."), page("delivery")],
  ];
  const left = steps.filter(([k]) => !done[k]);
  if (!left.length || !document.body.contains(box)) return;
  const count = steps.length - left.length;
  box.innerHTML = `<section class="card card-body stack guide" aria-label="${t("Getting started")}">
    <div class="row"><h2>${t("Getting started")}</h2><span class="small muted">${t("{n} of {total}", { n: count, total: steps.length })}</span><span class="spacer"></span>
      <button class="btn btn-ghost btn-sm" id="guide-hide">${t("Hide")}</button></div>
    <div class="guide-bar"><span style="width:${count / steps.length * 100}%"></span></div>
    <ul>${steps.map(([k, title, why, to]) => `<li class="${done[k] ? "done" : ""}"><span class="guide-mark">${done[k] ? icon("check", 14) : ""}</span>
      <div><strong>${title}</strong>${done[k] ? "" : `<div class="small muted">${why}</div>`}</div>
      ${done[k] ? "" : !to ? `<span class="small faint">${t("ask an admin")}</span>` : to === "run" ? `<button class="btn btn-sm" id="guide-run">${t("Run")}</button>` : `<a class="btn btn-sm" href="${to}">${t("Do it")}</a>`}</li>`).join("")}</ul>
  </section>`;
  $("#guide-hide").onclick = () => { try { localStorage.setItem(key, "hidden"); } catch {} box.innerHTML = ""; };
  $("#guide-run")?.addEventListener("click", () => ($("#run-btn") ? $("#run-btn").click() : navigate(`#/explore?watch=${watch.id}`)));
}

// ---------- Brief / insights ----------
async function loadInsights(watch) {
  const box = $("#insights");
  if (!box) return;
  let b = null;
  try { b = await api(`/api/watches/${watch.id}/brief`); } catch { return; }
  if (!b || (!b.content && !(b.sounds || []).length)) {
    box.innerHTML = state.me.role === "admin" || can("editor") ? `<div class="callout info">${icon("sparkles")}<div>
      <strong>${t("AI video ideas")}</strong> — ${t("Choose an AI ({keys}) and describe the artist in {watch}: every run will bring you 5 concrete ideas based on what works.", {
        keys: state.me.role === "admin" ? `<a href="#/admin/settings">${t("API keys")}</a>` : t("ask an admin"),
        watch: `<a href="#/watches/${watch.id}">${t("the watch")}</a>`,
      })}</div></div>` : "";
    return;
  }
  box.innerHTML = `<details class="card insights" ${sessionOpen(watch.id) ? "open" : ""}>
    <summary>${icon("chevron", 16, "chev")}${icon("sparkles")}<h2>${t("Video ideas")}</h2>
      <span class="faint small">${ago(b.created_at)}</span><span class="spacer"></span>
      ${(b.sounds || []).length ? `<span class="badge accent">${icon("music", 12)}${tn("{n} trending sound", "{n} trending sounds", b.sounds.length)}</span>` : ""}</summary>
    <div class="body">
      ${(b.sounds || []).length ? `<div class="sounds">${b.sounds.slice(0, 10).map(s =>
        `<a class="sound-chip" href="${esc(s.example)}" target="_blank" rel="noopener noreferrer" title="${tn("{n} video", "{n} videos", s.count)} · ${t("{n} views", { n: fmt(s.views) })}">${icon("music", 12)}${esc(s.sound)} <b>· ${tn("{n} creator", "{n} creators", s.creators ?? s.count)}</b></a>`).join("")}</div>` : ""}
      ${b.content ? `<div class="brief-text">${esc(b.content)}</div>` : `<p class="muted small">${t("Choose an AI to receive video ideas.")}</p>`}
    </div></details>`;
  box.querySelector("details").addEventListener("toggle", e => {
    try { sessionStorage.setItem("tt_ins_" + watch.id, e.target.open ? "1" : "0"); } catch {}
  });
}

function sessionOpen(id) {
  try { return sessionStorage.getItem("tt_ins_" + id) !== "0"; } catch { return true; }
}

// ---------- Runs & progress ----------
export async function runWatch(watch, onDone, isCurrent = () => true) {
  const ask = openModal({
    title: t("Run “{name}”", { name: watch.name }),
    body: `<p class="muted">${t("Collects new videos from the enabled platforms. Takes 1 to 5 minutes.")}</p>
      <label class="switch"><input type="checkbox" id="run-tg" checked><span class="track"></span>${t("Send the recap on Telegram")}</label>`,
    foot: `<button class="btn" data-close>${t("Cancel")}</button><button class="btn btn-primary" data-go>${icon("zap")}${t("Run")}</button>`,
    onMount: (m, close) => {
      m.querySelector("[data-go]").onclick = async () => {
        try {
          await api(`/api/watches/${watch.id}/run`, { method: "POST", query: { telegram: m.querySelector("#run-tg").checked } });
          close();
          toast(t("Run started"));
          watch.running = true;
          pollRun(watch, onDone, isCurrent);
          refreshWatches();
        } catch (e) { toast(e.message, "error"); }
      };
    },
  });
  void ask;
}

function pollRun(watch, onDone, isCurrent) {
  clearTimeout(pollTimer);
  const tick = async () => {
    if (!isCurrent()) return;
    let r;
    try { r = await api(`/api/watches/${watch.id}/runs`, { query: { limit: 1 } }); } catch { return; }
    const run = r.runs[0];
    const banner = $("#run-banner");
    const btn = $("#run-btn");
    if (r.running) {
      const lines = (run?.log || "").trim().split("\n");
      if (banner) banner.innerHTML = `<div class="callout info">${icon("loader", 16, "spin")}<div style="min-width:0">
        <strong>${t("Run in progress…")}</strong><div class="small truncate">${esc((lines[lines.length - 1] || "").replace(/^\[[\d:]+\]\s*/, ""))}</div></div></div>`;
      if (btn) busy(btn, true, t("Running"));
      pollTimer = setTimeout(tick, 2500);
    } else {
      if (btn) busy(btn, false);
      if (banner) {
        banner.innerHTML = run?.status === "error"
          ? `<div class="callout">${icon("alert")}<div><strong>${t("The last run failed.")}</strong> <a href="#/watches/${watch.id}">${t("View the log")}</a></div></div>`
          : "";
      }
      if (run?.status === "ok") toast(`${t("Run finished")} · ${tn("{n} video", "{n} videos", run.found, fmt(run.found))}`);
      await refreshWatches();
      onDone?.();
    }
  };
  tick();
}
