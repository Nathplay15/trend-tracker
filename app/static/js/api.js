// API client: handles the token and automatic sign-out.
import { t } from "./i18n.js";

let token = "";
try { token = localStorage.getItem("tt_token") || ""; } catch {}

export function getToken() { return token; }

export function setToken(value) {
  token = value || "";
  try { value ? localStorage.setItem("tt_token", value) : localStorage.removeItem("tt_token"); } catch {}
}

export class ApiError extends Error {
  constructor(message, status) { super(message); this.status = status; }
}

export async function api(path, { method = "GET", body, query } = {}) {
  let url = path;
  if (query) {
    const qs = new URLSearchParams();
    for (const [k, v] of Object.entries(query)) {
      if (v !== undefined && v !== null && v !== "" && v !== false) qs.set(k, v);
    }
    const s = qs.toString();
    if (s) url += "?" + s;
  }
  const res = await fetch(url, {
    method,
    headers: { "Content-Type": "application/json", ...(token ? { Authorization: `Bearer ${token}` } : {}) },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  let data = null;
  try { data = await res.json(); } catch {}
  if (res.status === 401 && path !== "/api/login") {
    setToken("");
    window.dispatchEvent(new Event("tt:logout"));
  }
  if (!res.ok) {
    let msg = data?.detail;
    if (Array.isArray(msg)) msg = msg.map(d => d.msg).join(", ");
    throw new ApiError(msg ? t(msg) : t("Error {code}", { code: res.status }), res.status);
  }
  return data;
}
