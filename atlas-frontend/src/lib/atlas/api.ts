import { getSessionGeneration, subscribeSessionChanges } from "./storage";
import { getLanguage } from "./i18n";
// Atlas data boundary. The UI only talks to this module and never knows which provider is active.
// Selected by environment only. Production builds → ApiAtlasProvider (same-origin relative URLs,
// VITE_ATLAS_API_BASE to override). Dev server → DemoAtlasProvider (design preview).
// VITE_ATLAS_PROVIDER=api|demo overrides either default.
import { queryOptions, type QueryClient } from "@tanstack/react-query";
import type { AtlasProvider, AtlasState, ImportInput, ImportResult, TripStateKind } from "./domain";
import { DemoAtlasProvider } from "./providers/demo";
import { ApiAtlasProvider } from "./providers/api";

const choice = import.meta.env["VITE_ATLAS_PROVIDER"] ?? (import.meta.env.PROD ? "api" : "demo");
const provider: AtlasProvider = choice === "api" ? ApiAtlasProvider : DemoAtlasProvider;

export const scenarioOptions = import.meta.env.PROD ? [] : provider.scenarios;
export const sampleImportText = import.meta.env.PROD ? undefined : provider.sampleImportText;
export const isLive = provider.live;
export const canStartSample = !import.meta.env.PROD && !!provider.startSample;

export const atlasQuery = (scenario?: TripStateKind) =>
  queryOptions({ queryKey: ["atlas", "state", scenario ?? "live", getLanguage(), getSessionGeneration()], queryFn: () => provider.getState(scenario) });

type StateKey = ReturnType<typeof atlasQuery>["queryKey"];
/** Keep a response in the language/session generation that initiated it. */
function putState(qc: QueryClient, key: StateKey, state: AtlasState) {
  if (key[4] !== getSessionGeneration()) return;
  qc.setQueryData<AtlasState>(key, state);
  if (key[3] !== getLanguage()) void qc.invalidateQueries({ queryKey: atlasQuery().queryKey });
}

/** Cross-tab token changes revoke every old view before actions can continue. */
export function watchSessionChanges(qc: QueryClient, notify: () => void) {
  return subscribeSessionChanges(() => {
    void qc.cancelQueries({ queryKey: ["atlas", "state"] });
    qc.removeQueries({ queryKey: ["atlas", "state"] });
    notify();
  });
}

const apply = (qc: QueryClient) => {
  const key = atlasQuery().queryKey;
  return (r: ImportResult) => {
    if (r.ok && r.state) putState(qc, key, r.state);
    if (!r.ok && r.reason === "ended" && key[4] === getSessionGeneration()) void qc.invalidateQueries({ queryKey: ["atlas", "state"] });
    return r;
  };
};

export const importBooking = (qc: QueryClient, input: ImportInput) => { const update = apply(qc); return provider.importBooking(input).then(update); };
export const startSample = (qc: QueryClient) => {
  const update = apply(qc);
  return provider.startSample ? provider.startSample().then(update) : Promise.resolve<ImportResult>({ ok: false, reason: "unsupported", message: "No sample available." });
};
export const startAgain = async (qc: QueryClient) => {
  await provider.reset?.();
  qc.removeQueries({ queryKey: ["atlas", "state"], type: "inactive" });
  await qc.resetQueries({ queryKey: ["atlas", "state"] });
};

export const answerPlanDate = async (
  qc: QueryClient,
  planKey: string,
  value: string,
) => {
  const stateKey = atlasQuery().queryKey;
  if (!provider.answerPlanDate) return undefined;

  const state = await provider.answerPlanDate(
    planKey,
    value,
  );

  putState(qc, stateKey, state);

  return state;
};


export const canRemoveBooking = !!provider.removeBooking;

/** Erase one booking; resolves to undefined when the active provider cannot do it. */
export const removeBooking = async (qc: QueryClient, key: string) => {
  const stateKey = atlasQuery().queryKey;
  if (!provider.removeBooking) return undefined;

  const state = await provider.removeBooking(key);
  putState(qc, stateKey, state);
  return state;
};

export const answerStayIntent = async (
  qc: QueryClient,
  planKey: string,
  value: boolean,
) => {
  const stateKey = atlasQuery().queryKey;
  if (!provider.answerStayIntent) return undefined;

  const state = await provider.answerStayIntent(planKey, value);
  putState(qc, stateKey, state);
  return state;
};

export const answerOrigin = async (
  qc: QueryClient,
  planKey: string,
  origin: string,
) => {
  const stateKey = atlasQuery().queryKey;
  if (!provider.answerOrigin) return undefined;

  const state = await provider.answerOrigin(planKey, origin);
  putState(qc, stateKey, state);
  return state;
};


export const canAnswerPlaceRole = !!provider.answerPlaceRole;


export const answerPlaceRole = async (
  qc: QueryClient,
  planKey: string,
  role: "venue" | "stay" | "both",
) => {
  const stateKey = atlasQuery().queryKey;
  if (!provider.answerPlaceRole) return undefined;

  const state = await provider.answerPlaceRole(planKey, role);
  putState(qc, stateKey, state);
  return state;
};

export const canPlanRoute = !!provider.planRoute;

export const planRoute = async (
  qc: QueryClient,
  planKey: string,
) => {
  const stateKey = atlasQuery().queryKey;
  if (!provider.planRoute) return undefined;

  const state = await provider.planRoute(planKey);
  putState(qc, stateKey, state);
  return state;
};


export const answerArrivalTime = async (
  qc: QueryClient,
  planKey: string,
  value: string,
) => {
  const stateKey = atlasQuery().queryKey;
  if (!provider.answerArrivalTime) return undefined;

  const state = await provider.answerArrivalTime(
    planKey,
    value,
  );

  putState(qc, stateKey, state);

  return state;
};


export const answerPartySize = async (
  qc: QueryClient,
  planKey: string,
  value: number,
) => {
  const stateKey = atlasQuery().queryKey;
  if (!provider.answerPartySize) return undefined;

  const state = await provider.answerPartySize(planKey, value);

  putState(qc, stateKey, state);

  return state;
};

export const canCompareMobility = !!provider.compareMobility;
export const canGetTransferQuote = !!provider.getTransferQuote;

export const compareMobility = async (
  planKey: string,
) => {
  if (!provider.compareMobility) return undefined;
  return provider.compareMobility(planKey);
};

export const canGetActiveTransferQuote =
  !!provider.getActiveTransferQuote;

export const getActiveTransferQuote = async (
  planKey: string,
) => {
  if (!provider.getActiveTransferQuote) return undefined;
  return provider.getActiveTransferQuote(planKey);
};


export const getTransferQuote = async (
  planKey: string,
) => {
  if (!provider.getTransferQuote) return undefined;
  return provider.getTransferQuote(planKey);
};

export const canReviewTransferCancellation =
  !!provider.getTransferCancellation;

export const getTransferCancellation = async (
  planKey: string,
) => provider.getTransferCancellation?.(planKey);

export const canCancelTransfer =
  !!provider.cancelTransfer;

export const cancelTransfer = async (
  qc: QueryClient,
  planKey: string,
  transactionId: string,
) => {
  const stateKey = atlasQuery().queryKey;
  if (!provider.cancelTransfer) return undefined;

  try {
    const result = await provider.cancelTransfer(
      planKey,
      transactionId,
    );

    putState(qc, stateKey, result.state);

    return result;
  } catch (error) {
    // Outcome may be uncertain. Refresh authoritative state.
    void qc.invalidateQueries({
      queryKey: stateKey,
    });
    throw error;
  }
};

export const canConfirmTransfer =
  !!provider.confirmTransfer;

export const confirmTransfer = async (
  qc: QueryClient,
  planKey: string,
  quoteId: string,
) => {
  const stateKey = atlasQuery().queryKey;
  if (!provider.confirmTransfer) return undefined;

  try {
    const result = await provider.confirmTransfer(
      planKey,
      quoteId,
    );

    putState(qc, stateKey, result.state);

    return result.transaction;
  } catch (error) {
    // An interrupted request is not evidence that no booking occurred.
    void qc.invalidateQueries({
      queryKey: stateKey,
    });
    throw error;
  }
};
