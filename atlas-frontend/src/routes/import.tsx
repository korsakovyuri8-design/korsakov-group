import { consumeSharedBooking } from "@/lib/atlas/sharing";
import { t } from "@/lib/atlas/i18n";
import { createFileRoute, Link } from "@tanstack/react-router";
import { useQueryClient } from "@tanstack/react-query";
import { useState, useEffect } from "react";
import { Check, FileText, FileUp, Inbox, Loader2, ShieldCheck } from "lucide-react";
import { canStartSample, isLive, importBooking, sampleImportText, startSample } from "@/lib/atlas/api";
import type { ImportResult } from "@/lib/atlas/domain";
import { Button } from "@/components/ui/button";
import { kindIcon } from "@/components/atlas/Timeline";

export const Route = createFileRoute("/import")({
  head: () => ({
    meta: [
      { title: "Add to trip — Korsakov Atlas" },
      { name: "description", content: "Tell Atlas your plans or forward a booking. Atlas keeps stated plans tentative and confirmed evidence separate." },
      { property: "og:title", content: "Forward your bookings. Atlas handles the rest." },
      { property: "og:description", content: "Describe a plan or paste a confirmation. Atlas connects only what it can prove to your journey." },
      { property: "og:type", content: "website" },
      { name: "twitter:card", content: "summary_large_image" },
    ],
  }),
  component: ImportPage,
});

export function ImportPage() {
  const [text, setText] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [shared, setShared] = useState<"ready" | "tooLong" | null>(null);
  useEffect(() => { const incoming = consumeSharedBooking(); if (incoming) { setText(incoming.text); setShared(incoming.tooLong ? "tooLong" : "ready"); } }, []);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<ImportResult | null>(null);

  const qc = useQueryClient();
  async function submit() {
    setBusy(true);
    setResult(null);
    try {
      const response = await importBooking(qc, file ? { file } : { text });
      setResult(response);
      if (response.ok) { setText(""); setFile(null); setShared(null); const picker = document.getElementById("booking-pdf") as HTMLInputElement | null; if (picker) picker.value = ""; }
    } catch { setResult({ ok: false, reason: "unreachable", message: t("Atlas couldn’t reach the service right now."), detail: t("The result is unconfirmed. Reconnect and refresh before trying again.") }); }
    finally { setBusy(false); }
  }
  // Live: ask Atlas for its sample trip. Offline: fill the fixture text.
  async function useSample() {
    if (!canStartSample) { setText(sampleImportText ?? ""); setResult(null); return; }
    setBusy(true);
    setResult(null);
    try { setResult(await startSample(qc)); }
    catch { setResult({ ok: false, reason: "unreachable", message: t("Atlas could not load the sample. Please try again.") }); }
    finally { setBusy(false); }
  }

  return (
    <div className="max-w-2xl">
      <header className="px-5 pt-8 md:px-10 md:pt-12">
        <p className="eyebrow">{t("Import")}</p>
        <h1 className="font-display mt-2 text-[2.4rem] leading-[1.02] md:text-5xl">{t("Tell Atlas your plans.")}<br /><em>{t("Forward your bookings.")}</em></h1>
      </header>

      <div className="mx-5 mt-8 md:mx-10">
        {shared && <p role="status" className="mb-4 text-sm">{t(shared === "tooLong" ? "Sharing needs a shorter text. Paste the booking here instead." : "Shared text is ready to review. Add it when you are ready.")}</p>}
        <div className="flex items-baseline justify-between gap-3">
          <label htmlFor="conf" className="eyebrow">{t("Plan or booking")}</label>
          {(canStartSample || sampleImportText) && <button className="text-xs text-muted-foreground underline-offset-2 hover:underline disabled:opacity-50" disabled={busy} onClick={useSample}>{t("Use demo sample")}</button>}
        </div>
        <textarea
          id="conf"
          value={text}
          disabled={!!file || busy}
          onChange={(e) => { setText(e.target.value); setResult(null); }}
          rows={7}
          placeholder={t("Paste a booking confirmation, or tell Atlas where and when you plan to go…")}
          className="time mt-2 w-full resize-y rounded-xl border border-input bg-card p-4 text-sm leading-relaxed placeholder:font-sans placeholder:text-muted-foreground/70 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
        />
        <Button className="mt-3 h-12 w-full text-base md:w-auto md:px-8" disabled={(!text.trim() && !file) || busy} onClick={submit}>
          {busy ? <><Loader2 className="size-4 animate-spin" /> {t(" Reading…")}</> : t("Add to trip")}
        </Button>

        <div role="status" aria-live="polite" className="mt-5">
          {!result && !busy && (
            <div className="flex gap-3 rounded-xl border border-dashed border-border p-4 text-sm text-muted-foreground">
              <Inbox className="size-4 shrink-0" /> {t(" Waiting for a booking or plan. Atlas shows what it understood after importing. ")}</div>
          )}
          {result?.ok && (
            <div className="animate-rise rounded-xl border border-confirmed/30 bg-card p-4">
              <p className="flex items-center gap-2 font-medium"><Check className="size-4 text-confirmed" /> {t("Recognized items")}: {result.bookings.length}.</p>
              {result.bookings.map((b, i) => {
                const Icon = b.kind ? kindIcon[b.kind] : FileText;
                return (
                  <section key={i} className="mt-4 border-t border-border pt-3">
                    <p className="flex items-center gap-2 text-sm"><Icon className="size-4 shrink-0 text-muted-foreground" /><span className="font-display text-xl">{b.title ?? t("Booking")}</span>{b.outcome === "updated" && <span className="text-xs font-medium text-changed">{t("Updated")}</span>}{b.outcome === "already_known" && <span className="text-xs font-medium text-muted-foreground">{t("Already added")}</span>}</p>
                    {b.changes && b.changes.length > 0 && <ul className="mt-2 space-y-0.5 text-sm text-changed">{b.changes.map((c) => <li key={c}>{c}</li>)}</ul>}
                    {b.facts.length > 0 && (
                      <dl className="mt-2 divide-y divide-border text-sm">
                        {b.facts.map((f) => (
                          <div key={t(f.label)} className="flex justify-between gap-4 py-2"><dt className="text-muted-foreground">{t(f.label)}</dt><dd className="min-w-0 break-words text-right font-medium">{f.label === t("Status") ? t(f.value) : f.value}</dd></div>
                        ))}
                      </dl>
                    )}
                  </section>
                );
              })}
              <p className="mt-3 text-xs text-muted-foreground">{t("\"Only what you supplied. Bookings are never invented; stated plans stay tentative.\"")}</p>
              {result.state && <Link to="/" className="mt-3 inline-block text-sm font-medium text-primary underline-offset-2 hover:underline">{t("See your trip")}</Link>}
            </div>
          )}
          {result && !result.ok && (
            <div className="animate-rise rounded-xl border border-border bg-secondary/60 p-4">
              <p className="font-medium">{t(result.message)}</p>
              {result.detail && <p className="mt-1 text-sm text-muted-foreground">{t(result.detail)}</p>}
              {result.reason === "unreachable" && <p className="mt-3 text-sm text-muted-foreground">{t("Try again in a moment — your text is still here.")}</p>}
              {result.reason === "ended" && <Link to="/" className="mt-3 inline-block text-sm font-medium text-primary">{t("Start again")}</Link>}
            </div>
          )}
        </div>

        {isLive && <div className="mt-6 rounded-xl border border-border p-4">
          <label className="flex items-center gap-2 font-medium" htmlFor="booking-pdf"><FileUp className="size-4" />{t("Upload a PDF or photo")}</label>
          <p className="mt-2 text-xs text-muted-foreground">{t("PDF up to 5 MB and 20 pages, or a JPEG, PNG or WebP photo up to 8 MB. Scans and photos are read on the Atlas server; password-protected files are not supported.")}</p>
          <input id="booking-pdf" type="file" accept="application/pdf,.pdf,image/jpeg,image/png,image/webp" disabled={busy} className="mt-3 block w-full text-sm" onChange={(event) => {
            const selected = event.target.files?.[0];
            if (!selected) { setFile(null); return; }
            const photo = ["image/jpeg", "image/png", "image/webp"].includes(selected.type);
            const pdf = selected.name.toLowerCase().endsWith(".pdf");
            if ((!photo && !pdf) || selected.size > (photo ? 8 : 5) * 1024 * 1024) {
              event.target.value = ""; setFile(null); setResult({ ok: false, reason: "unsupported", message: t("Choose a PDF up to 5 MB or a JPEG, PNG or WebP photo up to 8 MB.") }); return;
            }
            setFile(selected); setResult(null);
          }} />
          {file && <button className="mt-2 text-sm underline" disabled={busy} onClick={() => { setFile(null); const input = document.getElementById("booking-pdf") as HTMLInputElement | null; if (input) input.value = ""; }}>{t("Remove file")}</button>}
        </div>}
        <p className="mt-4 text-xs text-muted-foreground">{t("The original text, PDF or photo is not saved. Keep your booking confirmations.")}</p>

        <p className="mt-8 flex gap-2 text-sm text-muted-foreground"><ShieldCheck className="size-4 shrink-0" /> {t(" Atlas never invents a booking. A plan you state stays tentative until there is evidence to confirm it.")}</p>
      </div>
    </div>
  );
}
