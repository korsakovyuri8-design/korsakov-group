import { createFileRoute } from "@tanstack/react-router";
import type { ReactNode } from "react";
import { Wordmark } from "@/components/atlas/AppShell";
import type { Language } from "@/lib/atlas/i18n";
import { getPrivacyConfig } from "@/lib/privacy/runtime";
import type { PrivacyConfig } from "@/lib/privacy/config.mjs";
import { inactivityDuration, privacyCopy } from "@/lib/privacy/copy";

export function privacyLanguage(search: Record<string, unknown>): { lang: Language } {
  return { lang: search["lang"] === "ru" ? "ru" : "en" };
}

export const Route = createFileRoute("/privacy")({
  validateSearch: privacyLanguage,
  head: ({ match }) => ({
    meta: [
      { title: `${privacyCopy[match.search.lang].title} — Korsakov Atlas` },
      ...(getPrivacyConfig().state === "draft" ? [{ name: "robots", content: "noindex, nofollow" }] : []),
    ],
  }),
  component: PrivacyRoute,
});

function PrivacyRoute() {
  const { lang } = Route.useSearch();
  return <PrivacyPage config={getPrivacyConfig()} language={lang} />;
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return <section className="border-t border-border pt-7">
    <h2 className="font-display text-2xl leading-tight md:text-3xl">{title}</h2>
    <div className="mt-4 space-y-3 text-sm leading-relaxed md:text-base">{children}</div>
  </section>;
}

export function PrivacyPage({ config, language }: { config: PrivacyConfig; language: Language }) {
  const copy = privacyCopy[language];
  const { policy, operator } = config;
  const draft = config.state === "draft";
  const publicText = (value: string) => value || copy.awaiting;
  return <main lang={language} className="min-h-dvh bg-background [overflow-wrap:anywhere]">
    <header className="flex flex-wrap items-center justify-between gap-4 border-b border-border px-5 py-5 md:px-10">
      <a href="/" aria-label={copy.home}><Wordmark /></a>
      <nav aria-label={copy.language} className="flex gap-2 text-sm">
        {(["en", "ru"] as const).map((value) => <a key={value} href={`/privacy?lang=${value}`} lang={value} aria-current={language === value ? "page" : undefined} className="inline-flex min-h-11 items-center rounded-lg border border-border px-3 aria-[current=page]:bg-secondary">{value === "en" ? "English" : "Русский"}</a>)}
      </nav>
    </header>
    <article className="mx-auto max-w-3xl space-y-8 px-5 py-10 md:px-10 md:py-14">
      <div>
        <p className="eyebrow">Korsakov Atlas</p>
        <h1 className="font-display mt-3 text-4xl leading-tight md:text-5xl">{copy.title}</h1>
        <p className="mt-4 text-sm text-muted-foreground">{copy.effective}: {publicText(policy.effectiveDate)}</p>
      </div>
      {draft && <aside role="status" className="rounded-xl border border-attention/50 bg-secondary p-5">
        <h2 className="font-medium">{copy.draftTitle}</h2>
        <p className="mt-2 text-sm leading-relaxed">{copy.draftBody}</p>
        <p className="mt-4 text-sm font-medium">{copy.awaiting}:</p>
        <ul className="mt-2 list-disc space-y-1 pl-5 text-sm">{config.pending.map((key) => <li key={key}>{copy.pending[key] ?? copy.awaiting}</li>)}</ul>
      </aside>}
      <Section title={copy.operatorTitle}>
        <p>{copy.operatorBody}</p>
        <p>{copy.contact}: <a className="underline underline-offset-4" href={`mailto:${operator.email}`}>{operator.email}</a>.</p>
      </Section>
      <Section title={copy.dataTitle}>
        <ul className="space-y-4">{copy.data.map((item) => <li key={item.title}><h3 className="font-medium">{item.title}</h3><p className="mt-1">{item.body}</p></li>)}</ul>
      </Section>
      <Section title={copy.processingTitle}>{copy.processing.map((paragraph) => <p key={paragraph}>{paragraph}</p>)}</Section>
      <Section title={copy.storageTitle}>{copy.storage.map((paragraph) => <p key={paragraph}>{paragraph}</p>)}</Section>
      <Section title={copy.hostingTitle}>
        <dl className="space-y-3">
          <div><dt className="font-medium">{copy.host}</dt><dd>{publicText(policy.hosting.provider)}</dd></div>
          <div><dt className="font-medium">{copy.country}</dt><dd>{publicText(policy.hosting.country)}</dd></div>
        </dl>
      </Section>
      <Section title={copy.servicesTitle}>
        <p>{copy.servicesIntro}</p>
        {draft && !policy.externalServicesReviewed && <p className="text-muted-foreground">{copy.servicesUnverified}</p>}
        <ul className="space-y-4">{policy.externalServices.map((service) => <li key={service.id}><h3 className="font-medium">{service.name}</h3><p className="mt-1 whitespace-pre-line">{service.description[language]}</p></li>)}</ul>
        <p>{copy.links}</p>
      </Section>
      <Section title={copy.securityTitle}>{copy.security.map((paragraph) => <p key={paragraph}>{paragraph}</p>)}</Section>
      <Section title={copy.retentionTitle}>
        <p>{copy.inactivity}: <strong>{policy.inactivityTtlSeconds === null ? copy.awaiting : inactivityDuration(policy.inactivityTtlSeconds, language)}</strong>.</p>
        <p>{copy.expiry}</p>
        <p className="whitespace-pre-line">{publicText(policy.dataRetention[language])}</p>
        <h3 className="pt-2 font-medium">{copy.backups}</h3>
        <p className="whitespace-pre-line">{publicText(policy.backupRetention[language])}</p>
      </Section>
      <Section title={copy.deletionTitle}>{copy.deletion.map((paragraph) => <p key={paragraph}>{paragraph}</p>)}</Section>
      <Section title={copy.contactTitle}>
        <p>{copy.contactBody}</p>
        <p><a className="underline underline-offset-4" href={`mailto:${operator.email}`}>{operator.email}</a></p>
      </Section>
      <footer className="border-t border-border pt-6 text-sm text-muted-foreground"><a className="inline-flex min-h-11 items-center underline underline-offset-4" href="/">{copy.home}</a></footer>
    </article>
  </main>;
}
