import { api } from "../api.js";
import { locale, t, tn } from "../i18n.js";
import { state } from "../app.js";
import { $, $$, ago, busy, esc, fmt, icon, PLATFORMS, pfDot, toast } from "../ui.js";

const PROVIDERS = {
  anthropic: { label: "Claude (Anthropic)" },
  chatgpt: { label: "ChatGPT (Plus, Pro…)" },
  ollama: { label: "Ollama", url: "http://host.docker.internal:11434/v1", local: true },
  openai: { label: "OpenAI", url: "https://api.openai.com/v1" },
  gemini: { label: "Gemini (Google)", url: "https://generativelanguage.googleapis.com/v1beta/openai", model: "gemini-3.8-flash", backup: "gemini-3.5-flash-lite" },
  mistral: { label: "Mistral", url: "https://api.mistral.ai/v1" },
  deepseek: { label: "DeepSeek", url: "https://api.deepseek.com/v1" },
  muse: { label: "Muse (Meta)", url: "https://api.meta.ai/v1", model: "muse-spark-1.3" },
  openrouter: { label: "OpenRouter", url: "https://openrouter.ai/api/v1" },
};
const providerOf = s => s.ai_provider !== "openai" ? s.ai_provider
  : Object.keys(PROVIDERS).find(k => PROVIDERS[k].url === s.ai_base_url) || "custom";

// {link} is replaced by the link to the service
const link = (url, label) => `<a href="${url}" target="_blank" rel="noopener noreferrer">${label}</a>`;

const apiKeys = () => [
  {
    k: "youtube_api_key", label: t("YouTube Data API v3 key"), ph: "AIzaSy…", free: true,
    unlocks: ["youtube"],
    help: t("Free. {link} → enable YouTube Data API v3 → Credentials → Create an API key. Quota: 10,000 units per day (one watch ≈ 1,100).", { link: link("https://console.cloud.google.com/apis/library/youtube.googleapis.com", "Google Cloud") }),
  },
  {
    k: "apify_token", label: t("Apify token"), ph: "apify_api_…",
    unlocks: ["instagram", "douyin", "xiaohongshu", "tiktok"],
    help: t("Optional. Needed for Douyin, Xiaohongshu, and TikTok and Instagram hashtags, which block direct access. Pay as you go (~$5 per 1,000 videos), with a free credit every month. {link} → Settings → API & Integrations.", { link: link("https://console.apify.com/settings/integrations", "console.apify.com") }),
  },
  {
    k: "telegram_bot_token", label: t("Telegram bot token"), ph: "123456789:ABC…", free: true,
    help: t("One bot for the whole team; each watch chooses its chat. Create it with {link} → /newbot.", { link: link("https://t.me/BotFather", "@BotFather") }),
  },
];

const TASKS = () => ({
  ideas: t("Video ideas"), plan: t("Shooting plans"), formats: t("Formats"), analysis: t("Why it works"), question: t("Questions on Telegram"), test: t("Tests"),
});

function usageHtml(months) {
  if (!months.length) return "";
  const usd = n => new Intl.NumberFormat(locale, { style: "currency", currency: "USD", maximumFractionDigits: n && n < 0.1 ? 3 : 2 }).format(n);
  const cost = g => !g.cost && g.provider === "chatgpt" ? t("Included") : !g.cost && g.provider === "local" ? t("Free") : g.cost === null ? "—" : usd(g.cost);
  const name = m => new Intl.DateTimeFormat(locale, { month: "long", year: "numeric", timeZone: "UTC" }).format(new Date(`${m}-01T00:00:00Z`));
  const [now, ...before] = months, tasks = TASKS();
  const rows = (list, label) => list.map(g => `<tr><td>${esc(label(g.name))}</td><td class="num">${fmt(g.requests)}</td><td class="num">${g.tokens ? fmt(g.tokens) : "—"}</td><td class="num">${cost(g)}</td></tr>`).join("");
  return `<details><summary class="small"><strong>${t("AI use")}</strong> · ${esc(name(now.month))} · ${tn("{n} request", "{n} requests", now.requests)}${now.cost ? ` · ≈ ${usd(now.cost)}` : ""}</summary>
    <div class="stack" style="gap:12px;margin-top:12px">
      <div class="table-wrap"><table class="table compact"><thead><tr><th>${t("Model")}</th><th class="num">${t("Requests")}</th><th class="num">${t("Tokens")}</th><th class="num">${t("Cost")}</th></tr></thead>
        <tbody>${rows(now.models, n => n)}</tbody></table></div>
      <div class="table-wrap"><table class="table compact"><thead><tr><th>${t("Used for")}</th><th class="num">${t("Requests")}</th><th class="num">${t("Tokens")}</th><th class="num">${t("Cost")}</th></tr></thead>
        <tbody>${rows(now.tasks, n => tasks[n] || t("Other"))}</tbody></table></div>
      ${before.length ? `<p class="small muted">${before.map(m => `${esc(name(m.month))}: ${tn("{n} request", "{n} requests", m.requests)}, ≈ ${usd(m.cost)}`).join(" · ")}</p>` : ""}
      <p class="hint">${t("Estimate at the public prices. On a free plan, such as Gemini's, you pay nothing.")} ${now.partial ? t("The price of some models is unknown.") : ""}</p></div></details>`;
}

export async function renderSettings(view) {
  const [s, platforms] = await Promise.all([api("/api/settings"), api("/api/platforms")]);
  state.platforms = platforms;

  view.innerHTML = `
  <div class="page page-narrow">
    <div class="page-head"><div class="titles"><h1>${t("API keys & sources")}</h1>
      <p class="muted">${t("Shared by every watch. Only admins can manage them; they are never shown in full.")}</p></div></div>

    <div class="card card-body">
      <h3 style="margin-bottom:12px">${t("Platform status")}</h3>
      <div class="pf-grid">${Object.entries(PLATFORMS).map(([k, p]) => {
        const a = platforms[k];
        return `<div class="row" style="align-items:flex-start">${pfDot(k)}<div><strong>${p.label}</strong>
          <div class="small" style="color:${a.ok ? "var(--success)" : "var(--warning)"}">${a.ok ? "✓ " : ""}${esc(t(a.note))}</div></div></div>`;
      }).join("")}</div>
    </div>

    ${apiKeys().map(key => `<div class="card card-body stack" id="key-${key.k}" style="gap:12px">
      <div class="row"><h3>${key.label}</h3>
        ${s[key.k].set ? `<span class="badge success"><span class="dot"></span>${t("Configured")} ${esc(s[key.k].hint)}</span>` : `<span class="badge warning"><span class="dot"></span>${t("Not configured")}</span>`}
        ${key.free ? `<span class="badge">${t("Free")}</span>` : ""}</div>
      <p class="muted small">${key.help}</p>
      <div class="row">
        <input class="input" type="password" data-key="${key.k}" placeholder="${s[key.k].set ? t("Paste a new value to replace it") : key.ph}" autocomplete="new-password" spellcheck="false">
        <button class="btn" data-save="${key.k}">${t("Save")}</button>
        ${s[key.k].set ? `<button class="btn btn-ghost btn-danger" data-clear="${key.k}">${t("Remove")}</button>` : ""}
      </div>
      ${key.k === "telegram_bot_token" ? `<label class="switch"><input type="checkbox" id="tg-inbox" ${s.telegram_inbox ? "checked" : ""}><span class="track"></span>${t("Read the messages sent to the bot: video links and questions (turn off if another program reads this bot)")}</label>
        <div class="field"><label for="tg-questions">${t("Questions answered by the AI on Telegram, per day")}</label>
          <div class="row"><input class="input" type="number" id="tg-questions" min="0" max="1000" value="${s.questions_per_day}" style="max-width:120px"><button class="btn" id="tg-questions-save">${t("Save")}</button></div>
          <span class="hint">${t("0 = no questions. Each one uses your AI. Only the members of a watch's Telegram group can ask.")}</span></div>` : ""}
    </div>`).join("")}

    <div class="card card-body stack" style="gap:12px">
      <h3>${t("Apify budget")}</h3>
      <div class="grid-2">
        <div class="field"><label for="mlimit">${t("Results per month")}</label>
          <input class="input" type="number" id="mlimit" min="0" value="${s.apify_monthly_limit}"><span class="hint">${t("0 = no limit")}</span></div>
        <div class="field"><label for="perq">${t("Max videos per keyword and per platform")}</label>
          <input class="input" type="number" id="perq" min="5" max="200" value="${s.apify_max_per_query}"></div></div>
      <p class="hint">${t("{n} results used this month. The budget is spread over the days, and the keywords take turns.", { n: fmt(s.apify_used) })} <span id="cost"></span></p>
      <div><button class="btn" id="perq-save">${t("Save")}</button></div>
    </div>

    <div class="card card-body stack" style="gap:12px">
      <div class="row"><h3>${t("Instagram official API")}</h3>
        ${s.instagram_token.set && s.instagram_user_id ? `<span class="badge success"><span class="dot"></span>${t("Configured")}</span>` : `<span class="badge">${t("Optional")}</span>`}<span class="badge">${t("Free")}</span></div>
      <p class="muted small">${t("Reads the Reels, views and followers of the followed artists without Apify. You need an Instagram professional account linked to a Facebook Page, and a token with instagram_basic, instagram_manage_insights and pages_read_engagement. {link}", { link: link("https://developers.facebook.com/docs/instagram-platform/instagram-api-with-facebook-login/business-discovery", t("Guide")) })}</p>
      <div class="grid-2">
        <div class="field"><label for="ig-id">${t("Your Instagram account ID (number)")}</label><input class="input" id="ig-id" inputmode="numeric" value="${esc(s.instagram_user_id)}" placeholder="17841400000000000"></div>
        <div class="field"><label for="ig-token">${t("Access token")}</label><input class="input" type="password" id="ig-token" autocomplete="new-password" placeholder="${s.instagram_token.set ? t("Paste a new value to replace it") : "EAAB…"}"></div></div>
      <div class="row"><button class="btn" id="ig-save">${t("Save")}</button>${s.instagram_token.set ? `<button class="btn btn-ghost btn-danger" data-clear="instagram_token">${t("Remove")}</button>` : ""}</div>
    </div>

    <div class="card card-body stack" style="gap:12px" id="ai-card">
      <div class="row"><h3>${t("AI")}</h3>${s.ai_ready ? `<span class="badge success"><span class="dot"></span>${t("Configured")}</span>` : `<span class="badge">${t("Optional")}</span>`}</div>
      <p class="muted small">${t("Writes the video ideas and the shooting plans, and recognises more formats. With Ollama, everything stays on your server and is free.")}</p>
      <div class="grid-2">
        <div class="field"><label for="ai-prov">${t("Provider")}</label><select class="select" id="ai-prov">
          ${Object.entries(PROVIDERS).map(([k, p]) => `<option value="${k}">${p.label}</option>`).join("")}<option value="custom">${t("Other (OpenAI-compatible)")}</option></select></div>
        <div class="field" data-key-field><label for="ai-key">${t("API key")}</label><input class="input" type="password" id="ai-key" autocomplete="new-password"></div>
        <div class="field" data-compat><label for="ai-url">${t("Server address")}</label><input class="input" id="ai-url" type="url" value="${esc(s.ai_base_url)}"></div>
        <div class="field"><label for="ai-model">${t("Model")}</label><input class="input" id="ai-model" value="${esc(s.ai_model)}"><select class="select" id="ai-pick" aria-label="${t("Model")}" hidden></select></div>
        <div class="field" data-compat><label for="ai-backup">${t("Backup model (optional)")}</label><input class="input" id="ai-backup" value="${esc(s.ai_backup_model)}"><select class="select" id="ai-backup-pick" aria-label="${t("Backup model (optional)")}" hidden></select>
          <span class="hint">${t("Answers when the first model is overloaded or has reached its limit. Same provider, same key.")}</span></div></div>
      <div class="stack" style="gap:12px" id="gpt" hidden>
        <p class="muted small">${t("Uses your ChatGPT plan, without an API key, also during the automatic runs. OpenAI only allows it for yourself: the other users of Trend Tracker cannot use it.")}</p>
        ${s.chatgpt.connected ? `<div class="row wrap"><span class="badge success"><span class="dot"></span>${t("Using ChatGPT plan")}</span><span class="small">${esc(s.chatgpt.email)}</span>
          ${link("https://chatgpt.com/settings/usage", t("Manage usage"))}<button class="btn btn-ghost btn-danger" id="gpt-off">${t("Disconnect")}</button></div>` : `
        <div class="row wrap" id="gpt-start"><button class="btn btn-primary" data-gpt="same">${t("Continue with ChatGPT")}</button>
          ${s.chatgpt.known ? `<button class="btn btn-ghost" data-gpt="other">${t("Use another account")}</button>` : ""}</div>
        <div class="stack" style="gap:12px" id="gpt-steps" hidden>
          <p><strong>1.</strong> <a class="btn" id="gpt-link" target="_blank" rel="noopener noreferrer">${icon("external")} ${t("Open the ChatGPT sign-in page")}</a></p>
          <p class="small"><strong>2.</strong> ${t("Sign in and accept. The browser then shows a page that does not open (127.0.0.1): this is normal.")}</p>
          <div class="field"><label for="gpt-address"><strong>3.</strong> ${t("Copy the whole address of that page and paste it here")}</label>
            <input class="input" id="gpt-address" type="password" autocomplete="new-password" spellcheck="false" placeholder="http://127.0.0.1:51455/auth/callback?code=…"></div>
          <div><button class="btn btn-primary" id="gpt-finish">${t("Connect")}</button></div>
        </div>`}
      </div>
      <p class="hint" id="ai-hint"></p>
      <div class="row wrap" id="ai-actions"><button class="btn btn-primary" id="ai-save">${t("Save and test")}</button><button class="btn" id="ai-list" data-compat>${t("List the models")}</button></div>
      <div id="ai-usage"></div>
    </div>

    <div class="card card-body stack" style="gap:12px">
      <h3>${t("Backups")}</h3>
      ${s.backup_supported ? `<p class="muted small">${t("Every night, in the backups folder next to the database. The last 7 are kept. They contain your keys: protect them.")}</p>
        <p class="small">${s.backups.length ? t("Last backup: {date}", { date: ago(s.backups[0].at) }) : t("No backup yet")}</p>
        <div><button class="btn" id="backup">${t("Back up now")}</button></div>` : `<p class="muted small">${t("Use your PostgreSQL server's own backups")}</p>`}
    </div>
  </div>`;

  const cost = () => {
    const n = Number($("#mlimit").value);
    $("#cost").textContent = n ? t("At most about ${cost} per month.", { cost: (n * 0.005).toFixed(2) }) : "";
  };
  cost();
  $("#mlimit").oninput = cost;

  const save = async (body, btn) => {
    busy(btn, true);
    try {
      await api("/api/settings", { method: "PATCH", body });
      state.platforms = await api("/api/platforms");
      toast(t("Setting saved"));
      renderSettings(view);
    } catch (e) { toast(e.message, "error"); busy(btn, false); }
  };
  $$("[data-save]").forEach(b => b.onclick = () => {
    const v = $(`[data-key="${b.dataset.save}"]`).value.trim();
    if (!v) return toast(t("Paste the value first"), "error");
    save({ [b.dataset.save]: v }, b);
  });
  $$("[data-clear]").forEach(b => b.onclick = () => save({ [b.dataset.clear]: "" }, b));
  $("#tg-inbox").onchange = e => save({ telegram_inbox: e.target.checked }, null);
  $("#tg-questions-save").onclick = e => save({ questions_per_day: Math.round(Number($("#tg-questions").value)) || 0 }, e.currentTarget);
  $("#perq-save").onclick = e => save({ apify_max_per_query: Number($("#perq").value), apify_monthly_limit: Number($("#mlimit").value) }, e.currentTarget);
  $("#ig-save").onclick = e => {
    const body = { instagram_user_id: $("#ig-id").value.trim() };
    if ($("#ig-token").value.trim()) body.instagram_token = $("#ig-token").value.trim();
    save(body, e.currentTarget);
  };
  $("#backup")?.addEventListener("click", async e => {
    const btn = e.currentTarget;
    busy(btn, true);
    try { toast(t((await api("/api/settings/backup", { method: "POST" })).message)); renderSettings(view); }
    catch (err) { toast(err.message, "error"); busy(btn, false); }
  });

  // --- AI ---
  api("/api/settings/ai-usage").then(months => { const box = $("#ai-usage"); if (box) box.innerHTML = usageHtml(months); }).catch(() => {});
  const prov = $("#ai-prov");
  const showProvider = () => {
    const p = prov.value, claude = p === "anthropic", gpt = p === "chatgpt", key = claude ? s.anthropic_api_key : s.ai_api_key;
    $$("[data-compat]", $("#ai-card")).forEach(el => (el.hidden = claude || (gpt && el.id !== "ai-list")));
    $("[data-key-field]").hidden = gpt;
    $("#gpt").hidden = !gpt;
    $("#ai-model").closest(".field").hidden = $("#ai-actions").hidden = gpt && !s.chatgpt.connected;
    $("#ai-key").placeholder = (claude || $("#ai-url").value.trim() === s.ai_base_url) && key.set ? t("Paste a new value to replace it") : PROVIDERS[p]?.local ? t("Not needed") : "";
    $("#ai-model").placeholder = claude ? "claude-opus-5-5" : gpt ? t("Automatic") : p === "ollama" ? "llama3.1:8b" : PROVIDERS[p]?.model || "";
    $("#ai-backup").placeholder = PROVIDERS[p]?.backup || "";
    $("#ai-hint").textContent = p === "muse" ? t("A Meta Model API key is needed. A Muse Code subscription key does not work here.") : p === "ollama" ? t("If Ollama runs on another machine, use its address. It must accept connections from the network (OLLAMA_HOST=0.0.0.0). Small models write weaker ideas.") : "";
  };
  prov.value = providerOf(s);
  showProvider();
  prov.onchange = () => {
    showList([]);
    if (PROVIDERS[prov.value]?.url) $("#ai-url").value = PROVIDERS[prov.value].url;
    $("#ai-model").value = prov.value === providerOf(s) ? s.ai_model : "";
    $("#ai-backup").value = prov.value === providerOf(s) ? s.ai_backup_model : "";
    showProvider();
  };
  // A real list: phones do not scroll the suggestions of a text field
  const OTHER = "?";
  const showList = list => {
    for (const [id, none] of [["ai-model", t("Choose a model")], ["ai-backup", t("None")]]) {
      const input = $(`#${id}`), pick = $(id === "ai-model" ? "#ai-pick" : "#ai-backup-pick"), first = id === "ai-model";
      pick.hidden = !list.length;
      input.hidden = !!list.length;
      if (!list.length) continue;
      const wanted = [input.value.trim(), first && PROVIDERS[prov.value]?.model].find(m => list.includes(m)) || "";
      pick.innerHTML = `<option value="">${first && prov.value === "chatgpt" ? t("Automatic") : none}</option>`
        + list.map(m => `<option>${esc(m)}</option>`).join("") + `<option value="${OTHER}">${t("Other model…")}</option>`;
      pick.value = input.value = wanted;
      pick.onchange = () => {
        const other = pick.value === OTHER;
        input.hidden = !other;
        input.value = other ? "" : pick.value;
        if (other) input.focus();
      };
    }
  };
  const saveAi = async () => {
    const claude = prov.value === "anthropic", key = $("#ai-key").value.trim();
    if (prov.value === "chatgpt") return api("/api/settings", { method: "PATCH", body: { ai_provider: "chatgpt", ai_model: $("#ai-model").value } });
    const body = { ai_provider: claude ? "anthropic" : "openai", ai_model: $("#ai-model").value.trim() || PROVIDERS[prov.value]?.model || "" };
    if (!claude) Object.assign(body, { ai_base_url: $("#ai-url").value, ai_backup_model: $("#ai-backup").value.trim() });
    if (key) body[claude ? "anthropic_api_key" : "ai_api_key"] = key;
    else if (!claude && body.ai_base_url.trim() !== s.ai_base_url) body.ai_api_key = "";  // never send a key to another provider
    await api("/api/settings", { method: "PATCH", body });
  };
  $$("[data-gpt]").forEach(b => b.onclick = async () => {
    busy(b, true);
    try {
      $("#gpt-link").href = (await api("/api/settings/chatgpt/start", { method: "POST", body: { other_account: b.dataset.gpt === "other" } })).url;
      $("#gpt-start").hidden = true;
      $("#gpt-steps").hidden = false;
    } catch (e) { toast(e.message, "error"); busy(b, false); }
  });
  $("#gpt-finish")?.addEventListener("click", async () => {
    const btn = $("#gpt-finish"), address = $("#gpt-address").value.trim();
    if (!address) return toast(t("Paste the value first"), "error");
    busy(btn, true);
    try {
      toast(t((await api("/api/settings/chatgpt/finish", { method: "POST", body: { address } })).message));
      renderSettings(view);
    } catch (e) { toast(e.message, "error"); busy(btn, false); }
  });
  $("#gpt-off")?.addEventListener("click", async e => {
    const btn = e.currentTarget;
    busy(btn, true);
    try { toast(t((await api("/api/settings/chatgpt", { method: "DELETE" })).message)); renderSettings(view); }
    catch (err) { toast(err.message, "error"); busy(btn, false); }
  });
  $("#ai-save").onclick = async () => {
    busy($("#ai-save"), true);
    try {
      await saveAi();
      toast(t((await api("/api/settings/ai-test", { method: "POST" })).message));
      renderSettings(view);
    } catch (e) { toast(e.message, "error"); busy($("#ai-save"), false); }
  };
  $("#ai-list").onclick = async () => {
    busy($("#ai-list"), true);
    try {
      await saveAi();
      const list = await api("/api/settings/ai-models");
      showList(list);
      toast(t("Models found: {n}", { n: list.length }));
    } catch (e) { toast(e.message, "error"); }
    busy($("#ai-list"), false);
  };
}
