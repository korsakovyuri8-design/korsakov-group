import { safeErrorDescription } from "./safe-error";

type LovableErrorOptions = {
  mechanism?: "manual" | "onerror" | "unhandledrejection" | "react_error_boundary";
  handled?: boolean;
  severity?: "error" | "warning" | "info";
};

declare global {
  interface Window {
    __lovableEvents?: {
      track?: (event: string, properties?: Record<string, unknown>) => string | null;
      captureException?: (
        error: unknown,
        context?: Record<string, unknown>,
        options?: LovableErrorOptions,
      ) => void;
    };
    __lovableReportRuntimeError?: (payload: {
      message: string;
      stack?: string;
      filename?: string;
    }) => void;
  }
}

export function reportLovableError(error: unknown, _context: Record<string, unknown> = {}) {
  // Preview diagnostics are not a production data processor. Even in dev,
  // never forward arbitrary exception text, URLs, stack traces or context.
  if (!import.meta.env.DEV || typeof window === "undefined") return;
  const message = safeErrorDescription(error);
  window.__lovableEvents?.captureException?.(
    { name: "AtlasError", message },
    { source: "react_error_boundary" },
    { mechanism: "react_error_boundary", handled: false, severity: "error" },
  );
  window.__lovableReportRuntimeError?.({ message, filename: "atlas-app" });
}
