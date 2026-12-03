// Error messages, stacks, causes, URLs and arbitrary context can contain booking
// text or bearer tokens. Diagnostics keep only an allowlisted class and status.
const ERROR_CLASSES = new Set([
  "Error", "TypeError", "RangeError", "SyntaxError", "ReferenceError",
  "URIError", "EvalError", "AggregateError", "AbortError", "TimeoutError",
  "NetworkError", "HTTPError",
]);

export function safeErrorDescription(error: unknown): string {
  try {
    if (typeof Response !== "undefined" && error instanceof Response) {
      return `HTTP response (${error.status})`;
    }
    if (!(error instanceof Error)) return "Error";
    const name = ERROR_CLASSES.has(error.name) ? error.name : "Error";
    const value = (error as Error & { status?: unknown; statusCode?: unknown }).status
      ?? (error as Error & { statusCode?: unknown }).statusCode;
    const status = typeof value === "number" && Number.isInteger(value)
      && value >= 100 && value <= 599 ? value : undefined;
    return status === undefined ? name : `${name} (${status})`;
  } catch {
    return "Error";
  }
}
