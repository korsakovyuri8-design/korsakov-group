export interface IncomingShare { text: string; tooLong: boolean }
declare global { interface Window { __atlasIncomingShare?: IncomingShare } }
/** Runs before head resources and application telemetry. Shared data is kept in memory only. */
export const SHARE_BOOTSTRAP_SCRIPT = `(function(){try{if(location.pathname!=="/import")return;var u=new URL(location.href),q=u.searchParams,h=new URLSearchParams(u.hash.slice(1)),keys=["title","text","url"],has=keys.some(function(k){return q.has(k)||h.has("share_"+k)});if(!has)return;var parts=keys.map(function(k){var v=h.get("share_"+k)||q.get(k)||"";q.delete(k);h.delete("share_"+k);return v}),text=parts.filter(Boolean).join("\\n");window.__atlasIncomingShare={text:text.length<=153600?text:"",tooLong:text.length>153600};u.hash=h.toString();history.replaceState(history.state,"",u.pathname+(q.toString()?"?"+q.toString():"")+(u.hash||""))}catch(e){}})();`;

export function captureSharedBooking(): IncomingShare | undefined {
  if (typeof window === "undefined" || window.location.pathname !== "/import") return undefined;
  const url = new URL(window.location.href);
  const fragment = new URLSearchParams(url.hash.slice(1));
  const keys = ["title", "text", "url"];
  if (!keys.some((key) => url.searchParams.has(key) || fragment.has(`share_${key}`))) return undefined;
  const text = keys.map((key) => {
    const value = fragment.get(`share_${key}`) || url.searchParams.get(key) || "";
    url.searchParams.delete(key); fragment.delete(`share_${key}`);
    return value;
  }).filter(Boolean).join("\n");
  url.hash = fragment.toString();
  window.history.replaceState(window.history.state, "", `${url.pathname}${url.search}${url.hash}`);
  return { text: text.length <= 153600 ? text : "", tooLong: text.length > 153600 };
}

export function consumeSharedBooking(): IncomingShare | undefined {
  const value = typeof window !== "undefined" ? window.__atlasIncomingShare : undefined;
  if (typeof window !== "undefined") delete window.__atlasIncomingShare;
  return value ?? captureSharedBooking();
}
