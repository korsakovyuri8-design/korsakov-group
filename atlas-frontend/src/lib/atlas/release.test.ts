import { beforeEach, afterEach, describe, it, expect, vi } from "vitest";
import { detectLanguage, getLanguage, setLanguage, t } from "./i18n";
import { session, rememberTrip, savedTrip, SNAPSHOT_KEY, hasPersistentStorage, subscribeSessionChanges, sessionNeedsRefresh } from "./storage";
import { captureSharedBooking, consumeSharedBooking, SHARE_BOOTSTRAP_SCRIPT } from "./sharing";
import { ApiAtlasProvider } from "./providers/api";
import type { AtlasState } from "./domain";
import sample from "./fixtures/api-sample.json";

const state: AtlasState = { state: { kind: "ON_PLAN" }, context: { day: "2026-11-23", clock: "live" }, session: "active", trip: { id: "sample", title: "Tashkent", dates: "23 Nov", route: ["Tashkent"], items: [], issues: [], places: [] } };
const fetchMock = vi.fn<typeof fetch>();
const response = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });
beforeEach(() => { localStorage.clear(); sessionStorage.clear(); session.clear(); setLanguage("en"); fetchMock.mockReset(); vi.stubGlobal("fetch", fetchMock); history.replaceState(null, "", "/"); });
afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals(); session.clear(); setLanguage("en"); delete window.__atlasIncomingShare; });

describe("persistent session and privacy", () => {
  it("migrates the legacy token once, and keeps access after tab storage is cleared", () => {
    sessionStorage.setItem("atlas.session", "existing-trip");
    expect(session.get()).toBe("existing-trip");
    expect(localStorage.getItem("atlas.session")).toBe("existing-trip");
    expect(sessionStorage.getItem("atlas.session")).toBeNull();
    sessionStorage.clear();
    expect(session.get()).toBe("existing-trip");
  });
  it("continues in memory with a visible storage-warning flag when persistence is blocked", () => {
    localStorage.setItem("atlas.session", "old-persistent-token");
    const blocked = vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => { throw new DOMException("blocked"); });
    session.set("volatile-trip");
    expect(session.get()).toBe("volatile-trip");
    expect(hasPersistentStorage()).toBe(false);
    blocked.mockRestore();
    session.set("persisted-trip");
    expect(hasPersistentStorage()).toBe(true);
  });
  it("reads trips with bearer authorization and no token in URL", async () => {
    session.set("secret-token"); setLanguage("ru");
    fetchMock.mockResolvedValueOnce(response(sample));
    await ApiAtlasProvider.getState();
    expect(fetchMock).toHaveBeenCalledWith("/demo/trip", expect.objectContaining({ headers: expect.objectContaining({ Authorization: "Bearer secret-token", "X-Atlas-Language": "ru" }) }));
    expect(fetchMock.mock.calls[0]?.[0]).not.toContain("secret-token");
  });
  it("shows only an explicitly stale snapshot on a network failure", async () => {
    session.set("trip-one"); rememberTrip(state);
    fetchMock.mockRejectedValueOnce(new TypeError("offline"));
    const restored = await ApiAtlasProvider.getState();
    expect(restored.trip.title).toBe("Tashkent");
    expect(restored.offline?.savedAt).toMatch(/^20/);
  });
  it.each([401, 403, 404])("removes the offline copy after definitive HTTP %s access loss", async (code) => {
    session.set("expired-trip"); rememberTrip(state);
    fetchMock.mockResolvedValueOnce(response({}, code));
    expect((await ApiAtlasProvider.getState()).session).toBe("ended");
    expect(localStorage.getItem(SNAPSHOT_KEY)).toBeNull();
    expect(session.get()).toBeNull();
  });
  it("never uses a different trip's snapshot or a server failure as offline success", async () => {
    session.set("trip-one"); rememberTrip(state); session.set("trip-two");
    expect(savedTrip("trip-two")).toBeUndefined();
    rememberTrip(state); fetchMock.mockResolvedValueOnce(response({}, 500));
    await expect(ApiAtlasProvider.getState()).rejects.toThrow();
  });
  it("does not overwrite a newer session's snapshot with an older response", () => {
    session.set("new-token");
    rememberTrip(state, "old-token");
    expect(localStorage.getItem(SNAPSHOT_KEY)).toBeNull();
  });
  it("preserves the snapshot on failed deletion and removes it only after acknowledgement", async () => {
    session.set("delete-trip"); rememberTrip(state);
    fetchMock.mockRejectedValueOnce(new TypeError("lost"));
    await expect(ApiAtlasProvider.reset!()).rejects.toThrow();
    expect(savedTrip("delete-trip")).toBeDefined();
    fetchMock.mockResolvedValueOnce(response({ ok: true }));
    await ApiAtlasProvider.reset!();
    expect(session.get()).toBeNull(); expect(localStorage.getItem(SNAPSHOT_KEY)).toBeNull();
  });
  it("rejects offline writes without issuing a request or claiming a change", async () => {
    vi.spyOn(navigator, "onLine", "get").mockReturnValue(false);
    const result = await ApiAtlasProvider.importBooking({ text: "private confirmation" });
    expect(result.ok).toBe(false); expect(fetchMock).not.toHaveBeenCalled();
  });
  it("rejects late trip responses without attaching them to a newer token", async () => {
    session.set("old-token");
    let finish!: (response: Response) => void;
    fetchMock.mockReturnValueOnce(new Promise<Response>((resolve) => { finish = resolve; }));
    const pending = ApiAtlasProvider.getState();
    session.set("new-token");
    finish(response(sample));
    await expect(pending).rejects.toThrow("Your trip changed");
    expect(session.get()).toBe("new-token"); expect(localStorage.getItem(SNAPSHOT_KEY)).toBeNull();
  });
  it("does not clear a newer trip when the old HTTP404 error body resolves late", async () => {
    session.set("old-token");
    let finishBody!: (body: unknown) => void;
    let bodyStarted!: () => void;
    const started = new Promise<void>((resolve) => { bodyStarted = resolve; });
    const denied = { ok: false, status: 404, json: () => { bodyStarted(); return new Promise((resolve) => { finishBody = resolve; }); } } as Response;
    fetchMock.mockResolvedValueOnce(denied);
    const pending = ApiAtlasProvider.importBooking({ text: "private booking" });
    await started;
    session.set("new-token"); rememberTrip(state);
    finishBody({ message: "Old session expired" });
    const result = await pending;
    expect(result.ok).toBe(false);
    expect(result.ok ? "" : result.reason).not.toBe("ended");
    expect(session.get()).toBe("new-token"); expect(savedTrip("new-token")).toBeDefined();
  });
  it("blocks actions from an old tab view until the new shared session has reloaded", async () => {
    session.set("trip-A"); rememberTrip(state);
    const stop = subscribeSessionChanges(() => {});
    localStorage.setItem("atlas.session", "trip-B");
    window.dispatchEvent(new StorageEvent("storage", { key: "atlas.session", oldValue: "trip-A", newValue: "trip-B", storageArea: localStorage }));
    expect(sessionNeedsRefresh()).toBe(true);
    expect((await ApiAtlasProvider.importBooking({ text: "from old view" })).ok).toBe(false);
    expect(fetchMock).not.toHaveBeenCalled();
    fetchMock.mockResolvedValueOnce(response(sample));
    await ApiAtlasProvider.getState();
    expect(sessionNeedsRefresh()).toBe(false);
    expect(fetchMock).toHaveBeenCalledWith("/demo/trip", expect.objectContaining({ headers: expect.objectContaining({ Authorization: "Bearer trip-B" }) }));
    stop();
  });
  it("uploads PDF bytes only to the explicit PDF endpoint", async () => {
    session.set("pdf-token");
    const pdf = new File(["%PDF-1.7 test"], "ticket.pdf", { type: "application/pdf" });
    fetchMock.mockResolvedValueOnce(response({ message: "No readable text", code: "pdf_no_text" }, 422));
    const result = await ApiAtlasProvider.importBooking({ file: pdf });
    expect(result.ok).toBe(false);
    expect(result.ok ? "" : result.message).toBe("No readable text");
    expect(fetchMock).toHaveBeenCalledWith("/demo/import/pdf", expect.objectContaining({ method: "POST", body: pdf, headers: expect.objectContaining({ "Content-Type": "application/pdf", Authorization: "Bearer pdf-token" }) }));
    expect(localStorage.getItem(SNAPSHOT_KEY)).toBeNull();
  });
});

describe("language and share import", () => {
  it("detects system Russian and honours an explicit English override", () => {
    localStorage.removeItem("atlas.language"); vi.spyOn(navigator, "languages", "get").mockReturnValue(["ru-UZ", "en"]);
    expect(detectLanguage()).toBe("ru"); setLanguage("en"); expect(detectLanguage()).toBe("en");
    setLanguage("ru"); expect(getLanguage()).toBe("ru"); expect(t("Delete trip")).toBe("Удалить поездку"); expect(document.documentElement.lang).toBe("ru");
  });
  it("preserves source facts and substitutes only authored placeholders", () => {
    setLanguage("ru");
    expect(t("Confirm {amount} {currency}", { amount: "23.50", currency: "EUR" })).toBe("Подтвердить 23.50 EUR");
    expect(t("Hotel Example · AB12345")).toBe("Hotel Example · AB12345");
  });
  it("consumes GET shares, removes personal query values and preserves unrelated state", () => {
    history.replaceState({ app: 1 }, "", "/import?title=Ticket&text=secret%20PNR&url=https%3A%2F%2Fexample.org&utm_source=ig");
    expect(captureSharedBooking()).toEqual({ text: "Ticket\nsecret PNR\nhttps://example.org", tooLong: false });
    expect(location.href).not.toContain("secret"); expect(location.search).toBe("?utm_source=ig"); expect(history.state).toEqual({ app: 1 });
    expect(localStorage.getItem("share_text")).toBeNull();
  });
  it("consumes Android fragment shares without fetching links or importing automatically", () => {
    history.replaceState(null, "", "/import#share_text=Flight%20ABC123&share_title=Ticket");
    expect(consumeSharedBooking()?.text).toBe("Ticket\nFlight ABC123");
    expect(location.hash).toBe(""); expect(fetchMock).not.toHaveBeenCalled();
    expect(consumeSharedBooking()).toBeUndefined();
  });
  it("runs the early head bootstrap and holds the incoming text in memory once", () => {
    history.replaceState(null, "", "/import?text=private-text");
    window.eval(SHARE_BOOTSTRAP_SCRIPT);
    expect(location.search).toBe(""); expect(consumeSharedBooking()?.text).toBe("private-text"); expect(window.__atlasIncomingShare).toBeUndefined();
  });
  it("rejects an oversized share whole rather than silently truncating a booking", () => {
    history.replaceState(null, "", `/import#share_text=${"x".repeat(153601)}`);
    expect(captureSharedBooking()).toEqual({ text: "", tooLong: true }); expect(location.hash).toBe("");
  });
});
