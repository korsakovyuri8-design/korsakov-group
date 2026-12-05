import { afterEach, describe, expect, it, vi } from "vitest";

import { ApiAtlasProvider } from "./api";

afterEach(() => {
  window.localStorage.clear();
  vi.unstubAllGlobals();
});

describe("Atlas booking removal", () => {
  it("asks Python Atlas to erase one booking by its key", async () => {
    window.localStorage.setItem("atlas.session", "session-test");

    const fetchMock = vi.fn(async (_url: RequestInfo | URL, _init?: RequestInit) =>
      new Response(
        JSON.stringify({
          session: "session-test",
          removed: true,
          trip: {
            route: [],
            dates: null,
            bookings: [],
            attention: [],
            days: [],
            activities: null,
            next: [],
            off_timeline: [],
            items: [],
          },
        }),
        { status: 200, headers: { "Content-Type": "application/json" } },
      ),
    );

    vi.stubGlobal("fetch", fetchMock);

    const state = await ApiAtlasProvider.removeBooking?.("flight|DM1432|2026-10-18");

    const [url, init] = fetchMock.mock.calls[0]!;
    expect(String(url)).toBe("/demo/item/remove");
    expect(init?.method).toBe("POST");
    expect(JSON.parse(String(init?.body))).toEqual({
      session: "session-test",
      key: "flight|DM1432|2026-10-18",
    });
    expect(state?.trip.items).toEqual([]);
  });
});
