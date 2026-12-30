// Production board: idea -> to shoot -> shot -> published.
import { api } from "../api.js";
import { can, navigate, state } from "../app.js";
import { t } from "../i18n.js";
import { $, $$, ago, busy, confirmDialog, esc, icon, openModal, pfDot, toast } from "../ui.js";

const columns = () => [["idea", t("Ideas")], ["to_shoot", t("To shoot")], ["shot", t("Shot")], ["published", t("Published")]];

export async function renderBoard(view, params) {
  const watchId = Number(params.get("watch")) || null;
  const [ideas, team] = await Promise.all([
    api("/api/ideas", { query: { watch_id: watchId || "" } }),
    can("editor") ? api("/api/team") : [],
  ]);
  const reload = () => renderBoard(view, params);
  view.innerHTML = `
  <div class="page">
    <div class="page-head">
      <div class="titles"><h1>${t("Production board")}</h1>
        <p class="muted">${t("From the inspiration to the published video.")}</p></div>
      <div class="row wrap">
        <select class="select" id="b-watch" aria-label="${t("Watch")}"><option value="">${t("All watches")}</option>
          ${state.watches.map(w => `<option value="${w.id}" ${w.id === watchId ? "selected" : ""}>${esc(w.name)}</option>`).join("")}</select>
        ${can("editor") && state.watches.length ? `<button class="btn btn-primary" id="b-new">${icon("plus")}${t("New idea")}</button>` : ""}
      </div>
    </div>
    <div class="board">${columns().map(([k, label]) => {
      const mine = ideas.filter(i => i.status === k);
      return `<section class="bcol" data-status="${k}"><h3>${label} <span class="faint">${mine.length}</span></h3>
        ${mine.map(card).join("") || `<p class="hint">${k === "idea" ? t("Open a video and choose Add to the board.") : "—"}</p>`}</section>`;
    }).join("")}</div>
  </div>`;

  $("#b-watch").onchange = e => navigate("#/board" + (e.target.value ? `?watch=${e.target.value}` : ""));
  $("#b-new")?.addEventListener("click", () => newIdea(watchId || state.currentWatch || state.watches[0].id, reload));
  $$(".bcard").forEach(el => {
    const idea = ideas.find(i => i.id === Number(el.dataset.id));
    el.onclick = () => openIdea(idea, team, reload);
    el.onkeydown = e => { if (e.key === "Enter") el.click(); };
    el.ondragstart = e => e.dataTransfer.setData("text/plain", el.dataset.id);
  });
  if (can("editor")) $$(".bcol").forEach(col => {
    col.ondragover = e => { e.preventDefault(); col.classList.add("over"); };
    col.ondragleave = () => col.classList.remove("over");
    col.ondrop = async e => {
      e.preventDefault();
      const idea = ideas.find(i => i.id === Number(e.dataTransfer.getData("text/plain")));
      col.classList.remove("over");
      if (!idea || idea.status === col.dataset.status) return;
      try { await api(`/api/ideas/${idea.id}`, { method: "PATCH", body: { status: col.dataset.status } }); reload(); }
      catch (err) { toast(err.message, "error"); }
    };
  });
}

function card(i) {
  return `<article class="bcard" data-id="${i.id}" tabindex="0" ${can("editor") ? 'draggable="true"' : ""}>
    ${i.video?.thumbnail ? `<img src="${esc(i.video.thumbnail)}" alt="" loading="lazy" referrerpolicy="no-referrer" data-img>` : ""}
    <div><strong>${esc(i.title)}</strong>
      <div class="small muted row wrap" style="gap:6px">${i.video ? pfDot(i.video.platform) : ""}${i.assignee ? `<span>${esc(i.assignee)}</span>` : ""}
        ${i.plan ? `<span class="badge accent">${t("Plan ready")}</span>` : ""}<span>${ago(i.updated_at)}</span></div></div>
  </article>`;
}

function newIdea(watchId, done) {
  openModal({
    title: t("New idea"),
    body: `<div class="field"><label for="i-watch">${t("Watch")}</label><select class="select" id="i-watch">
        ${state.watches.map(w => `<option value="${w.id}" ${w.id === watchId ? "selected" : ""}>${esc(w.name)}</option>`).join("")}</select></div>
      <div class="field"><label for="i-title">${t("Title")}</label><input class="input" id="i-title" maxlength="200"></div>
      <div class="field"><label for="i-notes">${t("Notes")}</label><textarea class="textarea" id="i-notes" rows="4"></textarea></div>`,
    foot: `<button class="btn" data-close>${t("Cancel")}</button><button class="btn btn-primary" id="i-ok">${t("Create")}</button>`,
    onMount: (m, close) => {
      m.querySelector("#i-ok").onclick = async e => {
        busy(e.currentTarget, true);
        try {
          await api("/api/ideas", { method: "POST", body: {
            watch_id: Number(m.querySelector("#i-watch").value), title: m.querySelector("#i-title").value, notes: m.querySelector("#i-notes").value } });
          close(); done();
        } catch (err) { toast(err.message, "error"); busy(m.querySelector("#i-ok"), false); }
      };
    },
  });
}

function openIdea(i, team, done) {
  const ro = can("editor") ? "" : "disabled";
  openModal({
    title: i.title,
    cls: "modal-wide",
    body: `
      <div class="grid-2">
        <div class="field"><label for="i-status">${t("Status")}</label><select class="select" id="i-status" ${ro}>
          ${columns().map(([k, l]) => `<option value="${k}" ${k === i.status ? "selected" : ""}>${l}</option>`).join("")}</select></div>
        <div class="field"><label for="i-who">${t("Assigned to")}</label><select class="select" id="i-who" ${ro}><option value="">—</option>
          ${(team.length ? team : i.assignee ? [{ id: i.assignee_id, name: i.assignee }] : []).map(u => `<option value="${u.id}" ${u.id === i.assignee_id ? "selected" : ""}>${esc(u.name)}</option>`).join("")}</select></div>
      </div>
      <div class="field"><label for="i-title">${t("Title")}</label><input class="input" id="i-title" maxlength="200" value="${esc(i.title)}" ${ro}></div>
      ${i.video ? `<p class="small">${pfDot(i.video.platform)} ${t("Inspired by {name}", { name: `<a href="${esc(i.video.url)}" target="_blank" rel="noopener noreferrer">${esc(i.video.artist)}</a>` })}</p>` : ""}
      <div class="field"><label for="i-notes">${t("Notes")}</label><textarea class="textarea" id="i-notes" rows="3" ${ro}>${esc(i.notes)}</textarea></div>
      <div class="field"><div class="row"><label for="i-plan">${t("Shooting plan")}</label><span class="spacer"></span>
        ${ro ? "" : `<button class="btn btn-sm" id="i-ai">${icon("sparkles", 14)}${i.plan ? t("Rewrite with AI") : t("Write with AI")}</button>`}</div>
        <textarea class="textarea" id="i-plan" rows="${i.plan ? 14 : 3}" ${ro}>${esc(i.plan)}</textarea></div>
      <div class="field"><label for="i-url">${t("Link of the published video")}</label>
        <input class="input" id="i-url" type="url" value="${esc(i.result_url)}" placeholder="https://" ${ro}>
        <span class="hint">${t("Links the idea to its result in My artist.")}</span></div>`,
    foot: ro ? "" : `<button class="btn btn-danger" id="i-del">${t("Delete")}</button><span class="spacer"></span>
      <button class="btn" data-close>${t("Cancel")}</button><button class="btn btn-primary" id="i-save">${t("Save")}</button>`,
    onMount: (m, close) => {
      if (ro) return;
      const q = s => m.querySelector(s);
      const save = () => api(`/api/ideas/${i.id}`, { method: "PATCH", body: {
        status: q("#i-status").value, assignee_id: Number(q("#i-who").value) || null, title: q("#i-title").value,
        notes: q("#i-notes").value, plan: q("#i-plan").value, result_url: q("#i-url").value } });
      q("#i-save").onclick = async () => {
        busy(q("#i-save"), true);
        try { await save(); close(); toast(t("Idea saved")); done(); }
        catch (e) { toast(e.message, "error"); busy(q("#i-save"), false); }
      };
      q("#i-ai").onclick = async () => {
        busy(q("#i-ai"), true, t("Writing…"));
        try {
          await save();  // the AI reads the saved title and notes
          const r = await api(`/api/ideas/${i.id}/plan`, { method: "POST" });
          if (m.isConnected) { q("#i-plan").value = r.plan; q("#i-plan").rows = 14; }
          i.plan = r.plan;
        } catch (e) { toast(e.message, "error"); }
        busy(q("#i-ai"), false);
      };
      q("#i-del").onclick = async () => {
        if (!await confirmDialog({ title: t("Delete this idea?"), message: esc(i.title), confirm: t("Delete"), danger: true })) return;
        try { await api(`/api/ideas/${i.id}`, { method: "DELETE" }); close(); done(); } catch (e) { toast(e.message, "error"); }
      };
    },
  });
}

export async function addToBoard(video) {
  try {
    await api("/api/ideas", { method: "POST", body: { video_id: video.id } });
    toast(t("Added to the board"));
  } catch (e) { toast(e.message, "error"); }
}

