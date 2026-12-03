import { afterEach, beforeEach, it, expect, vi } from "vitest";
import { render, screen, fireEvent, cleanup } from "@testing-library/react";
import { setLanguage } from "@/lib/atlas/i18n";
import { transferRoutes, localizeTransferRoute, transferStructuredData } from "./transferRoutes";
vi.mock("./pageViews", () => ({ trackRevenuePageView: vi.fn() }));
import { TransferPage } from "@/routes/transfer.$slug";
beforeEach(() => setLanguage("ru"));
afterEach(() => { cleanup(); setLanguage("en"); });
it("covers every public guide without changing routes, partner policy or original English source", () => {
  expect(transferRoutes).toHaveLength(9);
  for (const source of transferRoutes) {
    const before = JSON.stringify(source);
    const translated = localizeTransferRoute(source);
    for (const text of [translated.title, translated.description, translated.intro, ...translated.sections.flatMap((s) => [s.title, s.body]), ...translated.checklist]) expect(text).toMatch(/[А-Яа-яЁё]/);
    expect(translated.slug).toBe(source.slug); expect(translated.related).toEqual(source.related); expect(translated.indexable).toBe(source.indexable); expect(JSON.stringify(source)).toBe(before);
    expect(transferStructuredData(translated).inLanguage).toBe("ru");
  }
});
it("renders the Russian guide and switches back to the unchanged English guide", () => {
  const route = transferRoutes.find((r) => r.slug === "tashkent-airport-samarkand")!;
  render(<TransferPage route={route} />);
  expect(screen.getByText("Сравните полные автомобильный и железнодорожный маршруты")).toBeInTheDocument();
  expect(screen.getByText(/не гарантирует стыковку/)).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "English" }));
  expect(screen.getByText("Compare road and rail as complete plans")).toBeInTheDocument();
  expect(screen.getByText(route.intro)).toBeInTheDocument();
});
