import { safeErrorDescription } from "./safe-error";

// h3 can catch SSR failures before our request handler sees them. Keep only a
// safe class/status; never retain or expand request-dependent stacks or causes.
let lastCapturedError: { description: string; at: number } | undefined;
const TTL_MS = 5_000;
const originalConsoleError = console.error.bind(console);

export const describeError = safeErrorDescription;

function record(error: unknown) {
  lastCapturedError = { description: safeErrorDescription(error), at: Date.now() };
}

console.error = (...args: unknown[]) => {
  for (const arg of args) {
    if (arg instanceof Error) record(arg);
  }
  originalConsoleError("ATLAS_SERVER_ERROR", ...args.map(safeErrorDescription));
};

export function logAtlasServerError(error: unknown) {
  record(error);
  originalConsoleError("ATLAS_SSR_FAILURE", safeErrorDescription(error));
}

if (typeof globalThis.addEventListener === "function") {
  globalThis.addEventListener("error", (event) => record((event as ErrorEvent).error));
  globalThis.addEventListener("unhandledrejection", (event) =>
    record((event as PromiseRejectionEvent).reason),
  );
}

export function consumeLastCapturedError(): string | undefined {
  const captured = lastCapturedError;
  lastCapturedError = undefined;
  return captured && Date.now() - captured.at <= TTL_MS
    ? captured.description : undefined;
}
