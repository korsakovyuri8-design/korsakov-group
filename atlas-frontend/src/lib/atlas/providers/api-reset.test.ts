import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiAtlasProvider } from "./api";

const SESSION_KEY = "atlas.session";
const TOKEN = "reset-test-session";
const fetchMock = vi.fn<typeof fetch>();
const response = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status });

beforeEach(() => {
  window.localStorage.clear();
  window.localStorage.setItem(SESSION_KEY, TOKEN);
  fetchMock.mockReset();
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  window.localStorage.clear();
  vi.unstubAllGlobals();
});

describe("confirmed session reset", () => {
  it("keeps local access until the server acknowledges the reset", async () => {
    let acknowledge!: (value: Response) => void;
    fetchMock.mockReturnValueOnce(new Promise<Response>((resolve) => {
      acknowledge = resolve;
    }));

    const pending = ApiAtlasProvider.reset!();
    expect(window.localStorage.getItem(SESSION_KEY)).toBe(TOKEN);
    expect(fetchMock).toHaveBeenCalledWith("/demo/reset", expect.objectContaining({
      method: "POST",
      body: JSON.stringify({ session: TOKEN }),
    }));

    acknowledge(response({ ok: true }));
    await pending;
    expect(window.localStorage.getItem(SESSION_KEY)).toBeNull();
  });

  it("retains the token after a lost response and retries the same reset", async () => {
    fetchMock.mockRejectedValueOnce(new TypeError("network interrupted"));

    await expect(ApiAtlasProvider.reset!()).rejects.toThrow("could not confirm the reset");
    expect(window.localStorage.getItem(SESSION_KEY)).toBe(TOKEN);

    fetchMock.mockResolvedValueOnce(response({ ok: true }));
    await ApiAtlasProvider.reset!();
    expect(fetchMock).toHaveBeenCalledTimes(2);
    for (const [, init] of fetchMock.mock.calls) {
      expect(JSON.parse(String(init?.body))).toEqual({ session: TOKEN });
    }
    expect(window.localStorage.getItem(SESSION_KEY)).toBeNull();
  });

  it("retains the token when the server rejects the request", async () => {
    fetchMock.mockResolvedValueOnce(response({ message: "Server unavailable" }, 503));

    await expect(ApiAtlasProvider.reset!()).rejects.toThrow("could not confirm the reset");
    expect(window.localStorage.getItem(SESSION_KEY)).toBe(TOKEN);
  });

  it.each([null, {}, { ok: false }, { ok: "true" }])(
    "does not clear access for an unconfirmed success response: %j",
    async (body) => {
      fetchMock.mockResolvedValueOnce(response(body));

      await expect(ApiAtlasProvider.reset!()).rejects.toThrow("could not confirm the reset");
      expect(window.localStorage.getItem(SESSION_KEY)).toBe(TOKEN);
    },
  );

  it("does not clear a newer session when an older reset finishes", async () => {
    let acknowledge!: (value: Response) => void;
    fetchMock.mockReturnValueOnce(new Promise<Response>((resolve) => {
      acknowledge = resolve;
    }));

    const pending = ApiAtlasProvider.reset!();
    window.localStorage.setItem(SESSION_KEY, "newer-session");
    acknowledge(response({ ok: true }));
    await pending;

    expect(window.localStorage.getItem(SESSION_KEY)).toBe("newer-session");
  });

  it("does not make a reset request when there is no saved session", async () => {
    window.localStorage.clear();
    await ApiAtlasProvider.reset!();
    expect(fetchMock).not.toHaveBeenCalled();
  });
});
