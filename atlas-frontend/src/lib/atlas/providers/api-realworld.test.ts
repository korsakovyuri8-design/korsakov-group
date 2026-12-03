import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import fixture from "../fixtures/api-realworld-multiflight.json";
import { setLanguage, t } from "../i18n";
import { session, SNAPSHOT_KEY } from "../storage";
import { ApiAtlasProvider, mapTrip } from "./api";

const fetchMock = vi.fn<typeof fetch>();
// The captured fixture has no session bearer. This is an inert local test value.
const response = (payload: unknown) => new Response(JSON.stringify({ ...payload as object, session: "local-contract-session" }));
const languages = ["en", "ru"] as const;
const transports = ["text", "pdf"] as const;
const flights = ["TK371", "TK1979", "TK1986"];
const flightTimes = {
  TK371: ["03:05", "06:25"],
  TK1979: ["08:35", "09:50"],
  TK1986: ["16:40", "23:35"],
};

beforeEach(() => {
  localStorage.clear(); sessionStorage.clear(); session.clear(); setLanguage("en");
  fetchMock.mockReset(); vi.stubGlobal("fetch", fetchMock);
});
afterEach(() => { vi.unstubAllGlobals(); session.clear(); setLanguage("en"); });

describe.each(languages)("actual synthetic multi-flight API contract (%s)", (language) => {
  it.each(transports)("maps all three %s segments and keeps repeated imports at three", async (transport) => {
    setLanguage(language);
    const capture = fixture.cases[language][transport];
    fetchMock.mockResolvedValueOnce(response(capture.first)).mockResolvedValueOnce(response(capture.repeated_as_text));
    const pdf = new File([Uint8Array.from(atob(fixture.source_pdf_base64), (c) => c.charCodeAt(0))], "synthetic-ticket.pdf", { type: "application/pdf" });
    const result = await ApiAtlasProvider.importBooking(transport === "pdf" ? { file: pdf } : { text: fixture.source_text });
    expect(result.ok).toBe(true);
    if (!result.ok) throw new Error("Expected successful import");
    expect(result.bookings).toHaveLength(3);
    expect(result.bookings.map((booking) => booking.title)).toEqual(flights.map((number) => `${language === "ru" ? "Рейс" : "Flight"} ${number}`));
    expect(result.bookings.every((booking) => booking.kind === "flight" && booking.isBooking && booking.outcome === "new")).toBe(true);
    result.bookings.forEach((booking, index) => {
      const received = capture.first.understood[index]!;
      expect(booking.facts).toEqual([
        { label: t("Place"), value: received.route },
        { label: t("When"), value: received.when },
        { label: t("Status"), value: received.status },
      ]);
      expect(booking.facts.find((fact) => fact.label === t("Provider"))).toBeUndefined();
    });

    const bookings = result.state!.trip.bookings!;
    expect(bookings).toHaveLength(3);
    expect(new Set(bookings.map((booking) => booking.title)).size).toBe(3);
    expect(bookings.map((booking) => booking.title)).toEqual(capture.first.trip.bookings.map((booking) => booking.title));
    for (const booking of bookings) {
      const flight = booking.facts!.find((fact) => fact.label === t("Flight"))!.value as keyof typeof flightTimes;
      expect(booking.title).toContain(flight);
      expect([booking.start, booking.end]).toEqual(flightTimes[flight]);
      expect(booking.provider).toBeUndefined();
      expect(booking.status).toBe("unknown");
      expect(booking.facts!.find((fact) => fact.label === t("Cabin"))).toBeUndefined();
      expect(booking.facts).toContainEqual({ label: t("Carrier"), value: "TK" });
    }
    expect(fetchMock.mock.calls[0]?.[0]).toBe(transport === "pdf" ? "/demo/import/pdf" : "/demo/import");
    expect(fetchMock.mock.calls[0]?.[1]?.headers).toMatchObject({ "X-Atlas-Language": language });
    if (transport === "pdf") expect(fetchMock.mock.calls[0]?.[1]?.body).toBe(pdf);
    else expect(JSON.parse(fetchMock.mock.calls[0]?.[1]?.body as string).text).toBe(fixture.source_text);

    const repeated = await ApiAtlasProvider.importBooking({ text: fixture.source_text });
    expect(repeated.ok).toBe(true);
    if (!repeated.ok) throw new Error("Expected idempotent reimport");
    expect(repeated.bookings.map((booking) => booking.outcome)).toEqual(["already_known", "already_known", "already_known"]);
    expect(repeated.state).toEqual(result.state);
    expect(repeated.state!.trip.bookings).toHaveLength(3);
    expect(localStorage.getItem(SNAPSHOT_KEY)).not.toContain(fixture.source_text);
    expect(localStorage.getItem(SNAPSHOT_KEY)).not.toMatch(/Marko|Ana|%PDF/);
  });

  it("pairs presentation and facts by canonical key even when booking rows are reordered", () => {
    setLanguage(language);
    const trip = fixture.cases[language].text.first.trip;
    const mapped = mapTrip({ ...trip, bookings: [...trip.bookings].reverse() });
    for (const [index, item] of trip.items.entries()) {
      const presentation = trip.bookings.find((booking) => booking.key === item.key)!;
      const actual = mapped.trip.bookings![index]!;
      expect(actual.title).toBe(presentation.title);
      expect(actual.subtitle).toBe(presentation.when);
      expect(actual.title).toContain(item.detail.flight_number);
      expect(actual.facts).toContainEqual({ label: t("Flight"), value: item.detail.flight_number });
      expect(actual.facts).toContainEqual({ label: t("From"), value: `${item.detail.origin.code} · ${item.detail.origin.city} · ${item.detail.origin.timezone}` });
    }
  });
});

it("never pairs ambiguous legacy rows by a shared reference alone", () => {
  const trip = fixture.cases.en.text.first.trip;
  const keyless = trip.bookings.map(({ key: _key, ...booking }) => booking);
  const mapped = mapTrip({ ...trip, bookings: keyless });
  expect(mapped.trip.bookings!.every((booking) => booking.subtitle === undefined)).toBe(true);
  expect(mapped.trip.bookings!.every((booking) => !keyless.some((row) => row.title === booking.title))).toBe(true);
});

it("keeps a unique legacy booking compatible without requiring the new additive key", () => {
  const trip = fixture.cases.en.text.first.trip;
  const { key: _key, ...booking } = trip.bookings[0]!;
  const mapped = mapTrip({ ...trip, items: [trip.items[0]], bookings: [booking] });
  expect(mapped.trip.bookings![0]).toMatchObject({ title: booking.title, subtitle: booking.when, status: "unknown" });
});

it("contains only session-free synthetic API captures", () => {
  expect(JSON.stringify(fixture.cases)).not.toMatch(/"session"|Bearer |Marko|Ana/);
  expect(fixture.provenance.fixed_now).toBe("2026-11-21T10:00:00+00:00");
});
