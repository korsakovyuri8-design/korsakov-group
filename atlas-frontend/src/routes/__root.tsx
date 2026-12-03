import { getSessionGeneration } from "@/lib/atlas/storage";
import { SHARE_BOOTSTRAP_SCRIPT } from "@/lib/atlas/sharing";
import { t, useLanguage, useInitializeLanguage } from "@/lib/atlas/i18n";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  Outlet,
  Link,
  createRootRouteWithContext,
  useRouter,
  HeadContent,
  Scripts,
  useRouterState,
  type ErrorComponentProps,
} from "@tanstack/react-router";
import { useEffect, useSyncExternalStore, type ReactNode } from "react";

import appCss from "../styles.css?url";
import { reportLovableError } from "../lib/lovable-error-reporting";
import {
  AppShell,
  isAtlasPublicRoute,
} from "@/components/atlas/AppShell";
import { ClientOnly } from "@tanstack/react-router";
import { isLive, watchSessionChanges } from "@/lib/atlas/api";
import { prefetchTrips } from "@/lib/atlas/scenario";
import { captureRevenueAttribution } from "@/lib/revenue/attribution";
import { registerAtlasServiceWorker } from "@/lib/pwa/register";

function NotFoundComponent() {
  return (
    <div className="flex min-h-screen items-center justify-center bg-background px-4">
      <div className="max-w-md text-center">
        <h1 className="text-7xl font-bold text-foreground">404</h1>
        <h2 className="mt-4 text-xl font-semibold text-foreground">{t("Page not found")}</h2>
        <p className="mt-2 text-sm text-muted-foreground">
          {t(" The page you're looking for doesn't exist or has been moved. ")}</p>
        <div className="mt-6">
          <Link
            to="/"
            className="inline-flex items-center justify-center rounded-md bg-primary px-4 py-2 text-sm font-medium text-primary-foreground transition-colors hover:bg-primary/90"
          >
            {t(" Go home ")}</Link>
        </div>
      </div>
    </div>
  );
}

function ErrorComponent({ error, reset }: ErrorComponentProps) {
  // Diagnostics are sanitized by reportLovableError.
  const router = useRouter();
  useEffect(() => {
    reportLovableError(error, { boundary: "tanstack_root_error_component" });
  }, [error]);

  return (
    <div className="flex min-h-screen items-center justify-center bg-background px-4">
      <div className="max-w-md text-center">
        <h1 className="text-xl font-semibold tracking-tight text-foreground">
          {t(" This page didn't load ")}</h1>
        <p className="mt-2 text-sm text-muted-foreground">
          {t(" Something went wrong on our end. You can try refreshing or head back home. ")}</p>
        <div className="mt-6 flex flex-wrap justify-center gap-2">
          <button
            onClick={() => {
              router.invalidate();
              reset();
            }}
            className="inline-flex items-center justify-center rounded-md bg-primary px-4 py-2 text-sm font-medium text-primary-foreground transition-colors hover:bg-primary/90"
          >
            {t(" Try again ")}</button>
          <a
            href="/"
            className="inline-flex items-center justify-center rounded-md border border-input bg-background px-4 py-2 text-sm font-medium text-foreground transition-colors hover:bg-accent"
          >
            {t(" Go home ")}</a>
        </div>
      </div>
    </div>
  );
}

export const Route = createRootRouteWithContext<{ queryClient: QueryClient }>()({
  head: () => ({
    meta: [
      { charSet: "utf-8" },
      { name: "viewport", content: "width=device-width, initial-scale=1, viewport-fit=cover" },
      { name: "referrer", content: "no-referrer" },
      { name: "theme-color", content: "#102c39" },
      { title: "Korsakov Atlas" },
      { name: "description", content: t("Your entire trip, understood.") },
    ],
    links: [
      { rel: "manifest", href: "/manifest.webmanifest" },
      { rel: "stylesheet", href: "/fonts/atlas-fonts.css" },
      { rel: "stylesheet", href: appCss },
      { rel: "icon", href: "/favicon.ico?v=atlas-r2d1", type: "image/x-icon" },
      { rel: "icon", href: "/atlas-icon-192.png?v=atlas-r2d1", type: "image/png", sizes: "192x192" },
      { rel: "apple-touch-icon", href: "/apple-touch-icon.png?v=atlas-r2d1", sizes: "180x180" },
    ],
  }),
  loader: ({ context, location }) => isAtlasPublicRoute(location.pathname)
    ? undefined
    : prefetchTrips(context.queryClient),
  shellComponent: RootShell,
  component: RootComponent,
  notFoundComponent: NotFoundComponent,
  errorComponent: ErrorComponent,
});

function RootShell({ children }: { children: ReactNode }) {
  return (
    <html lang="en">
      <head>
        <meta name="referrer" content="no-referrer" />
        <script dangerouslySetInnerHTML={{ __html: SHARE_BOOTSTRAP_SCRIPT }} />
        <HeadContent />
      </head>
      <body>
        {children}
        <Scripts />
      </body>
    </html>
  );
}

function RootComponent() {
  useInitializeLanguage();
  const language = useLanguage();
  const { queryClient } = Route.useRouteContext();
  const sessionGeneration = useSyncExternalStore(
    (notify) => watchSessionChanges(queryClient, notify),
    getSessionGeneration,
    () => 0,
  );
  const path = useRouterState({
    select: (state) => state.location.pathname,
  });
  const publicRoute = isAtlasPublicRoute(path);
  useEffect(() => {
    const labels: Record<string, string> = { "/": "Today", "/trip": "Trip", "/discover": "Discover", "/map": "Map", "/import": "Add to trip", "/profile": "Profile", "/attention": "Needs attention" };
    const label = labels[path] ?? (path.startsWith("/booking/") ? "Booking" : undefined);
    if (label) document.title = `${t(label)} — Korsakov Atlas`;
  }, [language, path]);
  useEffect(() => { captureRevenueAttribution(); }, [path]);
  useEffect(() => { registerAtlasServiceWorker(); }, []);

  return (
    <QueryClientProvider client={queryClient}>
      {/* Required: nested routes render here. Removing <Outlet /> breaks all child routes. */}
      {/* Live trip state is browser-only; public pages remain fully SSR-rendered. */}
      {isLive && !publicRoute
        ? (
          <ClientOnly
            fallback={<div className="min-h-dvh" aria-busy="true" />}
          >
            <AppShell key={`${language}:${sessionGeneration}`}>
              <Outlet />
            </AppShell>
          </ClientOnly>
        )
        : (
          <AppShell key={`${language}:${sessionGeneration}`}>
            <Outlet />
          </AppShell>
        )}
    </QueryClientProvider>
  );
}
