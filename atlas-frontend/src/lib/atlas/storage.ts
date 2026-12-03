import type { AtlasState } from "./domain";

export const SESSION_KEY = "atlas.session";
export const SNAPSHOT_KEY = "atlas.offline.v1";
let volatileToken: string | null = null;
let persistent = true;
let generation = 0;
let externalChangePending = false;
const sessionListeners = new Set<() => void>();
function externalStorageChanged(event: StorageEvent) {
  if (event.key !== SESSION_KEY && event.key !== null) return;
  if (event.key === SESSION_KEY && event.oldValue === event.newValue) return;
  try { if (event.storageArea && event.storageArea !== window.localStorage) return; } catch { /* treat inaccessible storage as changed */ }
  volatileToken = null;
  externalChangePending = true;
  generation += 1;
  sessionListeners.forEach((listener) => listener());
}
export const getSessionGeneration = () => generation;
export const sessionNeedsRefresh = () => externalChangePending;
export function acknowledgeSession(token: string | null) {
  if (session.get() === token) externalChangePending = false;
}
export function subscribeSessionChanges(listener: () => void) {
  if (typeof window === "undefined") return () => {};
  if (!sessionListeners.size) window.addEventListener("storage", externalStorageChanged);
  sessionListeners.add(listener);
  return () => {
    sessionListeners.delete(listener);
    if (!sessionListeners.size) window.removeEventListener("storage", externalStorageChanged);
  };
}

function storage(kind: "localStorage" | "sessionStorage"): Storage | undefined {
  try { return typeof window === "undefined" ? undefined : window[kind]; } catch { return undefined; }
}
function read(kind: "localStorage" | "sessionStorage", key: string): string | null {
  try { return storage(kind)?.getItem(key) ?? null; } catch { return null; }
}
function remove(kind: "localStorage" | "sessionStorage", key: string) {
  try { storage(kind)?.removeItem(key); } catch { /* blocked storage cannot be cleared */ }
}
export const session = {
  get(): string | null {
    if (typeof window === "undefined") return null;
    if (volatileToken !== null) return volatileToken;
    const saved = read("localStorage", SESSION_KEY);
    if (saved) return saved;
    const legacy = read("sessionStorage", SESSION_KEY);
    if (legacy) { session.set(legacy); return legacy; }
    return volatileToken;
  },
  set(value: unknown) {
    if (typeof value !== "string" || !value || typeof window === "undefined") return;
    volatileToken = value;
    try {
      const local = storage("localStorage");
      if (!local) throw new Error("Unavailable");
      local.setItem(SESSION_KEY, value);
      persistent = true;
      volatileToken = null;
      remove("sessionStorage", SESSION_KEY);
    } catch { persistent = false; }
  },
  clear() {
    externalChangePending = false;
    volatileToken = null;
    remove("localStorage", SESSION_KEY);
    remove("sessionStorage", SESSION_KEY);
    remove("localStorage", SNAPSHOT_KEY);
  },
};
export const hasPersistentStorage = () => {
  if (typeof window === "undefined") return true;
  try { const local = window.localStorage; local.getItem(SESSION_KEY); return persistent; } catch { return false; }
};

export function rememberTrip(state: AtlasState, expectedToken?: string): AtlasState {
  const token = session.get();
  if (expectedToken && token !== expectedToken) return state;
  if (!token || state.session !== "active" || typeof window === "undefined") return state;
  acknowledgeSession(token);
  const savedAt = new Date().toISOString();
  const snapshot = JSON.stringify({ version: 1, token, savedAt, state });
  try {
    // Keep the last readable state small; never persist original booking text/PDF.
    if (snapshot.length <= 1024 * 1024) storage("localStorage")?.setItem(SNAPSHOT_KEY, snapshot);
  } catch { /* The live trip remains usable if storage is full or blocked. */ }
  return state;
}

export function savedTrip(token: string): AtlasState | undefined {
  try {
    const raw = read("localStorage", SNAPSHOT_KEY);
    if (!raw || raw.length > 1024 * 1024) return undefined;
    const value = JSON.parse(raw);
    if (value.version !== 1 || value.token !== token || typeof value.savedAt !== "string"
      || !Number.isFinite(Date.parse(value.savedAt)) || value.state?.session !== "active"
      || !Array.isArray(value.state?.trip?.items) || !Array.isArray(value.state?.trip?.issues)
      || !Array.isArray(value.state?.trip?.places)) return undefined;
    return { ...value.state, offline: { savedAt: value.savedAt } };
  } catch { return undefined; }
}
