import { t } from "@/lib/atlas/i18n";
import { useState, type ReactNode } from "react";
import { Link } from "@tanstack/react-router";
import { useQueryClient } from "@tanstack/react-query";
import { Loader2 } from "lucide-react";
import { canStartSample, startAgain, startSample } from "@/lib/atlas/api";
import type { AtlasState } from "@/lib/atlas/domain";
import { Button } from "@/components/ui/button";

/** Calm states for a live session that has no trip yet, or has ended. */
export function SessionGate({ session, children }: { session: AtlasState["session"]; children: ReactNode }) {
  const qc = useQueryClient();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();
  if (session !== "none" && session !== "ended") return <>{children}</>;
  const ended = session === "ended";
  async function go() {
    if (busy) return;
    setError(undefined);
    setBusy(true);
    try {
      if (ended) {
        await startAgain(qc);
      } else {
        const result = await startSample(qc);
        if (!result.ok) setError(result.message ?? t("Atlas could not load the sample. Please try again."));
      }
    } catch {
      setError(ended
        ? t("Atlas could not confirm the reset. Please try again before closing this page.")
        : t("Atlas could not load the sample. Please try again."));
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="max-w-2xl px-5 pt-10 md:px-10 md:pt-14">
      <p className="eyebrow">{ended ? t("Session") : t("Your trip")}</p>
      <h1 className="font-display mt-2 break-words text-[2.4rem] leading-[1.04] md:text-5xl">
        {ended ? t("This Atlas session has ended.") : <>{t("Add your bookings.")}<br /><em>{t("See your trip clearly.")}</em></>}
      </h1>
      <p className="mt-3 text-muted-foreground">{ended ? t("This session no longer gives access to your trip. Trip and transaction records may be retained when needed for real bookings or cancellations.") : t("Paste supported booking text to start. Access is saved on this device; keep your original confirmations.")}</p>
      {error && <p role="alert" className="mt-4 text-sm text-destructive">{error}</p>}
      <div className="mt-6 flex flex-wrap gap-2">
        {(ended || canStartSample) && (
          <Button disabled={busy} aria-busy={busy} onClick={go}>
            {busy && <Loader2 aria-hidden="true" className="size-4 animate-spin" />}
            {ended ? t("Start again") : t("Use demo sample")}
          </Button>
        )}
        {!ended && <Button variant="outline" asChild><Link to="/import">{t("Import a booking")}</Link></Button>}
      </div>
    </div>
  );
}
