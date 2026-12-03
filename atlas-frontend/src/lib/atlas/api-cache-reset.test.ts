import type { AtlasState } from "./domain";
import { QueryClient } from "@tanstack/react-query";
import { beforeEach, afterEach, it, expect, vi } from "vitest";
const provider = vi.hoisted(() => ({ live: true, scenarios: [], reset: vi.fn(), getState: vi.fn(), importBooking: vi.fn(), answerPlanDate: vi.fn() }));
vi.mock("./providers/api", () => ({ ApiAtlasProvider: provider }));
vi.mock("./providers/demo", () => ({ DemoAtlasProvider: provider }));
import { startAgain, importBooking, answerPlanDate, atlasQuery, watchSessionChanges } from "./api";
import { setLanguage } from "./i18n";
import { session, getSessionGeneration, sessionNeedsRefresh } from "./storage";
const example = (title: string): AtlasState => ({ state: { kind: "ON_PLAN" }, context: { day: "2026-11-23", clock: "live" }, session: "active", trip: { id: "test", title, dates: "", route: [], items: [], issues: [], places: [] } });
beforeEach(() => { provider.reset.mockReset(); provider.importBooking.mockReset(); provider.answerPlanDate.mockReset(); session.clear(); setLanguage("en"); });
afterEach(() => { session.clear(); setLanguage("en"); });
it("keeps both language views on uncertain deletion, then removes both after acknowledgement", async () => {
  const qc = new QueryClient();
  const english = ["atlas", "state", "live", "en"];
  const russian = ["atlas", "state", "live", "ru"];
  qc.setQueryData(english, { private: "trip" }); qc.setQueryData(russian, { private: "trip" });
  provider.reset.mockRejectedValueOnce(new TypeError("lost response"));
  await expect(startAgain(qc)).rejects.toThrow();
  expect(qc.getQueryData(english)).toBeDefined(); expect(qc.getQueryData(russian)).toBeDefined();
  provider.reset.mockResolvedValueOnce(undefined);
  await startAgain(qc);
  expect(qc.getQueryData(english)).toBeUndefined(); expect(qc.getQueryData(russian)).toBeUndefined();
  qc.clear();
});

for (const operation of ["import", "plan answer"] as const) {
  it(`keeps a delayed English ${operation} response out of the Russian cache`, async () => {
    const qc = new QueryClient();
    const englishKey = atlasQuery().queryKey;
    let finish!: (value: unknown) => void;
    const response = new Promise((resolve) => { finish = resolve; });
    const englishState = example("English response");
    const russianState = example("Русский ответ");
    const invalidate = vi.spyOn(qc, "invalidateQueries");
    let pending: Promise<unknown>;
    if (operation === "import") { provider.importBooking.mockReturnValueOnce(response); pending = importBooking(qc, { text: "booking" }); }
    else { provider.answerPlanDate.mockReturnValueOnce(response); pending = answerPlanDate(qc, "plan", "tomorrow"); }
    setLanguage("ru"); const russianKey = atlasQuery().queryKey; qc.setQueryData(russianKey, russianState);
    finish(operation === "import" ? { ok: true, bookings: [], state: englishState } : englishState);
    await pending;
    expect(qc.getQueryData(englishKey)).toEqual(englishState);
    expect(qc.getQueryData(russianKey)).toEqual(russianState);
    expect(invalidate).toHaveBeenCalledWith({ queryKey: russianKey }); qc.clear();
  });
}
it("clears every old language view and advances the shell generation on a cross-tab token change", async () => {
  const qc = new QueryClient(); session.set("trip-A");
  const oldGeneration = getSessionGeneration(); const oldKey = atlasQuery().queryKey; qc.setQueryData(oldKey, example("A"));
  setLanguage("ru"); const ruKey = atlasQuery().queryKey; qc.setQueryData(ruKey, example("A-ru"));
  const notify = vi.fn(); const stop = watchSessionChanges(qc, notify);
  localStorage.setItem("atlas.session", "trip-B");
  window.dispatchEvent(new StorageEvent("storage", { key: "atlas.session", oldValue: "trip-A", newValue: "trip-B", storageArea: localStorage }));
  expect(notify).toHaveBeenCalledOnce(); expect(getSessionGeneration()).toBe(oldGeneration + 1); expect(sessionNeedsRefresh()).toBe(true);
  expect(qc.getQueryData(oldKey)).toBeUndefined(); expect(qc.getQueryData(ruKey)).toBeUndefined(); expect(atlasQuery().queryKey).not.toEqual(ruKey);
  stop(); qc.clear();
});
it("discards a late response from an earlier session generation instead of reintroducing its private cache", async () => {
  const qc = new QueryClient(); session.set("trip-A"); const oldKey = atlasQuery().queryKey;
  let finish!: (value: unknown) => void; provider.importBooking.mockReturnValueOnce(new Promise((resolve) => { finish = resolve; }));
  const pending = importBooking(qc, { text: "old booking" }); const stop = watchSessionChanges(qc, () => {});
  localStorage.setItem("atlas.session", "trip-B"); window.dispatchEvent(new StorageEvent("storage", { key: "atlas.session", oldValue: "trip-A", newValue: "trip-B", storageArea: localStorage }));
  finish({ ok: true, bookings: [], state: example("old-A") }); await pending;
  expect(qc.getQueryData(oldKey)).toBeUndefined(); expect(qc.getQueryData(atlasQuery().queryKey)).toBeUndefined(); stop(); qc.clear();
});
