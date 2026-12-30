import { api, setToken } from "../api.js";
import { languageOptions, setLanguage, t } from "../i18n.js";
import { reloadMe, state } from "../app.js";
import { $, avatarColor, busy, esc, initials, ROLES, toast } from "../ui.js";

export async function renderAccount(view) {
  const me = state.me;
  view.innerHTML = `
  <div class="page page-narrow">
    <div class="page-head"><div class="titles"><h1>${t("My account")}</h1></div></div>

    <div class="card card-body row" style="gap:14px">
      <span class="avatar" style="width:48px;height:48px;font-size:16px;background:${avatarColor(me.username)}">${esc(initials(me.display_name))}</span>
      <div><h2>${esc(me.display_name)}</h2><p class="muted small">@${esc(me.username)} · ${esc(ROLES[me.role]?.label)} — ${esc(ROLES[me.role]?.desc)}</p></div>
    </div>

    ${me.default_password ? `<div class="callout"><strong>${t("Default password")}</strong>&nbsp;— ${t("change it below: it is public, anyone can sign in with it.")}</div>` : ""}

    <form class="card card-body stack" id="profile">
      <h3>${t("Profile")}</h3>
      <div class="grid-2">
        <div class="field"><label for="a-name">${t("Display name")}</label><input class="input" id="a-name" value="${esc(me.display_name)}"></div>
        <div class="field"><label for="a-user">${t("Sign-in username")}</label><input class="input" id="a-user" value="${esc(me.username)}" autocomplete="username"></div>
      </div>
      <div><button class="btn btn-primary" type="submit">${t("Save")}</button></div>
    </form>

    <div class="card card-body stack">
      <h3>${t("Language")}</h3>
      <div class="field"><label for="a-lang">${t("Interface language")}</label>
        <select class="select" id="a-lang" style="max-width:260px">${languageOptions()}</select>
        <span class="hint">${t("Saved in this browser. The language of recaps and ideas is set in each watch.")}</span></div>
    </div>

    <form class="card card-body stack" id="pwd">
      <h3>${t("Password")}</h3>
      <div class="grid-2">
        <div class="field"><label for="a-cur">${t("Current password")}</label><input class="input" id="a-cur" type="password" autocomplete="current-password" required></div>
        <div class="field"><label for="a-new">${t("New password")}</label><input class="input" id="a-new" type="password" autocomplete="new-password" minlength="8" required>
          <span class="hint">${t("8 characters minimum. Your other sessions will be signed out.")}</span></div>
      </div>
      <div><button class="btn btn-primary" type="submit">${t("Change password")}</button></div>
    </form>
  </div>`;

  $("#a-lang").onchange = e => setLanguage(e.target.value);

  $("#profile").onsubmit = async e => {
    e.preventDefault();
    const btn = e.target.querySelector("button");
    busy(btn, true);
    try {
      await api("/api/me", { method: "PATCH", body: { display_name: $("#a-name").value, username: $("#a-user").value.trim() } });
      await reloadMe();
      toast(t("Profile saved"));
      renderAccount(view);
    } catch (err) { toast(err.message, "error"); busy(btn, false); }
  };

  $("#pwd").onsubmit = async e => {
    e.preventDefault();
    const btn = e.target.querySelector("button");
    busy(btn, true);
    try {
      const r = await api("/api/me", { method: "PATCH", body: { current_password: $("#a-cur").value, new_password: $("#a-new").value } });
      if (r.access_token) setToken(r.access_token);
      await reloadMe();
      toast(t("Password changed"));
      renderAccount(view);
    } catch (err) { toast(err.message, "error"); busy(btn, false); }
  };
}
