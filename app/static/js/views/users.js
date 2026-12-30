import { api } from "../api.js";
import { t, tn } from "../i18n.js";
import { reloadMe, state } from "../app.js";
import { $, ago, avatarColor, busy, confirmDialog, esc, icon, initials, openMenu, openModal, ROLES, toast } from "../ui.js";

export async function renderUsers(view) {
  const users = await api("/api/users");
  view.innerHTML = `
  <div class="page">
    <div class="page-head">
      <div class="titles"><h1>${t("Users")}</h1>
        <p class="muted">${tn("{n} account", "{n} accounts", users.length)} · ${t("Favorites are personal, watches are shared.")}</p></div>
      <button class="btn btn-primary" id="add">${icon("plus")}${t("Add a user")}</button>
    </div>
    <div class="card table-wrap"><table class="table">
      <thead><tr><th>${t("User")}</th><th>${t("Role")}</th><th>${t("Status")}</th><th>${t("Last sign-in")}</th><th>${t("Created")}</th><th></th></tr></thead>
      <tbody>${users.map(u => `<tr>
        <td><div class="row"><span class="avatar" style="background:${avatarColor(u.username)}">${esc(initials(u.display_name))}</span>
          <div><div style="font-weight:600">${esc(u.display_name)}${u.id === state.me.id ? ` <span class="badge accent">${t("you")}</span>` : ""}</div>
          <div class="faint small">@${esc(u.username)}</div></div></div></td>
        <td><span class="badge ${u.role === "admin" ? "accent" : ""}">${esc(ROLES[u.role]?.label || u.role)}</span></td>
        <td>${u.is_active ? `<span class="badge success"><span class="dot"></span>${t("Active")}</span>` : `<span class="badge"><span class="dot"></span>${t("Disabled")}</span>`}</td>
        <td class="muted small">${u.last_login_at ? ago(u.last_login_at) : t("Never")}</td>
        <td class="muted small">${ago(u.created_at)}</td>
        <td style="text-align:right"><button class="btn btn-ghost btn-sm btn-icon" data-more="${u.id}" aria-label="${t("Actions")}">${icon("more")}</button></td>
      </tr>`).join("")}</tbody></table></div>
    <div class="card card-body">
      <h3 style="margin-bottom:10px">${t("Roles")}</h3>
      <div class="grid-3">${Object.entries(ROLES).map(([, r]) => `<div><strong>${r.label}</strong><p class="muted small">${r.desc}</p></div>`).join("")}</div>
    </div>
  </div>`;

  const rerender = () => renderUsers(view);
  $("#add").onclick = () => userForm(null, rerender);
  view.querySelector("tbody").onclick = e => {
    const b = e.target.closest("[data-more]");
    if (!b) return;
    const u = users.find(x => x.id === Number(b.dataset.more));
    const me = u.id === state.me.id;
    openMenu(b, [
      { label: t("Edit"), icon: "edit", onClick: () => userForm(u, rerender) },
      { label: t("Reset password"), icon: "key", onClick: () => resetPassword(u) },
      ...(me ? [] : [
        { label: u.is_active ? t("Disable") : t("Enable"), icon: u.is_active ? "x" : "check", onClick: () => setActive(u, !u.is_active, rerender) },
        "-",
        { label: t("Delete"), icon: "trash", danger: true, onClick: () => removeUser(u, rerender) },
      ]),
    ]);
  };
}

function roleOptions(current) {
  return Object.entries(ROLES).map(([k, r]) => `<option value="${k}" ${k === current ? "selected" : ""}>${r.label} — ${r.desc}</option>`).join("");
}

function userForm(u, done) {
  const isNew = !u;
  openModal({
    title: isNew ? t("Add a user") : t("Edit {name}", { name: u.display_name }),
    body: `
      <div class="field"><label for="uf-name">${t("Display name")}</label><input class="input" id="uf-name" value="${esc(u?.display_name || "")}" placeholder="${t("First Last")}"></div>
      <div class="field"><label for="uf-user">${t("Sign-in username")}</label><input class="input" id="uf-user" value="${esc(u?.username || "")}" autocomplete="off" placeholder="first.last"></div>
      <div class="field"><label for="uf-role">${t("Role")}</label><select class="select" id="uf-role">${roleOptions(u?.role || "viewer")}</select></div>
      ${isNew ? `<div class="field"><label for="uf-pass">${t("Initial password")}</label>
        <div class="row"><input class="input" id="uf-pass" type="text" autocomplete="new-password" minlength="8">
        <button type="button" class="btn" id="uf-gen" title="${t("Generate")}">${icon("refresh")}</button></div>
        <span class="hint">${t("8 characters minimum. Send it to the person, they can change it under My account.")}</span></div>` : ""}`,
    foot: `<button class="btn" data-close>${t("Cancel")}</button><button class="btn btn-primary" id="uf-save">${isNew ? t("Create") : t("Save")}</button>`,
    onMount: (m, close) => {
      const gen = () => { m.querySelector("#uf-pass").value = randomPassword(); };
      if (isNew) { gen(); m.querySelector("#uf-gen").onclick = gen; }
      m.querySelector("#uf-save").onclick = async e => {
        const body = {
          display_name: m.querySelector("#uf-name").value.trim(),
          username: m.querySelector("#uf-user").value.trim(),
          role: m.querySelector("#uf-role").value,
        };
        if (isNew) body.password = m.querySelector("#uf-pass").value;
        busy(e.currentTarget, true);
        try {
          await api(isNew ? "/api/users" : `/api/users/${u.id}`, { method: isNew ? "POST" : "PATCH", body });
          close();
          toast(isNew ? t("User created") : t("User updated"));
          if (u?.id === state.me.id) await reloadMe();
          done();
        } catch (err) { toast(err.message, "error"); busy(e.currentTarget, false); }
      };
    },
  });
}

function resetPassword(u) {
  openModal({
    title: t("New password for {name}", { name: u.display_name }),
    body: `<div class="field"><label for="rp">${t("Password")}</label>
      <div class="row"><input class="input" id="rp" type="text" autocomplete="new-password" value="${randomPassword()}">
      <button type="button" class="btn" id="rp-gen" title="${t("Generate")}">${icon("refresh")}</button></div>
      <span class="hint">${t("Their open sessions will be signed out.")}</span></div>`,
    foot: `<button class="btn" data-close>${t("Cancel")}</button><button class="btn btn-primary" id="rp-save">${t("Save")}</button>`,
    onMount: (m, close) => {
      m.querySelector("#rp-gen").onclick = () => { m.querySelector("#rp").value = randomPassword(); };
      m.querySelector("#rp-save").onclick = async () => {
        try {
          await api(`/api/users/${u.id}`, { method: "PATCH", body: { password: m.querySelector("#rp").value } });
          close(); toast(t("Password changed"));
        } catch (err) { toast(err.message, "error"); }
      };
    },
  });
}

async function setActive(u, active, done) {
  try {
    await api(`/api/users/${u.id}`, { method: "PATCH", body: { is_active: active } });
    toast(active ? t("Account enabled") : t("Account disabled"));
    done();
  } catch (e) { toast(e.message, "error"); }
}

async function removeUser(u, done) {
  const ok = await confirmDialog({
    title: t("Delete this user?"),
    message: t("The account of {name} and their favorites will be deleted. Their watches will be transferred to you.", { name: `<strong>${esc(u.display_name)}</strong>` }),
    confirm: t("Delete"), danger: true,
  });
  if (!ok) return;
  try { await api(`/api/users/${u.id}`, { method: "DELETE" }); toast(t("User deleted")); done(); }
  catch (e) { toast(e.message, "error"); }
}

function randomPassword() {
  const chars = "abcdefghjkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789";
  const a = new Uint32Array(12);
  crypto.getRandomValues(a);
  return [...a].map(n => chars[n % chars.length]).join("");
}
