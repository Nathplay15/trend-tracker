import { api } from "../api.js";
import { lang, languageOptions, locale, t, tn } from "../i18n.js";
import { can, navigate, refreshWatches, state } from "../app.js";
import {
  $, $$, ago, avatarColor, busy, confirmDialog, esc, fmt, icon, openMenu, PLATFORMS, pfDot, toast, when,
} from "../ui.js";
import { runWatch } from "./explore.js";

// ---------- List ----------
export async function renderWatches(view) {
  await refreshWatches();
  const ws = state.watches;
  view.innerHTML = `
  <div class="page">
    <div class="page-head">
      <div class="titles"><h1>${t("Watches")}</h1>
        <p class="muted">${t("Each watch follows artists, searches platforms and sends its own recap.")}</p></div>
      ${can("editor") ? `<a class="btn btn-primary" href="#/watches/new">${icon("plus")}${t("New watch")}</a>` : ""}
    </div>
    ${ws.length ? `<div class="wgrid">${ws.map(wCard).join("")}</div>` : `<div class="card empty"><div class="icon">${icon("radar", 20)}</div>
      <h2>${t("No watches")}</h2><p class="muted">${t("Create the first one to start spotting trends.")}</p></div>`}
  </div>`;

  view.onclick = async e => {
    const run = e.target.closest("[data-run]");
    const more = e.target.closest("[data-more]");
    if (run) {
      const w = ws.find(x => x.id === Number(run.dataset.run));
      return runWatch(w, () => renderWatches(view));
    }
    if (more) {
      const w = ws.find(x => x.id === Number(more.dataset.more));
      const items = [
        { label: t("Open trends"), icon: "compass", onClick: () => navigate(`#/explore?watch=${w.id}`) },
      ];
      if (can("editor")) {
        items.push({ label: t("Edit"), icon: "edit", onClick: () => navigate(`#/watches/${w.id}`) });
        items.push({ label: t("Duplicate"), icon: "copy", onClick: () => duplicate(w) });
        if (state.me.role === "admin" || w.owner_id === state.me.id) {
          items.push("-", { label: t("Delete"), icon: "trash", danger: true, onClick: () => remove(w, () => renderWatches(view)) });
        }
      }
      openMenu(more, items);
    }
  };
}

function wCard(w) {
  const last = w.last_run;
  const status = w.running ? `<span class="badge accent">${icon("loader", 12, "spin")}${t("Running")}</span>`
    : !last ? `<span class="badge">${t("Never run")}</span>`
    : last.status === "ok" ? `<span class="badge success"><span class="dot"></span>${ago(last.finished_at)}</span>`
    : `<span class="badge danger"><span class="dot"></span>${t("Error")} ${ago(last.finished_at)}</span>`;
  return `<div class="card wcard">
    <div class="row" style="align-items:flex-start">
      <span class="avatar" style="background:${avatarColor(w.name)};border-radius:9px">${icon("radar", 15)}</span>
      <div style="min-width:0;flex:1">
        <a href="#/explore?watch=${w.id}" style="color:inherit"><h2 class="truncate">${esc(w.name)}</h2></a>
        <div class="faint small">${t("by {name}", { name: esc(w.owner || "—") })}</div>
      </div>
      <button class="btn btn-ghost btn-sm btn-icon" data-more="${w.id}" aria-label="${t("Actions")}">${icon("more")}</button>
    </div>
    <div class="pfs">${w.platforms.map(p => `<span class="badge">${pfDot(p)}${esc(PLATFORMS[p]?.label || p)}${w.counts[p] ? ` · ${fmt(w.counts[p])}` : ""}</span>`).join("")}</div>
    <p class="muted small truncate">${w.artists.length ? esc(w.artists.map(a => a.name).join(", ")) : t("No followed artists — discovery only")}</p>
    <div class="wstats">
      <div class="metric"><div class="v">${fmt(w.total)}</div><div class="l">${t("videos")}</div></div>
      <div class="metric"><div class="v">${fmt(w.new_24h)}</div><div class="l">${t("new in 24 h")}</div></div>
      <div class="metric"><div class="v" style="font-size:14px;padding:3px 0">${w.schedule_enabled ? String(w.scheduled_hour).padStart(2, "0") + ":" + String(w.scheduled_minute).padStart(2, "0") : t("Manual")}</div><div class="l">${t("daily recap")}</div></div>
    </div>
    <div class="row">${status}<span class="spacer"></span>
      <a class="btn btn-sm" href="#/explore?watch=${w.id}">${t("View")}</a>
      ${can("editor") ? `<button class="btn btn-sm btn-primary" data-run="${w.id}" ${w.running ? "disabled" : ""}>${icon("zap", 14)}${t("Run")}</button>` : ""}
    </div>
  </div>`;
}

async function duplicate(w) {
  try {
    const n = await api(`/api/watches/${w.id}/duplicate`, { method: "POST" });
    await refreshWatches();
    toast(t("Watch duplicated (automatic runs disabled)"));
    navigate(`#/watches/${n.id}`);
  } catch (e) { toast(e.message, "error"); }
}

async function remove(w, after) {
  const ok = await confirmDialog({
    title: t("Delete this watch?"),
    message: t("“{name}” and its videos ({n}) will be permanently deleted, including from everyone's favorites.", { name: esc(w.name), n: fmt(w.total) }),
    confirm: t("Delete"), danger: true,
  });
  if (!ok) return;
  try {
    await api(`/api/watches/${w.id}`, { method: "DELETE" });
    toast(t("Watch deleted"));
    await refreshWatches();
    after?.();
  } catch (e) { toast(e.message, "error"); }
}

// ---------- Editor ----------
const CN_SUGGESTIONS = ["外国歌手", "老外唱中文", "欧美宝藏歌手", "欧美小众歌曲", "英文歌推荐", "宝藏歌曲", "治愈英文歌", "抖音热歌英文", "街头演唱", "原创歌曲"];
const CN_MEANINGS = {
  "外国歌手": "foreign singer", "老外唱中文": "foreigner singing in Chinese", "欧美宝藏歌手": "hidden gem Western artist",
  "欧美小众歌曲": "niche Western song", "英文歌推荐": "English song picks", "宝藏歌曲": "hidden gem song",
  "治愈英文歌": "soothing English song", "抖音热歌英文": "English hit on Douyin", "街头演唱": "street singing", "原创歌曲": "original song",
};

const EMPTY = {
  name: "", description: "", platforms: Object.keys(PLATFORMS), artists: [],
  regions: "US,GB", min_followers: 0, max_followers: 1000000, max_age_days: 14, self_promo_only: true,
  own: {}, excluded_artists: "taylor swift,ed sheeran,billie eilish,the weeknd,dua lipa", top_n: 10,
  schedule_enabled: true, scheduled_hour: 9, scheduled_minute: 0, telegram_chat_id: "", language: "en",
  weekly_report: true, auto_analyze: 3, follow_charts: true, alerts_enabled: true, alert_sensitivity: "normal", check_hours: 3,
};

const hours = n => new Intl.NumberFormat(locale, { style: "unit", unit: "hour", unitDisplay: "long" }).format(n);

export async function renderWatchEditor(view, id) {
  const editable = can("editor");
  if (!id && !editable) return navigate("#/watches");
  const [w, platforms] = await Promise.all([
    id ? api(`/api/watches/${id}`) : api("/api/watches/defaults").then(d => ({ ...EMPTY, ...d, language: lang })),
    api("/api/platforms"),
  ]);
  state.platforms = platforms;
  const dis = editable ? "" : "disabled";

  const sections = [
    ["general", t("General")], ["platforms", t("Platforms")], ["artists", t("Followed artists")],
    ["west", t("Western discovery")], ["china", t("Chinese discovery")], ["filters", t("Filters")], ["delivery", t("Telegram recap")], ["alerts", t("Take-off alerts")],
    ...(id ? [["history", t("History")]] : []),
  ];

  view.innerHTML = `
  <div class="page">
    <div class="page-head">
      <div class="titles">
        <a href="#/watches" class="small muted">← ${t("Watches")}</a>
        <h1>${id ? esc(w.name) : t("New watch")}</h1>
      </div>
      ${id ? `<a class="btn" href="#/explore?watch=${id}">${icon("compass")}${t("Open trends")}</a>` : ""}
    </div>
    <div class="editor-layout">
      <nav class="editor-nav">${sections.map(([k, l]) => `<a class="nav-item" href="#s-${k}" data-jump="${k}">${l}</a>`).join("")}</nav>
      <form id="wf" class="stack" novalidate>

        <section class="card card-body stack" id="s-general">
          <div class="section-title"><h2>${t("General")}</h2></div>
          <div class="field"><label for="f-name">${t("Watch name")}</label>
            <input class="input" id="f-name" value="${esc(w.name)}" placeholder="${t("e.g. Lina — China launch")}" required maxlength="80" ${dis}></div>
          <div class="field"><label for="f-desc">${t("The artist in a few lines")}</label>
            <textarea class="textarea" id="f-desc" rows="4" placeholder="${t("Style, voice, themes, tracks to push, languages, what they are willing to film, target markets (e.g. China)…")}" ${dis}>${esc(w.description)}</textarea>
            <span class="hint">${t("Used by the AI to suggest suitable video ideas. The more precise, the better the ideas.")}</span></div>
          <div class="field"><span class="label">${t("Accounts of your artist")}</span>
            <div class="grid-2">${["tiktok", "instagram", "youtube", "bilibili"].map(k => `<input class="input" data-own="${k}" value="${esc(w.own?.[k] || "")}" placeholder="${PLATFORMS[k].label}" aria-label="${PLATFORMS[k].label}" ${dis}>`).join("")}</div>
            <span class="hint">${t("Optional. Follows their results in My artist, without mixing them with the trends.")}</span></div>
        </section>

        <section class="card card-body stack" id="s-platforms">
          <div class="section-title"><h2>${t("Platforms")}</h2><p class="muted small">${t("Platforms marked in orange need a key set up by an admin.")}</p></div>
          ${["west", "cn"].map(g => `<div class="stack-sm"><span class="label">${g === "west" ? t("West") : t("China")}</span>
            <div class="pf-grid">${Object.entries(PLATFORMS).filter(([, p]) => p.region === g).map(([k, p]) => {
              const on = w.platforms.includes(k);
              const av = platforms[k] || { ok: true, note: "" };
              return `<label class="pf-toggle pf-${k} ${on ? "on" : ""}">
                <input type="checkbox" name="pf" value="${k}" ${on ? "checked" : ""} ${dis}>
                <span class="t"><span class="row" style="gap:6px">${pfDot(k)}<strong>${p.label}</strong></span>
                <span class="small ${av.ok ? "faint" : ""}" style="${av.ok ? "" : "color:var(--warning)"}">${esc(t(av.note))}</span></span></label>`;
            }).join("")}</div></div>`).join("")}
        </section>

        <section class="card card-body stack" id="s-artists">
          <div class="section-title"><h2>${t("Followed artists")}</h2>
            <p class="muted small">${t("Their own videos, plus videos by others who use their song. An empty field = platform skipped for this artist.")}</p></div>
          <div class="table-wrap"><table class="table artists-table" style="min-width:860px">
            <thead><tr><th>${t("Name")}</th><th>TikTok</th><th>Instagram</th><th>YouTube</th><th>Bilibili</th>
              <th title="${t("Searched on Douyin, Xiaohongshu and Bilibili to find videos using the song")}">${t("Song keyword (China)")}</th><th></th></tr></thead>
            <tbody id="artists"></tbody></table></div>
          ${editable ? `<div><button type="button" class="btn btn-sm" id="add-artist">${icon("plus", 14)}${t("Add an artist")}</button></div>` : ""}
          <p class="hint">${t("TikTok / Instagram: username or profile link · YouTube: @handle (empty = automatic search) · Bilibili: exact account name or UID · Keyword: artist name + song title, e.g.")} <code>JVKE golden hour</code></p>
        </section>

        <section class="card card-body stack" id="s-west">
          <div class="section-title"><h2>${t("Western discovery")}</h2><p class="muted small">${t("To find new creators on YouTube Shorts, TikTok and Instagram.")}</p></div>
          <div class="field"><label for="f-yt">${t("YouTube Shorts searches")}</label>
            <textarea class="textarea" id="f-yt" rows="2" ${dis}>${esc(w.yt_queries)}</textarea><span class="hint">${t("Separated by commas. Each search costs 100 units out of 10,000 per day.")}</span></div>
          <div class="field"><label for="f-tags">${t("TikTok & Instagram hashtags")}</label>
            <input class="input" id="f-tags" value="${esc(w.hashtags)}" ${dis}><span class="hint">${t("Without #, separated by commas (through Apify).")}</span></div>
          <div class="grid-2">
            <div class="field"><label for="f-regions">${t("YouTube countries")}</label><input class="input" id="f-regions" value="${esc(w.regions)}" placeholder="US,GB,FR" ${dis}></div>
            <div class="field"><label>&nbsp;</label>
              <label class="switch"><input type="checkbox" id="f-self" ${w.self_promo_only ? "checked" : ""} ${dis}><span class="track"></span>
                <span>${t("Only artists presenting their own music")}</span></label></div>
          </div>
        </section>

        <section class="card card-body stack" id="s-china">
          <div class="section-title"><h2>${t("Chinese discovery")}</h2>
            <p class="muted small">${t("Keywords searched on Douyin, Xiaohongshu and Bilibili. Write them in Chinese: that is what the local audience types.")}</p></div>
          <div class="field"><label for="f-cn">${t("Keywords")}</label>
            <input class="input" id="f-cn" value="${esc(w.cn_keywords)}" ${dis}>
            <span class="hint">${t("The first 5 are used on each run.")}</span></div>
          <label class="switch"><input type="checkbox" id="f-charts" ${w.follow_charts ? "checked" : ""} ${dis}><span class="track"></span>${t("Also search the Western songs rising in the Chinese charts (free)")}</label>
          ${editable ? `<div class="chips" id="cn-sugg">${CN_SUGGESTIONS.map(s => `<button type="button" class="chip" data-s="${esc(s)}" title="${esc(t(CN_MEANINGS[s]))}">+ ${esc(s)} <span class="n">${esc(t(CN_MEANINGS[s]))}</span></button>`).join("")}</div>` : ""}
        </section>

        <section class="card card-body stack" id="s-filters">
          <div class="section-title"><h2>${t("Filters")}</h2></div>
          <div class="grid-3">
            <div class="field"><label for="f-age">${t("Max age (days)")}</label><input class="input" type="number" id="f-age" min="1" max="90" value="${w.max_age_days}" ${dis}></div>
            <div class="field"><label for="f-min">${t("Min followers")}</label><input class="input" type="number" id="f-min" min="0" value="${w.min_followers}" ${dis}><span class="hint">${t("Discovery only")}</span></div>
            <div class="field"><label for="f-max">${t("Max followers")}</label><input class="input" type="number" id="f-max" min="0" value="${w.max_followers}" ${dis}><span class="hint">${t("0 = no limit")}</span></div>
          </div>
          <div class="field"><label for="f-black">${t("Blocked words")}</label>
            <textarea class="textarea" id="f-black" rows="2" ${dis}>${esc(w.blacklist_words)}</textarea><span class="hint">${t("A video whose title or caption contains one of these words is dropped.")}</span></div>
          <div class="field"><label for="f-excl">${t("Artists to exclude")}</label>
            <input class="input" id="f-excl" value="${esc(w.excluded_artists)}" ${dis}></div>
        </section>

        <section class="card card-body stack" id="s-delivery">
          <div class="section-title"><h2>${t("Telegram recap")}</h2></div>
          <label class="switch"><input type="checkbox" id="f-sched" ${w.schedule_enabled ? "checked" : ""} ${dis}><span class="track"></span>${t("Automatic run every day")}</label>
          <div class="grid-3">
            <div class="field"><label for="f-time">${t("Time (server time zone)")}</label>
              <input class="input" type="time" id="f-time" value="${String(w.scheduled_hour).padStart(2, "0")}:${String(w.scheduled_minute).padStart(2, "0")}" ${dis}></div>
            <div class="field"><label for="f-top">${t("Videos in the recap")}</label><input class="input" type="number" id="f-top" min="3" max="30" value="${w.top_n}" ${dis}></div>
            <div class="field"><label for="f-chat">${t("Telegram chat ID")}</label><input class="input" id="f-chat" value="${esc(w.telegram_chat_id)}" placeholder="-1001234567890" ${dis}></div>
          </div>
          <div class="field"><label for="f-lang">${t("Language of the recap and video ideas")}</label>
            <select class="select" id="f-lang" style="max-width:260px" ${dis}>${languageOptions(w.language)}</select></div>
          <p class="hint">${t("Add the bot to your group or channel, then get the chat ID (with @userinfobot for example). The bot itself is set up by an admin.")}</p>
          <p class="hint">${t("From your phone, share a video link with the bot: it joins this watch. In private, this works for the members of the group.")}</p>
          <p class="hint">${t("You can also ask it questions about the trends, in private. In the group, start with /ask or reply to one of its messages.")}</p>
          <label class="switch"><input type="checkbox" id="f-weekly" ${w.weekly_report ? "checked" : ""} ${dis}><span class="track"></span>${t("Weekly report on Monday, one hour after the run")}</label>
          <div class="field"><label for="f-analyze">${t("Best videos explained by the AI at each run")}</label>
            <select class="select" id="f-analyze" style="max-width:260px" ${dis}>${[0, 1, 3, 5, 10].map(n => `<option value="${n}" ${n === w.auto_analyze ? "selected" : ""}>${n || t("None")}</option>`).join("")}</select></div>
          ${id && editable ? `<div class="row wrap"><button type="button" class="btn btn-sm" id="test-tg">${icon("send", 14)}${t("Send a test message")}</button>
            <button type="button" class="btn btn-sm" id="weekly-now">${icon("send", 14)}${t("Send the weekly report now")}</button></div>` : ""}
        </section>

        <section class="card card-body stack" id="s-alerts">
          <div class="section-title"><h2>${t("Take-off alerts")}</h2>
            <p class="muted small">${t("Light checks between two runs catch videos as they take off. They use neither Apify nor YouTube searches.")}</p></div>
          <label class="switch"><input type="checkbox" id="f-alerts" ${w.alerts_enabled ? "checked" : ""} ${dis}><span class="track"></span>${t("Alert me when a video takes off")}</label>
          <div class="grid-2">
            <div class="field"><label for="f-every">${t("Check every")}</label>
              <select class="select" id="f-every" ${dis}>${[1, 2, 3, 6, 12].map(n => `<option value="${n}" ${n === w.check_hours ? "selected" : ""}>${hours(n)}</option>`).join("")}</select></div>
            <div class="field"><label for="f-sens">${t("Sensitivity")}</label>
              <select class="select" id="f-sens" ${dis}>${[["low", t("Low: only the biggest")], ["normal", t("Normal")], ["high", t("High: more alerts")]]
                .map(([v, l]) => `<option value="${v}" ${v === w.alert_sensitivity ? "selected" : ""}>${l}</option>`).join("")}</select></div>
          </div>
          <p class="hint">${t("Sent to this watch's Telegram chat, once per video.")}</p>
        </section>

        ${id ? `<section class="card card-body stack" id="s-history">
          <div class="section-title"><h2>${t("Run history")}</h2></div><div id="runs"><div class="skeleton" style="height:80px"></div></div></section>` : ""}

        ${editable ? `<div class="savebar">
          <button class="btn btn-primary" type="submit" id="save">${icon("check")}${id ? t("Save") : t("Create the watch")}</button>
          ${id ? `<button class="btn" type="button" id="save-run">${icon("zap")}${t("Save and run")}</button>` : ""}
          <span class="spacer"></span><span class="hint" id="dirty"></span></div>` : ""}
      </form>
    </div>
  </div>`;

  // --- artists ---
  const artistRow = (a = {}) => `<tr>
    ${["name", "tiktok", "instagram", "youtube", "bilibili", "cn_keyword"].map(k =>
      `<td><input class="input" data-k="${k}" value="${esc(a[k] || "")}" placeholder="${{ name: t("Name"), tiktok: "handle", instagram: "handle", youtube: "@handle", bilibili: t("account"), cn_keyword: t("Artist + title") }[k]}" ${dis} aria-label="${k}"></td>`).join("")}
    <td>${editable ? `<button type="button" class="btn btn-ghost btn-sm btn-icon" data-del aria-label="${t("Remove")}">${icon("x")}</button>` : ""}</td></tr>`;
  $("#artists").innerHTML = w.artists.length ? w.artists.map(artistRow).join("") : artistRow();
  $("#add-artist")?.addEventListener("click", () => {
    $("#artists").insertAdjacentHTML("beforeend", artistRow());
    $("#artists tr:last-child input").focus();
  });
  $("#artists").addEventListener("click", e => { if (e.target.closest("[data-del]")) { e.target.closest("tr").remove(); markDirty(); } });

  $$("input[name=pf]").forEach(cb => cb.addEventListener("change", () => cb.closest(".pf-toggle").classList.toggle("on", cb.checked)));
  $("#cn-sugg")?.addEventListener("click", e => {
    const b = e.target.closest("[data-s]"); if (!b) return;
    const cur = $("#f-cn").value.split(",").map(s => s.trim()).filter(Boolean);
    if (!cur.includes(b.dataset.s)) cur.push(b.dataset.s);
    $("#f-cn").value = cur.join(","); markDirty();
  });
  $$("[data-jump]").forEach(a => a.addEventListener("click", e => {
    e.preventDefault();
    document.getElementById("s-" + a.dataset.jump)?.scrollIntoView({ behavior: "smooth", block: "start" });
  }));

  let dirty = false;
  function markDirty() { dirty = true; const d = $("#dirty"); if (d) d.textContent = t("Unsaved changes"); }
  $("#wf").addEventListener("input", markDirty);

  function collect() {
    const [hh, mm] = ($("#f-time").value || "09:00").split(":").map(Number);
    return {
      name: $("#f-name").value.trim(),
      description: $("#f-desc").value,
      own: Object.fromEntries($$("[data-own]").map(i => [i.dataset.own, i.value.trim()])),
      platforms: $$("input[name=pf]:checked").map(c => c.value),
      artists: $$("#artists tr").map(tr => Object.fromEntries($$("input", tr).map(i => [i.dataset.k, i.value.trim()]))).filter(a => a.name),
      yt_queries: $("#f-yt").value, hashtags: $("#f-tags").value, cn_keywords: $("#f-cn").value,
      regions: $("#f-regions").value, self_promo_only: $("#f-self").checked,
      max_age_days: Number($("#f-age").value) || 14, min_followers: Number($("#f-min").value) || 0,
      max_followers: Number($("#f-max").value) || 0,
      blacklist_words: $("#f-black").value, excluded_artists: $("#f-excl").value,
      schedule_enabled: $("#f-sched").checked, scheduled_hour: hh || 0, scheduled_minute: mm || 0,
      top_n: Number($("#f-top").value) || 10, telegram_chat_id: $("#f-chat").value.trim(),
      language: $("#f-lang").value,
      weekly_report: $("#f-weekly").checked, auto_analyze: Number($("#f-analyze").value),
      follow_charts: $("#f-charts").checked, alerts_enabled: $("#f-alerts").checked, alert_sensitivity: $("#f-sens").value, check_hours: Number($("#f-every").value),
    };
  }

  async function save(andRun = false) {
    const body = collect();
    if (!body.name) { toast(t("Give the watch a name"), "error"); $("#f-name").focus(); return; }
    if (!body.platforms.length) { toast(t("Enable at least one platform"), "error"); return; }
    const btn = andRun ? $("#save-run") : $("#save");
    busy(btn, true);
    try {
      const saved = await api(id ? `/api/watches/${id}` : "/api/watches", { method: id ? "PUT" : "POST", body });
      dirty = false;
      await refreshWatches();
      toast(id ? t("Watch saved") : t("Watch created"));
      if (andRun) {
        await api(`/api/watches/${saved.id}/run`, { method: "POST", query: { telegram: true } });
        toast(t("Run started"));
      }
      navigate(`#/explore?watch=${saved.id}`);
    } catch (e) {
      toast(e.message, "error");
    } finally { busy(btn, false); }
  }

  $("#wf").addEventListener("submit", e => { e.preventDefault(); save(false); });
  $("#save-run")?.addEventListener("click", () => save(true));
  $("#weekly-now")?.addEventListener("click", async e => {
    const btn = e.currentTarget;
    busy(btn, true);
    try { toast(t((await api(`/api/watches/${id}/weekly`, { method: "POST" })).message)); }
    catch (err) { toast(err.message, "error"); }
    busy(btn, false);
  });
  $("#test-tg")?.addEventListener("click", async e => {
    if (dirty) { toast(t("Save the watch first"), "error"); return; }
    const btn = e.currentTarget;
    busy(btn, true);
    try { const r = await api(`/api/watches/${id}/test-telegram`, { method: "POST" }); toast(t(r.message)); }
    catch (err) { toast(err.message, "error"); }
    finally { busy(btn, false); }
  });

  if (id) loadRuns(id);
}

async function loadRuns(id) {
  const box = $("#runs");
  try {
    const r = await api(`/api/watches/${id}/runs`, { query: { limit: 10 } });
    if (!r.runs.length) { box.innerHTML = `<p class="muted">${t("No runs yet.")}</p>`; return; }
    box.innerHTML = r.runs.map((run, i) => `<details ${i === 0 && run.status === "error" ? "open" : ""} style="border-bottom:1px solid var(--border);padding:10px 0">
      <summary class="row" style="cursor:pointer;list-style:none">
        ${run.status === "ok" ? `<span class="badge success"><span class="dot"></span>OK</span>` : run.status === "running" ? `<span class="badge accent">${icon("loader", 12, "spin")}${t("Running")}</span>` : `<span class="badge danger"><span class="dot"></span>${t("Error")}</span>`}
        <span>${when(run.started_at)}</span><span class="faint small">${t("by {name}", { name: esc(run.triggered_by) })}</span>
        <span class="spacer"></span><span class="small muted">${run.found ? tn("{n} video", "{n} videos", run.found, fmt(run.found)) : ""}</span></summary>
      <pre class="log" style="margin-top:10px">${esc(run.log)}</pre></details>`).join("");
  } catch (e) { box.innerHTML = `<p class="muted">${esc(e.message)}</p>`; }
}
