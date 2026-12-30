// Format radar (with the China <-> West gaps) and results of the artist.
import { api } from "../api.js";
import { can, navigate, state } from "../app.js";
import { locale, t, tn } from "../i18n.js";
import { $, $$, ago, esc, fmt, FORMATS, icon, PLATFORMS, pfBadge, pfDot } from "../ui.js";
import { openVideo } from "./explore.js";

const pct = v => new Intl.NumberFormat(locale, { style: "percent", maximumFractionDigits: 0 }).format(v || 0);

function head(title, subtitle, watchId, route) {
  return `<div class="page-head"><div class="titles"><h1>${title}</h1><p class="muted">${subtitle}</p></div>
    <select class="select" id="x-watch" style="width:auto" aria-label="${t("Watch")}">
      ${state.watches.map(w => `<option value="${w.id}" ${w.id === watchId ? "selected" : ""}>${esc(w.name)}</option>`).join("")}</select></div>`;
}

const chartName = c => ({ douyin: t("Douyin sounds"), west_new: t("NetEase, new"), west_hot: t("NetEase, popular"), qq_west: "QQ Music", viral: t("NetEase, viral") })[c] || esc(c);

// 1 January 2024 was a Monday
const dayName = d => new Intl.DateTimeFormat(locale, { weekday: "long", timeZone: "UTC" }).format(new Date(Date.UTC(2024, 0, 1 + d)));
const zoneName = z => new Intl.DateTimeFormat(locale, { timeZone: z, timeZoneName: "longGeneric" }).formatToParts(new Date()).find(p => p.type === "timeZoneName")?.value || z;
const lengthName = ([from, to]) => !to ? t("over {n} s", { n: from }) : !from ? t("under {n} s", { n: to }) : t("{a} to {b} s", { a: from, b: to });
const slot = (s, name) => s ? `<strong>${esc(name(s.slot))}</strong><div class="small muted">${t("{rate} of {n} videos", { rate: pct(s.rate), n: s.count })}</div>`
  : `<span class="small muted">${t("No clear difference")}</span>`;

function pick(params) {
  const id = Number(params.get("watch")) || state.currentWatch;
  return state.watches.some(w => w.id === id) ? id : state.watches[0]?.id;
}

const none = view => { view.innerHTML = `<div class="page"><div class="card empty"><h2>${t("Create your first watch")}</h2>
  ${can("editor") ? `<a class="btn btn-primary" href="#/watches/new">${icon("plus")}${t("New watch")}</a>` : ""}</div></div>`; };

const thumbs = (ids, videos) => `<div class="row" style="gap:6px">${ids.map(id => videos[id]).filter(Boolean).map(v =>
  `<button class="xthumb pf-${esc(v.platform)}" data-v="${v.id}" title="${esc(v.artist)}">${v.thumbnail ? `<img src="${esc(v.thumbnail)}" alt="" loading="lazy" referrerpolicy="no-referrer" data-img>` : ""}</button>`).join("")}</div>`;

export async function renderRadar(view, params) {
  const id = pick(params);
  if (!id) return none(view);
  const [r, c] = await Promise.all([api(`/api/watches/${id}/radar`), api("/api/charts")]);
  const side = s => s === "cn" ? t("China") : t("West");
  const trend = f => f.trend === "up" ? `<span class="badge success">${icon("trend", 12)}${t("Rising")}</span>`
    : f.trend === "down" ? `<span class="badge">${t("Falling")}</span>` : `<span class="faint small">${t("Stable")}</span>`;
  const known = r.total ? r.classified / r.total : 0;
  view.innerHTML = `<div class="page">
    ${head(t("Format radar"), t("Which kinds of videos are rising, over the last 30 days."), id)}
    <section class="stack-sm"><h2>${t("Works on one side, still rare on the other")}</h2>
      ${r.gaps.length ? `<div class="wgrid">${r.gaps.map(g => `<div class="card card-pad stack-sm">
          <strong>${esc(FORMATS[g.format])}</strong>
          <p class="small muted">${t("{a} of the best videos in {from}, {b} in {to}.", { a: pct(g.share_from), b: pct(g.share_to), from: `<b>${side(g.from)}</b>`, to: `<b>${side(g.to)}</b>` })}</p>
          ${thumbs(g.examples, r.videos)}</div>`).join("")}</div>`
        : `<p class="muted card card-pad">${Math.min(r.west, r.china) < 10
            ? t("Not enough videos to compare: {west} in the West, {china} in China, at least 10 on each side are needed.", { west: r.west, china: r.china })
            : t("No clear gap at the moment.")}</p>`}</section>
    <section class="stack-sm"><h2>${t("Western songs rising in China")}</h2>
      ${c.songs.length ? `<div class="card table-wrap"><table class="table"><thead><tr><th>${t("Song")}</th><th>${t("Charts")}</th><th>${t("See the videos")}</th></tr></thead>
        <tbody>${c.songs.slice(0, 12).map(s => `<tr><td><strong>${esc(s.title)}</strong> ${s.new ? `<span class="badge success">${t("New")}</span>` : ""}<div class="small muted">${esc(s.artist)}</div></td>
          <td><div class="row wrap" style="gap:6px">${s.charts.map(x => `<span class="badge ${x.chart === "douyin" ? "accent" : ""}">${chartName(x.chart)} · ${x.rank}${x.change > 0 ? ` ▲${x.change}` : x.change < 0 ? ` ▼${-x.change}` : ""}</span>`).join("")}</div></td>
          <td class="nowrap"><a href="${esc(s.links.bilibili)}" target="_blank" rel="noopener noreferrer">Bilibili</a> · <a href="${esc(s.links.douyin)}" target="_blank" rel="noopener noreferrer">Douyin</a></td></tr>`).join("")}</tbody></table></div>
        <p class="hint">${t("From the public charts of QQ Music and NetEase, without Apify. Updated {date}.", { date: ago(c.updated_at) })}</p>`
        : `<p class="muted card card-pad">${t("The charts could not be read yet.")}</p>`}</section>
    <section class="stack-sm"><h2>${t("When to post, and how long")}</h2>
      ${r.timing.length ? `<div class="card table-wrap"><table class="table"><thead><tr><th>${t("Platform")}</th><th>${t("Best day")}</th><th>${t("Best time")}</th><th>${t("Best length")}</th><th class="num">${t("Videos")}</th></tr></thead>
        <tbody>${r.timing.map(p => `<tr><td>${pfBadge(p.platform)}</td>${p.total < 20 ? `<td colspan="3" class="small muted">${t("Not enough videos yet (at least 20)")}</td>`
          : `<td>${slot(p.day, dayName)}</td><td>${slot(p.hour, h => `${h}:00–${h + 3}:00`)}${p.hour ? `<div class="small faint">${esc(zoneName(p.zone))}</div>` : ""}</td><td>${slot(p.length, lengthName)}</td>`}
          <td class="num">${p.total}</td></tr>`).join("")}</tbody></table></div>
        <p class="hint">${t("Share of the videos doing better than the median of their platform, over 120 days. A tendency among the videos collected, not a guarantee.")}</p>`
        : `<p class="muted card card-pad">${t("Results will appear after the next run.")}</p>`}</section>
    <section class="stack-sm"><h2>${t("All formats")}</h2>
      ${r.formats.length ? `<div class="card table-wrap"><table class="table"><thead><tr>
        <th>${t("Format")}</th><th>${t("Trend")}</th><th class="num">${t("This week")}</th><th class="num">${t("Week before")}</th>
        <th class="num" title="${t("Share of these videos doing better than the median of their platform")}">${t("Success")}</th><th>${t("Best examples")}</th></tr></thead>
        <tbody>${r.formats.map(f => `<tr><td><a href="#/explore?watch=${id}&days=0&fmt=${f.format}"><strong>${esc(FORMATS[f.format])}</strong></a></td>
          <td>${trend(f)}</td><td class="num">${f.recent}</td><td class="num">${f.before}</td><td class="num">${pct(f.outperform)}</td>
          <td>${thumbs(f.examples, r.videos)}</td></tr>`).join("")}</tbody></table></div>`
        : `<p class="muted card card-pad">${t("Results will appear after the next run.")}</p>`}
      <p class="hint">${t("{n} of the videos recognised.", { n: pct(known) })} ${known < 0.7 ? t("Without AI, only keywords are used: add one in API keys & sources to recognise more.") : ""}</p></section>
  </div>`;
  $("#x-watch").onchange = e => navigate(`#/radar?watch=${e.target.value}`);
  $$("[data-v]", view).forEach(b => b.onclick = () => openVideo(r.videos[b.dataset.v], Object.values(r.videos)));
}

// The artist next to the followed ones, one platform at a time: views do not compare between platforms
function renderCompare(platforms, chosen) {
  const names = Object.keys(platforms).sort((a, b) => platforms[b].some(r => r.own) - platforms[a].some(r => r.own) || platforms[b].length - platforms[a].length);
  const p = chosen || names[0], rows = platforms[p] || [], me = rows.find(r => r.own);
  const rest = rows.filter(r => !r.own).map(r => r.per_week).sort((a, b) => a - b), n = v => new Intl.NumberFormat(locale, { maximumFractionDigits: 1 }).format(v);
  const growth = g => g ? `<div class="small" style="color:var(--${g.rate < 0 ? "danger" : "success"})">${t("{rate} in {n} days", { rate: new Intl.NumberFormat(locale, { style: "percent", maximumFractionDigits: 1, signDisplay: "exceptZero" }).format(g.rate), n: g.days })}</div>` : "";
  $("#compare").innerHTML = `<h2>${t("Next to similar artists")}</h2>
    ${rows.length ? `${names.length > 1 ? `<div class="chips">${names.map(k => `<button class="chip ${k === p ? "active" : ""}" data-p="${k}">${pfDot(k)}${PLATFORMS[k]?.label || esc(k)}</button>`).join("")}</div>` : ""}
      ${me && rest.length > 1 ? `<p>${t("Your artist posts {a} videos per week, the others {b}.", { a: `<strong>${n(me.per_week)}</strong>`, b: `<strong>${n(rest[Math.floor(rest.length / 2)])}</strong>` })}</p>` : ""}
      <div class="card table-wrap"><table class="table compact"><thead><tr><th>${t("Artist")}</th><th class="num">${t("Usual views")}</th><th class="num">${t("Videos per week")}</th><th>${t("Best format")}</th><th class="num">${t("Followers")}</th></tr></thead>
        <tbody>${rows.map(r => `<tr ${r.own ? `style="background:var(--accent-soft)"` : ""}><td>${r.own ? `<strong>★ ${t("My artist")}</strong>` : esc(r.artist)}</td><td class="num">${fmt(r.reach)}</td><td class="num">${n(r.per_week)}</td>
          <td>${r.format ? esc(FORMATS[r.format] || r.format) : "—"}</td><td class="num">${r.followers ? fmt(r.followers) : "—"}${growth(r.growth)}</td></tr>`).join("")}</tbody></table></div>
      <p class="hint">${t("The followed artists of the watch, over the last 4 weeks, among the videos collected. Some platforms do not give the followers.")}</p>`
      : `<p class="muted card card-pad">${t("Follow artists similar to yours in the watch to compare them here.")}</p>`}`;
  $$("[data-p]", $("#compare")).forEach(b => b.onclick = () => renderCompare(platforms, b.dataset.p));
}

export async function renderResults(view, params) {
  const id = pick(params);
  if (!id) return none(view);
  const [r, others] = await Promise.all([api(`/api/watches/${id}/results`), api(`/api/watches/${id}/compare`)]);
  const kpi = (label, g) => `<div class="card kpi"><span class="label">${label}</span>
    <span class="value">${g.median === null ? "—" : t("{n}× the usual", { n: fmt(g.median) })}</span><span class="sub">${tn("{n} video", "{n} videos", g.count)}</span></div>`;
  const enough = r.inspired.count >= 5 && r.others.count >= 5;
  view.innerHTML = `<div class="page">
    ${head(t("My artist"), t("Do the videos inspired by the board do better than the others?"), id)}
    ${!r.configured ? `<div class="card empty"><div class="icon">${icon("trend", 20)}</div><h2>${t("Which accounts does your artist have?")}</h2>
        <p class="muted">${t("Add them to the watch to follow their results.")}</p>
        ${can("editor") ? `<a class="btn btn-primary" href="#/watches/${id}">${t("Configure")}</a>` : ""}</div>`
      : `<div class="kpis">${kpi(t("Inspired by an idea"), r.inspired)}${kpi(t("Other videos"), r.others)}</div>
        ${enough ? "" : `<p class="hint">${t("With fewer than 5 videos on each side, this comparison is only a hint. In the board, add the link of the published video to each idea.")}</p>`}
        ${r.formats.length ? `<section class="stack-sm"><h2>${t("What works for your artist")}</h2>
          <div class="kpis">${r.formats.map(f => `<div class="card kpi"><span class="label">${esc(FORMATS[f.format] || f.format)}</span>
            <span class="value" ${f.ratio >= 1.5 ? `style="color:var(--hot)"` : ""}>${t("{n}× the usual", { n: fmt(f.ratio) })}</span><span class="sub">${tn("{n} video", "{n} videos", f.count)}</span></div>`).join("")}</div>
          <p class="hint">${t("The AI ideas and shooting plans take these results into account, and published ideas adjust the ranking of the trends.")}</p></section>` : ""}
        ${r.items.length ? `<div class="card table-wrap"><table class="table"><thead><tr><th>${t("Video")}</th><th>${t("Platform")}</th><th class="num">${t("Views")}</th>
          <th class="num">${t("Against the usual")}</th><th>${t("Idea")}</th><th>${t("Published")}</th></tr></thead>
          <tbody>${r.items.map(v => `<tr data-v="${v.id}" tabindex="0" style="cursor:pointer"><td style="max-width:360px"><div class="truncate">${esc(v.title)}</div></td><td>${pfBadge(v.platform)}</td>
            <td class="num">${v.views ? fmt(v.views) : "—"}</td><td class="num"><strong ${v.ratio >= 2 ? `style="color:var(--hot)"` : ""}>${fmt(v.ratio)}×</strong></td>
            <td class="small">${v.idea_title ? esc(v.idea_title) : "—"}</td><td class="small muted nowrap">${v.published_at ? ago(v.published_at) : "—"}</td></tr>`).join("")}</tbody></table></div>`
          : `<p class="muted card card-pad">${t("Results will appear after the next run.")}</p>`}`}
    <section class="stack-sm" id="compare"></section>
  </div>`;
  renderCompare(others);
  $("#x-watch").onchange = e => navigate(`#/results?watch=${e.target.value}`);
  $$("tr[data-v]", view).forEach(tr => {
    tr.onclick = () => openVideo(r.items.find(v => v.id === Number(tr.dataset.v)), r.items);
    tr.onkeydown = e => { if (e.key === "Enter") tr.click(); };
  });
}
