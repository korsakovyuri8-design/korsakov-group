import { validatePrivacyPolicy, type PrivacyConfig } from "./config.mjs";

declare const __ATLAS_PRIVACY__: PrivacyConfig | undefined;

export function getPrivacyConfig(): PrivacyConfig {
  return typeof __ATLAS_PRIVACY__ === "undefined" ? validatePrivacyPolicy() : __ATLAS_PRIVACY__;
}

export function isPrivacyPath(path: string): boolean {
  try { return decodeURIComponent(path).replace(/\/+$/u, "") === "/privacy"; }
  catch { return false; }
}

/** An unapproved review draft must never pass a public policy URL check. */
export function privacyResponse(response: Response, pathname: string, config = getPrivacyConfig()): Response {
  if (!isPrivacyPath(pathname)) return response;
  const headers = new Headers(response.headers);
  headers.set("Cache-Control", "no-store");
  headers.set("Referrer-Policy", "no-referrer");
  const draft = config.state !== "published";
  if (draft) headers.set("X-Robots-Tag", "noindex, nofollow");
  const status = draft && response.status === 200 ? 503 : response.status;
  return new Response(response.body, { status, statusText: status === 503 ? "Service Unavailable" : response.statusText, headers });
}
