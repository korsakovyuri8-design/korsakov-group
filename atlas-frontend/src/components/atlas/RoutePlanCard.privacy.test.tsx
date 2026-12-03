import { afterEach, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { setLanguage } from "@/lib/atlas/i18n";
const api = vi.hoisted(() => ({ planRoute: vi.fn().mockResolvedValue(undefined) }));
vi.mock("@/lib/atlas/api", () => ({ canPlanRoute: true, planRoute: api.planRoute }));
import { RoutePlanCard } from "./RoutePlanCard";

afterEach(() => { cleanup(); setLanguage("en"); api.planRoute.mockClear(); });

it.each(["en", "ru"] as const)("discloses OSRM before a user initiates the calculation (%s)", async (language) => {
  setLanguage(language);
  const queryClient = new QueryClient();
  render(<QueryClientProvider client={queryClient}><RoutePlanCard needs={[{ id: "transport", code: "arrival_transport_unconfirmed", category: "clarification", state: "needs_confirmation", planKey: "plan|test" }]} /></QueryClientProvider>);
  const disclosure = screen.getByText(language === "ru" ? /координаты начала и конца маршрута сервису OSRM/ : /start and destination coordinates to OSRM/);
  const button = screen.getByRole("button", { name: language === "ru" ? "Рассчитать маршрут" : "Calculate route" });
  expect(disclosure.compareDocumentPosition(button) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(api.planRoute).not.toHaveBeenCalled();
  fireEvent.click(button);
  await waitFor(() => expect(api.planRoute).toHaveBeenCalledOnce());
  queryClient.clear();
});
