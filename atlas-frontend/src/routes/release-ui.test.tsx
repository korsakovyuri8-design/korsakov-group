import type { ReactNode } from "react";
import { render, fireEvent, screen, cleanup, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { beforeEach, afterEach, it, expect, vi } from "vitest";
import { session } from "@/lib/atlas/storage";
import { setLanguage } from "@/lib/atlas/i18n";
const api = vi.hoisted(() => ({ startAgain: vi.fn(), importBooking: vi.fn(), startSample: vi.fn() }));
vi.mock("@/lib/atlas/api", () => ({ isLive: true, canStartSample: false, sampleImportText: undefined, scenarioOptions: [], startAgain: api.startAgain, importBooking: api.importBooking, startSample: api.startSample }));
vi.mock("@tanstack/react-router", () => ({ createFileRoute: () => () => ({}), Link: ({ to, search, children }: { to: string; search?: { lang: string }; children: ReactNode }) => <a href={search ? `${to}?lang=${search.lang}` : to}>{children}</a> }));
vi.mock("@/components/atlas/AppShell", () => ({ PageHeader: ({ title, eyebrow }: { title: string; eyebrow: string }) => <header><p>{eyebrow}</p><h1>{title}</h1></header> }));
import { Profile } from "./profile";
import { ImportPage } from "./import";
function view(child: ReactNode) { const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } }); return render(<QueryClientProvider client={qc}>{child}</QueryClientProvider>); }
beforeEach(() => { localStorage.clear(); session.clear(); setLanguage("ru"); api.startAgain.mockReset(); api.importBooking.mockReset(); history.replaceState(null, "", "/"); });
afterEach(() => { cleanup(); setLanguage("en"); session.clear(); });
it("has a functioning RU/EN profile and no inactive preference controls", () => {
  view(<Profile />); expect(screen.getByText("Профиль")).toBeInTheDocument(); expect(screen.queryByText(/Not yet active/)).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "English" })); expect(screen.getByText("Profile")).toBeInTheDocument(); expect(localStorage.getItem("atlas.language")).toBe("en");
});
it("links to the public privacy document in the selected language", () => {
  view(<Profile />);
  expect(screen.getByRole("link", { name: "Политика конфиденциальности" })).toHaveAttribute("href", "/privacy?lang=ru");
  fireEvent.click(screen.getByRole("button", { name: "English" }));
  expect(screen.getByRole("link", { name: "Privacy policy" })).toHaveAttribute("href", "/privacy?lang=en");
});
it("requires explicit confirmation and keeps access after failed deletion", async () => {
  session.set("retained-token"); api.startAgain.mockRejectedValueOnce(new Error("private details")); view(<Profile />);
  fireEvent.click(screen.getByRole("button", { name: "Удалить поездку" })); expect(api.startAgain).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "Подтвердить удаление" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Удаление не подтверждено"); expect(session.get()).toBe("retained-token"); expect(screen.queryByText("private details")).toBeNull();
});
it("shows acknowledged removal without claiming provider bookings were cancelled", async () => {
  session.set("old-token"); api.startAgain.mockImplementationOnce(async () => session.clear()); view(<Profile />);
  fireEvent.click(screen.getByRole("button", { name: "Удалить поездку" })); fireEvent.click(screen.getByRole("button", { name: "Подтвердить удаление" }));
  expect(await screen.findByRole("status")).toHaveTextContent("Необходимые записи операций"); expect(session.get()).toBeNull();
});
it("prepares shared text for review and never imports it automatically", async () => {
  history.replaceState(null, "", "/import#share_text=secret-booking"); view(<ImportPage />);
  expect(await screen.findByDisplayValue("secret-booking")).toBeInTheDocument(); expect(api.importBooking).not.toHaveBeenCalled(); expect(location.hash).toBe("");
  expect(screen.queryByText("Coming soon")).toBeNull(); expect(screen.queryByText("Connect email")).toBeNull();
  expect(screen.getByLabelText("Добавить PDF или фото")).toHaveAttribute("type", "file");
});
it("renders every understood segment and clears the original text after a successful import", async () => {
  api.importBooking.mockResolvedValueOnce({ ok: true, bookings: [{ title: "Flight A", kind: "flight", facts: [] }, { title: "Flight B", kind: "flight", facts: [] }] });
  view(<ImportPage />); const input = screen.getByRole("textbox"); fireEvent.change(input, { target: { value: "private booking" } }); fireEvent.click(screen.getByRole("button", { name: "Добавить в поездку" }));
  expect(await screen.findByText("Flight A")).toBeInTheDocument(); expect(screen.getByText("Flight B")).toBeInTheDocument(); expect(screen.getByText(/Распознано записей/)).toHaveTextContent("2"); await waitFor(() => expect(input).toHaveValue(""));
});
