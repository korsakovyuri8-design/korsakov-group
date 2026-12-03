//
// Production handoff for atlas.korsakovgroup.com on server1.
//
// @lovable.dev/vite-tanstack-config owns the TanStack/Vite/Tailwind
// integration. Native Vite options are passed through `vite`.
//
import { defineConfig } from "@lovable.dev/vite-tanstack-config";
import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { validatePrivacyPolicy, requirePublishedPrivacy, checkPrivacyRetention, checkPrivacyServices } from "./src/lib/privacy/config.mjs";

function readPublicPolicy() {
  const file = process.env["ATLAS_PRIVACY_POLICY_FILE"];
  let input: unknown;
  if (file) {
    try { input = JSON.parse(readFileSync(file, "utf8")); }
    catch { throw new Error("Privacy policy: configuration could not be read or parsed"); }
  }
  const config = validatePrivacyPolicy(input);
  checkPrivacyServices(config, process.env);
  const required = process.env["ATLAS_PRIVACY_REQUIRE_PUBLISHED"];
  if (required && required !== "true" && required !== "false") {
    throw new Error("Privacy policy: ATLAS_PRIVACY_REQUIRE_PUBLISHED must be true or false");
  }
  if (required === "true") {
    requirePublishedPrivacy(config);
    checkPrivacyRetention(config, process.env["HOTELBOT_ATLAS_SESSION_TTL_SECONDS"]);
  }
  return config;
}

const privacyBuildConfig = readPublicPolicy();

const revenueBuildConfig = {
  VITE_ATLAS_AFFILIATE_KIWITAXI_URL:
    process.env["VITE_ATLAS_AFFILIATE_KIWITAXI_URL"] ?? "",
  VITE_ATLAS_AFFILIATE_KIWITAXI_MNE_URL:
    process.env["VITE_ATLAS_AFFILIATE_KIWITAXI_MNE_URL"] ?? "",
  VITE_ATLAS_AFFILIATE_KIWITAXI_UZ_URL:
    process.env["VITE_ATLAS_AFFILIATE_KIWITAXI_UZ_URL"] ?? "",
  VITE_ATLAS_AFFILIATE_DISCOVERCARS_URL:
    process.env["VITE_ATLAS_AFFILIATE_DISCOVERCARS_URL"] ?? "",
  VITE_ATLAS_AFFILIATE_VIATOR_URL:
    process.env["VITE_ATLAS_AFFILIATE_VIATOR_URL"] ?? "",
  VITE_ATLAS_CONCIERGE_URL:
    process.env["VITE_ATLAS_CONCIERGE_URL"] ?? "",
};

export default defineConfig({
  vite: {
    plugins: [{
      name: "atlas-privacy-deployment-environment",
      configResolved(config) {
        // RevenuePanel reads import.meta.env before the explicit build fallback.
        // Validate the same resolved Vite values, including dotenv and expansion.
        checkPrivacyServices(privacyBuildConfig, config.env);
        const envDir = config.envDir;
        if (process.env["ATLAS_PRIVACY_REQUIRE_PUBLISHED"] === "true" &&
            typeof envDir === "string" &&
            [".env", ".env.local", `.env.${config.mode}`, `.env.${config.mode}.local`]
              .some((file) => existsSync(join(envDir, file)))) {
          throw new Error("Privacy policy: dotenv files are not allowed in a strict release build; supply the reviewed public build environment explicitly");
        }
      },
    }],
    define: {
      __ATLAS_REVENUE__: JSON.stringify(revenueBuildConfig),
      __ATLAS_PRIVACY__: JSON.stringify(privacyBuildConfig),
    },
  },
  tanstackStart: {
    server: { entry: "server" },
  },
  nitro: {
    preset: "node-server",
  },
});
