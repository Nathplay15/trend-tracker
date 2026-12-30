// Translations. English is the source language: the English text itself is the key,
// and /static/i18n/<lang>.json maps it to the other languages.

export const LANGUAGES = {
  en: "English",
  fr: "Français",
  zh: "简体中文",
  pt: "Português (Brasil)",
  it: "Italiano",
  es: "Español",
};
const LOCALES = { en: "en-GB", fr: "fr-FR", zh: "zh-CN", pt: "pt-BR", it: "it-IT", es: "es-ES" };

let catalog = {};
export let lang = "en";
export let locale = LOCALES.en;

function preferred() {
  try {
    const saved = localStorage.getItem("tt_lang");
    if (saved in LANGUAGES) return saved;
  } catch {}
  for (const l of navigator.languages || [navigator.language]) {
    const code = (l || "").slice(0, 2).toLowerCase();
    if (code in LANGUAGES) return code;
  }
  return "en";
}

export async function initI18n() {
  const wanted = preferred();
  if (wanted !== "en") {
    try {
      const res = await fetch(new URL(`../i18n/${wanted}.json`, import.meta.url), { cache: "no-cache" });
      if (res.ok) {
        catalog = await res.json();
        lang = wanted;
      }
    } catch {}
  }
  locale = LOCALES[lang];
  document.documentElement.lang = lang === "zh" ? "zh-CN" : lang;
}

export function setLanguage(code) {
  try { localStorage.setItem("tt_lang", code); } catch {}
  location.reload();
}

// Values are inserted as is: escape user data before passing it to an HTML template.
export function t(text, values = {}) {
  return (catalog[text] ?? text).replace(/\{(\w+)\}/g, (m, k) => (k in values ? values[k] : m));
}

export function tn(one, many, n, shown = n) {
  return t(new Intl.PluralRules(locale).select(n) === "one" ? one : many, { n: shown });
}

export function languageOptions(current = lang) {
  return Object.entries(LANGUAGES).map(([k, l]) => `<option value="${k}" ${k === current ? "selected" : ""}>${l}</option>`).join("");
}
