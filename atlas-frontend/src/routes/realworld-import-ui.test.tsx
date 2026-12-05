import type { ComponentType, ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { AtlasState, ImportInput } from "@/lib/atlas/domain";
import { ApiAtlasProvider } from "@/lib/atlas/providers/api";
import { setLanguage, t } from "@/lib/atlas/i18n";
import { session } from "@/lib/atlas/storage";
import fixture from "@/lib/atlas/fixtures/api-realworld-multiflight.json";

const ui = vi.hoisted(() => ({ state: undefined as AtlasState | undefined, bookingId: "" }));
vi.mock("@/lib/atlas/api", async () => {
  const { ApiAtlasProvider } = await import("@/lib/atlas/providers/api");
  return {
    isLive: true, canStartSample: false, canRemoveBooking: false, removeBooking: vi.fn(), sampleImportText: undefined, scenarioOptions: [], atlasQuery: vi.fn(), startSample: vi.fn(),
    importBooking: async (_client: QueryClient, input: ImportInput) => {
      const result = await ApiAtlasProvider.importBooking(input);
      if (result.ok) ui.state = result.state;
      return result;
    },
  };
});
vi.mock("@tanstack/react-router", () => ({
  createFileRoute: () => (config: object) => ({ ...config, useParams: () => ({ id: ui.bookingId }) }),
  Link: ({ to, params, children, ...props }: { to: string; params?: { id: string }; children: ReactNode }) => <a href={params ? to.replace("$id", params.id) : to} {...props}>{children}</a>,
  notFound: () => new Error("not found"),
  useNavigate: () => vi.fn(),
}));
vi.mock("@/components/atlas/status", async (importOriginal) => ({
  ...await importOriginal<typeof import("@/components/atlas/status")>(),
  useAtlas: () => ui.state!,
}));
vi.mock("@/components/atlas/AppShell", () => ({ PageHeader: ({ title }: { title: string }) => <h1>{title}</h1> }));
vi.mock("@/components/atlas/PlanningNeeds", () => ({ PlanningNeeds: () => null }));
vi.mock("@/components/atlas/RoutePlanCard", () => ({ RoutePlanCard: () => null }));
vi.mock("@/components/atlas/MobilityOptions", () => ({ MobilityOptions: () => null }));

import { ImportPage } from "./import";
import { Route as TripRoute } from "./trip";
import { Route as BookingRoute } from "./booking.$id";
const TripPage = (TripRoute as unknown as { component: ComponentType }).component;
const BookingDetail = (BookingRoute as unknown as { component: ComponentType }).component;
const fetchMock = vi.fn<typeof fetch>();
const response = (payload: unknown) => new Response(JSON.stringify({ ...payload as object, session: "local-render-session" }));
function view(child: ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={client}>{child}</QueryClientProvider>);
}

beforeEach(() => {
  localStorage.clear(); sessionStorage.clear(); session.clear(); setLanguage("en");
  history.replaceState(null, "", "/"); ui.state = undefined; ui.bookingId = "";
  fetchMock.mockReset(); vi.stubGlobal("fetch", fetchMock);
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); session.clear(); setLanguage("en"); });

describe.each(["en", "ru"] as const)("actual multi-flight response rendered in %s", (language) => {
  it.each(["text", "pdf"] as const)("shows three %s receipt cards, then marks all repeats already added", async (transport) => {
    setLanguage(language);
    const capture = fixture.cases[language][transport];
    fetchMock.mockResolvedValueOnce(response(capture.first)).mockResolvedValueOnce(response(capture.repeated_as_text));
    view(<ImportPage />);
    if (transport === "text") fireEvent.change(screen.getByRole("textbox"), { target: { value: fixture.source_text } });
    else {
      const pdf = new File([Uint8Array.from(atob(fixture.source_pdf_base64), (c) => c.charCodeAt(0))], "synthetic-ticket.pdf", { type: "application/pdf" });
      fireEvent.change(screen.getByLabelText(t("Upload a PDF or photo")), { target: { files: [pdf] } });
    }
    fireEvent.click(screen.getByRole("button", { name: t("Add to trip") }));
    await screen.findByText(capture.first.understood[0]!.title);
    const receipt = screen.getByRole("status");
    expect(receipt).toHaveTextContent(`${t("Recognized items")}: 3.`);
    const cards = receipt.querySelectorAll("section");
    expect(cards).toHaveLength(3);
    capture.first.understood.forEach((expected, index) => {
      const card = within(cards[index]!);
      expect(card.getByText(expected.title)).toBeInTheDocument();
      expect(card.getByText(expected.route)).toBeInTheDocument();
      expect(card.getByText(expected.when)).toBeInTheDocument();
      expect(card.getByText(expected.status)).toBeInTheDocument();
      expect(card.getByText(t("Status"))).toBeInTheDocument();
      expect(card.queryByText(t("Provider"))).toBeNull();
      expect(card.queryByText(t("Confirmed"))).toBeNull();
    });
    await waitFor(() => expect(screen.getByRole("textbox")).toHaveValue(""));
    expect(screen.getByRole("textbox")).toBeEnabled();
    expect(screen.queryByText(t("Remove file"))).toBeNull();
    expect(receipt.textContent).not.toMatch(/Marko|Ana|null|undefined/);

    fireEvent.change(screen.getByRole("textbox"), { target: { value: fixture.source_text } });
    fireEvent.click(screen.getByRole("button", { name: t("Add to trip") }));
    await screen.findAllByText(t("Already added"));
    expect(screen.getAllByText(t("Already added"))).toHaveLength(3);
    expect(screen.getByRole("status").querySelectorAll("section")).toHaveLength(3);
    expect(ui.state!.trip.bookings).toHaveLength(3);
  });

  it("renders three distinct trip cards and the matching facts in every booking detail", async () => {
    setLanguage(language);
    const capture = fixture.cases[language].pdf.first;
    fetchMock.mockResolvedValueOnce(response(capture));
    const result = await ApiAtlasProvider.importBooking({ text: fixture.source_text });
    if (!result.ok) throw new Error("Expected successful response");
    ui.state = result.state;
    const tripView = view(<TripPage />);
    const region = screen.getByRole("region", { name: t("Bookings: {count}", { count: 3 }) });
    const rows = within(region).getAllByRole("listitem");
    expect(rows).toHaveLength(3);
    capture.trip.bookings.forEach((booking, index) => {
      expect(rows[index]).toHaveTextContent(booking.title);
      expect(rows[index]).toHaveTextContent(booking.when);
      expect(rows[index]).toHaveTextContent(t("Status unknown"));
    });
    tripView.unmount();

    for (const booking of ui.state!.trip.bookings!) {
      ui.bookingId = booking.id;
      const detail = view(<BookingDetail />);
      expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent(booking.title);
      expect(screen.getByText(t("Status unknown"))).toBeInTheDocument();
      expect(screen.queryByText(t("Provider"))).toBeNull();
      expect(screen.queryByText(t("Confirmed"))).toBeNull();
      for (const fact of booking.facts!) {
        const label = screen.getByText(fact.label, { selector: "dt" });
        expect(label.nextElementSibling).toHaveTextContent(fact.value);
      }
      expect(screen.getByText(t("Reference"), { selector: "dt" }).nextElementSibling).toHaveTextContent("ZQ4T9P");
      expect(detail.container.textContent).not.toMatch(/Marko|Ana|null|undefined/);
      detail.unmount();
    }
  });
});
