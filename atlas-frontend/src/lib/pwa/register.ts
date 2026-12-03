/** The worker caches only a static offline viewer. The app stores its last server snapshot separately on this device. */
export function registerAtlasServiceWorker(): void {
  if (!import.meta.env.PROD || typeof window === "undefined") return;
  if (!("serviceWorker" in navigator) || !window.isSecureContext) return;

  void navigator.serviceWorker.register("/sw.js", {
    scope: "/",
    updateViaCache: "none",
  }).catch(() => {
    // Optional install support must not prevent access to the live planner.
    console.warn("Atlas connection fallback could not be registered.");
  });
}
