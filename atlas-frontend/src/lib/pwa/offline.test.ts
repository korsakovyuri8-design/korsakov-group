import { readFileSync } from "node:fs";
import { resolve } from "node:path";

import { describe, it, expect } from "vitest";
const html = readFileSync(resolve("public/offline.html"), "utf8");
const script = new DOMParser().parseFromString(html, "text/html").querySelector("script")!.textContent!;
function offline(token = "trip", savedToken = "trip") {
  document.documentElement.innerHTML = new DOMParser().parseFromString(html, "text/html").documentElement.innerHTML;
  history.replaceState(null, "", "/trip");
  localStorage.clear();
  localStorage.setItem("atlas.language", "ru"); localStorage.setItem("atlas.session", token);
  localStorage.setItem("atlas.offline.v1", JSON.stringify({ version: 1, token: savedToken, savedAt: "2026-11-23T10:00:00Z", state: { session: "active", trip: { title: "Tashkent", route: ["Tashkent"], items: [{ id: "1", title: '<img src=x onerror="window.hacked=true">', status: "confirmed", facts: [{ label: "Reference", value: "PRIVATE-123" }] }], issues: [] } } }));
  window.eval(script);
  return { window };

}
describe("cold-start offline viewer", () => {
  it("renders the last saved itinerary safely as stale, without executing booking HTML", () => {
    const dom = offline(); expect(dom.window.document.body.textContent).toContain("Нет соединения"); expect(dom.window.document.body.textContent).toContain("PRIVATE-123"); expect(dom.window.document.body.textContent).toContain("Последнее сохранение"); expect(dom.window.document.querySelector("img")).toBeNull(); expect((dom.window as unknown as { hacked?: boolean }).hacked).toBeUndefined();
  });
  it("does not reveal another trip's cached copy", () => {
    const dom = offline("new-trip", "old-trip"); expect(dom.window.document.body.textContent).not.toContain("PRIVATE-123"); expect(dom.window.document.body.textContent).toContain("Сохранённой поездки на этом устройстве нет");
  });
});
