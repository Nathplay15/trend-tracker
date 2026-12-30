import { api } from "../api.js";
import { t } from "../i18n.js";
import { state } from "../app.js";
import { $, $$, busy, esc, icon, PLATFORMS, pfDot, toast } from "../ui.js";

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
    help: t("Unlocks Instagram, Douyin, Xiaohongshu and TikTok hashtags: these platforms block direct scraping. Pay as you go (~$5 per 1,000 videos), with a free credit every month. {link} → Settings → API & Integrations.", { link: link("https://console.apify.com/settings/integrations", "console.apify.com") }),
  },
  {
    k: "anthropic_api_key", label: t("Anthropic API key (Claude)"), ph: "sk-ant-…",
    help: t("Generates 5 video ideas on every run, tailored to the artist. A few cents per run. {link}", { link: link("https://console.anthropic.com/settings/keys", "console.anthropic.com") }),
  },
  {
    k: "telegram_bot_token", label: t("Telegram bot token"), ph: "123456789:ABC…", free: true,
    help: t("One bot for the whole team; each watch chooses its chat. Create it with {link} → /newbot.", { link: link("https://t.me/BotFather", "@BotFather") }),
  },
];

export async function renderSettings(view) {
  const [s, platforms] = await Promise.all([api("/api/settings"), api("/api/platforms")]);
  state.platforms = platforms;
  const perQ = s.apify_max_per_query;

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

    ${apiKeys().map(key => `<div class="card card-body stack" style="gap:12px">
      <div class="row"><h3>${key.label}</h3>
        ${s[key.k].set ? `<span class="badge success"><span class="dot"></span>${t("Configured")} ${esc(s[key.k].hint)}</span>` : `<span class="badge warning"><span class="dot"></span>${t("Not configured")}</span>`}
        ${key.free ? `<span class="badge">${t("Free")}</span>` : ""}</div>
      <p class="muted small">${key.help}</p>
      <div class="row">
        <input class="input" type="password" data-key="${key.k}" placeholder="${s[key.k].set ? t("Paste a new value to replace it") : key.ph}" autocomplete="off" spellcheck="false">
        <button class="btn" data-save="${key.k}">${t("Save")}</button>
        ${s[key.k].set ? `<button class="btn btn-ghost btn-danger" data-clear="${key.k}">${t("Remove")}</button>` : ""}
      </div>
    </div>`).join("")}

    <div class="card card-body stack" style="gap:12px">
      <h3>${t("Apify budget")}</h3>
      <div class="field"><label for="perq">${t("Max videos per keyword and per platform")}</label>
        <div class="row"><input class="input" type="number" id="perq" min="5" max="200" value="${perQ}" style="max-width:120px">
        <button class="btn" id="perq-save">${t("Save")}</button></div>
        <span class="hint" id="perq-est"></span></div>
    </div>
  </div>`;

  const est = () => {
    const n = Number($("#perq").value) || 20;
    // ~5 keywords × 2 Chinese platforms × 2 (discovery + usage) + TikTok/IG hashtags
    const perRun = n * 5 * 2 * 2 + n * 5 * 2;
    $("#perq-est").textContent = t("≈ {n} results per run of a full watch, about ${cost} (≈ ${month} per month if run daily).", { n: perRun, cost: (perRun * 0.005).toFixed(2), month: (perRun * 0.005 * 30).toFixed(0) });
  };
  est();
  $("#perq").oninput = est;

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
  $("#perq-save").onclick = e => save({ apify_max_per_query: Number($("#perq").value) }, e.currentTarget);
}
