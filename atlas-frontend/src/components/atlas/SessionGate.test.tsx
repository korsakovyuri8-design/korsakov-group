import type { ReactNode } from "react";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const api = vi.hoisted(() => ({
  startAgain: vi.fn(),
  startSample: vi.fn(),
}));

vi.mock("@/lib/atlas/api", () => ({
  canStartSample: true,
  startAgain: api.startAgain,
  startSample: api.startSample,
}));

vi.mock("@tanstack/react-router", () => ({
  Link: ({ to, children }: { to: string; children: ReactNode }) => <a href={to}>{children}</a>,
}));

import { SessionGate } from "./SessionGate";

function renderGate(session: "none" | "ended") {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <SessionGate session={session}><p>Trip content</p></SessionGate>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  api.startAgain.mockReset().mockResolvedValue(undefined);
  api.startSample.mockReset().mockResolvedValue({ ok: true });
});

afterEach(cleanup);

describe("SessionGate failures", () => {
  it("shows an uncertain reset outcome and enables a retry", async () => {
    api.startAgain.mockRejectedValueOnce(new Error("private failure detail"));
    renderGate("ended");

    const button = screen.getByRole("button", { name: "Start again" });
    fireEvent.click(button);
    expect(button).toBeDisabled();
    expect(await screen.findByRole("alert")).toHaveTextContent("could not confirm the reset");
    expect(screen.queryByText("private failure detail")).not.toBeInTheDocument();
    expect(button).toBeEnabled();

    fireEvent.click(button);
    await waitFor(() => expect(button).toBeEnabled());
    expect(api.startAgain).toHaveBeenCalledTimes(2);
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("shows a rejected sample result instead of silently succeeding", async () => {
    api.startSample.mockResolvedValueOnce({ ok: false, message: "No sample available." });
    renderGate("none");

    fireEvent.click(screen.getByRole("button", { name: "Use demo sample" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("No sample available.");
    expect(screen.getByRole("button", { name: "Use demo sample" })).toBeEnabled();
  });

  it("recovers the sample button after a thrown request error", async () => {
    api.startSample.mockRejectedValueOnce(new TypeError("network interrupted"));
    renderGate("none");

    fireEvent.click(screen.getByRole("button", { name: "Use demo sample" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("could not load the sample");
    expect(screen.getByRole("button", { name: "Use demo sample" })).toBeEnabled();
  });
});
