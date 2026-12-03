import "./lib/error-capture";

import { consumeLastCapturedError, logAtlasServerError } from "./lib/error-capture";
import { renderErrorPage } from "./lib/error-page";
import { sitemapResponse } from "./lib/revenue/transferRoutes";
import { privacyResponse } from "./lib/privacy/runtime";

type ServerEntry = {
  fetch: (request: Request, env: unknown, ctx: unknown) => Promise<Response> | Response;
};

let serverEntryPromise: Promise<ServerEntry> | undefined;

async function getServerEntry(): Promise<ServerEntry> {
  if (!serverEntryPromise) {
    serverEntryPromise = import("@tanstack/react-start/server-entry").then(
      (m) => (m.default ?? m) as ServerEntry,
    );
  }
  return serverEntryPromise;
}

// h3 swallows in-handler throws into a normal 500 Response with body
// {"unhandled":true,"message":"HTTPError"} — try/catch alone never fires for those.
async function normalizeCatastrophicSsrResponse(response: Response, language: string): Promise<Response> {
  if (response.status < 500) return response;
  const contentType = response.headers.get("content-type") ?? "";
  if (!contentType.includes("application/json")) return response;

  const body = await response.clone().text();
  if (!isH3SwallowedErrorBody(body)) return response;

  consumeLastCapturedError();
  logAtlasServerError(new Error("SSR response failed"));
  return new Response(renderErrorPage(language), {
    status: 500,
    headers: { "content-type": "text/html; charset=utf-8", "cache-control": "no-store", "referrer-policy": "no-referrer" },
  });
}

function isH3SwallowedErrorBody(body: string): boolean {
  try {
    const payload = JSON.parse(body) as { unhandled?: unknown; message?: unknown };
    return payload.unhandled === true && payload.message === "HTTPError";
  } catch {
    return false;
  }
}

export default {
  async fetch(request: Request, env: unknown, ctx: unknown) {
    const sitemap = sitemapResponse(request);
    if (sitemap) return sitemap;
    try {
      const handler = await getServerEntry();
      const response = await handler.fetch(request, env, ctx);
      if (response.status === 404) response.headers.set("X-Robots-Tag", "noindex");
      // A Web Share Target request can contain private booking text in the
      // query. The router may serialize the original location into SSR HTML.
      if (new URL(request.url).pathname === "/import") {
        response.headers.set("Cache-Control", "no-store");
        response.headers.set("Referrer-Policy", "no-referrer");
      }
      const normalized = await normalizeCatastrophicSsrResponse(response, request.headers.get("accept-language") ?? "");
      return privacyResponse(normalized, new URL(request.url).pathname);
    } catch (error) {
      logAtlasServerError(error);
      return new Response(renderErrorPage(request.headers.get("accept-language") ?? ""), {
        status: 500,
        headers: { "content-type": "text/html; charset=utf-8", "cache-control": "no-store", "referrer-policy": "no-referrer" },
      });
    }
  },
};
