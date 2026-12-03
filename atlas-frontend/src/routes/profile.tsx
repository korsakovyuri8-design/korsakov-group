import { createFileRoute, Link } from "@tanstack/react-router";
import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { PageHeader } from "@/components/atlas/AppShell";
import { Button } from "@/components/ui/button";
import { isLive, startAgain } from "@/lib/atlas/api";
import { session } from "@/lib/atlas/storage";
import { t, useLanguage, setLanguage } from "@/lib/atlas/i18n";

export const Route = createFileRoute("/profile")({
  head: () => ({ meta: [{ title: "Profile — Korsakov Atlas" }] }),
  component: Profile,
});

export function Profile() {
  const language = useLanguage();
  const qc = useQueryClient();
  const [confirm, setConfirm] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(false);
  const [deleted, setDeleted] = useState(false);
  async function deleteTrip() {
    setBusy(true); setError(false);
    try {
      await startAgain(qc);
      setDeleted(true); setConfirm(false);
    } catch { setError(true); }
    finally { setBusy(false); }
  }
  return <div className="max-w-2xl">
    <PageHeader eyebrow={t("Profile")} title={t("Your trip")} />
    <div className="mx-5 mt-8 space-y-8 md:mx-10">
      <section>
        <h2 className="eyebrow">{t("Language")}</h2>
        <div role="group" aria-label={t("Choose your language")} className="mt-3 flex gap-2">
          <Button variant={language === "ru" ? "default" : "outline"} onClick={() => setLanguage("ru")} aria-pressed={language === "ru"}>Русский</Button>
          <Button variant={language === "en" ? "default" : "outline"} onClick={() => setLanguage("en")} aria-pressed={language === "en"}>English</Button>
        </div>
      </section>
      <p className="text-sm text-muted-foreground">{t("Your device keeps access to this trip. Clearing browser data or uninstalling may remove that access.")}</p>
      <Link to="/privacy" search={{ lang: language }} className="inline-flex min-h-11 items-center text-sm underline underline-offset-4">{t("Privacy policy")}</Link>
      {deleted && <p role="status">{t("Trip removed from Atlas on this device. Required provider transaction records may be retained.")}</p>}
      {isLive && session.get() && <section className="rounded-xl border border-border p-4">
        <h2 className="font-medium">{t("Delete trip")}</h2>
        <p className="mt-2 text-sm text-muted-foreground">{t("Remove this trip and its saved copy from this device. This does not cancel bookings with providers; required transaction records may be retained.")}</p>
        {error && <p role="alert" className="mt-3 text-sm text-destructive">{t("Deletion was not confirmed. Your access is kept; reconnect and try again.")}</p>}
        {confirm ? <div role="group" aria-label={t("Delete this trip?")} className="mt-4 flex flex-wrap gap-2">
          <Button variant="destructive" disabled={busy} onClick={deleteTrip}>{t(busy ? "Deleting…" : "Confirm deletion")}</Button>
          <Button variant="outline" disabled={busy} onClick={() => setConfirm(false)}>{t("Keep trip")}</Button>
        </div> : <Button className="mt-4" variant="outline" onClick={() => setConfirm(true)}>{t("Delete trip")}</Button>}
      </section>}
    </div>
  </div>;
}
