import { useEffect, useState } from "react";
import { t } from "@/lib/atlas/i18n";
import { MAX_NOTES, saveTripNotes, tripNotes } from "@/lib/atlas/storage";

/** Free-form notes for the trip in this browser. Kept in browser storage only, never sent to Atlas. */
export function TripNotes() {
  const [text, setText] = useState("");
  // Read after mount: the server render has no browser storage to read from.
  useEffect(() => { setText(tripNotes()); }, []);
  return (
    <section className="mx-5 mt-10 pb-10 md:mx-10" aria-label={t("Notes")}>
      <label htmlFor="trip-notes" className="eyebrow">{t("Notes")}</label>
      <textarea
        id="trip-notes"
        rows={4}
        maxLength={MAX_NOTES}
        value={text}
        placeholder={t("For example: meeting address, what to bring, who to call")}
        className="mt-2 w-full rounded-xl border border-border bg-background p-3 text-sm"
        onChange={(event) => { setText(event.target.value); saveTripNotes(event.target.value); }}
      />
      <p className="mt-2 text-xs text-muted-foreground">{t("Notes are saved as you type and kept in this browser only, unencrypted. Do not write passwords or codes here.")}</p>
    </section>
  );
}
