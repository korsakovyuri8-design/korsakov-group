import { afterEach, describe, expect, it, vi } from "vitest";
import { safeErrorDescription } from "./safe-error";
import { reportLovableError } from "./lovable-error-reporting";

const PRIVATE = "booking-PASSPORT-secret-token-4938";

afterEach(() => {
  vi.unstubAllEnvs();
  delete window.__lovableEvents;
  delete window.__lovableReportRuntimeError;
});

describe("private error diagnostics", () => {
  it("keeps an error class/status but drops message, stack, cause and private names", () => {
    const error = new TypeError(PRIVATE, { cause: new Error(PRIVATE) });
    Object.assign(error, { status: 503 });
    expect(safeErrorDescription(error)).toBe("TypeError (503)");
    error.name = PRIVATE;
    expect(safeErrorDescription(error)).toBe("Error (503)");
  });

  it("does not serialize arbitrary payloads, strings or throwing properties", () => {
    expect(safeErrorDescription({ message: PRIVATE, text: PRIVATE })).toBe("Error");
    expect(safeErrorDescription(PRIVATE)).toBe("Error");
    const error = new Error(PRIVATE);
    Object.defineProperty(error, "status", { get() { throw new Error(PRIVATE); } });
    expect(safeErrorDescription(error)).toBe("Error");
  });

  it("makes no production preview telemetry call even when injected hooks exist", () => {
    vi.stubEnv("DEV", false);
    const capture = vi.fn();
    const report = vi.fn();
    window.__lovableEvents = { captureException: capture };
    window.__lovableReportRuntimeError = report;
    reportLovableError(new Error(PRIVATE), { url: PRIVATE });
    expect(capture).not.toHaveBeenCalled();
    expect(report).not.toHaveBeenCalled();
  });

  it("also removes private error/context data from development preview calls", () => {
    vi.stubEnv("DEV", true);
    const capture = vi.fn();
    const report = vi.fn();
    window.__lovableEvents = { captureException: capture };
    window.__lovableReportRuntimeError = report;
    reportLovableError(new Error(PRIVATE, { cause: { booking: PRIVATE } }), { url: PRIVATE });
    expect(capture).toHaveBeenCalledOnce();
    expect(report).toHaveBeenCalledOnce();
    expect(JSON.stringify([capture.mock.calls, report.mock.calls])).not.toContain(PRIVATE);
  });
});
