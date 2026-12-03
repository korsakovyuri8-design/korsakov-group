// @vitest-environment node
import { describe, expect, it } from "vitest";
import { spawnSync } from "node:child_process";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { checkPrivacyRetention, checkPrivacyServices, draftPrivacyPolicy, requirePublishedPrivacy, validatePrivacyPolicy } from "./config.mjs";
import { publishedPrivacyFixture } from "@/test/privacy-fixture";
import { privacyResponse } from "./runtime";

describe("privacy publication gate", () => {
  it("keeps the default and an otherwise completed but unapproved policy in draft without an invented TTL", () => {
    const empty = validatePrivacyPolicy();
    expect(empty.state).toBe("draft");
    expect(empty.policy.inactivityTtlSeconds).toBeNull();
    expect(() => requirePublishedPrivacy(empty)).toThrow(/draft/);
    const filled = validatePrivacyPolicy({ ...publishedPrivacyFixture(), publicationApproved: false });
    expect(filled.state).toBe("draft");
    expect(filled.pending).toEqual(["approval"]);
  });

  it.each(["hosting", "inactivityTtlSeconds", "dataRetention", "backupRetention", "externalServicesReviewed", "effectiveDate"] as const)("rejects approval with unresolved %s", (key) => {
    const input = { ...publishedPrivacyFixture(), [key]: draftPrivacyPolicy()[key] };
    expect(() => validatePrivacyPolicy(input)).toThrow(/approval cannot publish incomplete/);
  });

  it("rejects invalid calendar dates and undeclared public fields without echoing values", () => {
    expect(() => validatePrivacyPolicy({ ...publishedPrivacyFixture(), effectiveDate: "2026-02-30" })).toThrow(/real ISO/);
    const secret = "do-not-publish-test-secret";
    expect(() => validatePrivacyPolicy({ ...publishedPrivacyFixture(), PRIVATE_API_KEY: secret })).toThrow(/unexpected fields/);
    try { validatePrivacyPolicy({ ...publishedPrivacyFixture(), PRIVATE_API_KEY: secret }); }
    catch (error) { expect(String(error)).not.toContain(secret); }
  });

  it("requires OSRM disclosure even without partner links", () => {
    expect(() => validatePrivacyPolicy({ ...publishedPrivacyFixture(), externalServices: [] })).toThrow(/external-services/);
  });

  it("compares the exact declared inactivity period to an explicit backend value", () => {
    const config = validatePrivacyPolicy(publishedPrivacyFixture());
    expect(checkPrivacyRetention(config, "172800")).toBe(config);
    for (const value of [undefined, "", "365 days", "86400", "-1", "1e6"]) {
      expect(() => checkPrivacyRetention(config, value)).toThrow(/Privacy policy/);
    }
  });

  it.each([
    ["kiwitaxi", "VITE_ATLAS_AFFILIATE_KIWITAXI_URL"],
    ["kiwitaxi", "VITE_ATLAS_AFFILIATE_KIWITAXI_UZ_URL"],
    ["discovercars", "VITE_ATLAS_AFFILIATE_DISCOVERCARS_URL"],
    ["viator", "VITE_ATLAS_AFFILIATE_VIATOR_URL"],
    ["concierge", "VITE_ATLAS_CONCIERGE_URL"],
  ])("requires disclosure for enabled %s service", (id, env) => {
    const fixture = publishedPrivacyFixture();
    const settings = { [env!]: "https://example.invalid/public-link" };
    expect(() => checkPrivacyServices(validatePrivacyPolicy(fixture), settings)).toThrow(/missing/);
    fixture.externalServices.push({ id: id!, name: id!, description: { en: "TEST service", ru: "ТЕСТОВЫЙ сервис" } });
    expect(() => checkPrivacyServices(validatePrivacyPolicy(fixture), settings)).not.toThrow();
  });

  it("enforces the same gate at the deployment CLI and keeps unreadable input out of errors", () => {
    const directory = mkdtempSync(join(tmpdir(), "atlas-privacy-test-"));
    const file = join(directory, "policy.json");
    const run = (ttl = "172800") => spawnSync(process.execPath, [resolve("scripts/check-privacy-policy.mjs"), "--file", file, "--require-published", "--check-retention-env"], {
      cwd: directory, encoding: "utf8", env: { HOTELBOT_ATLAS_SESSION_TTL_SECONDS: ttl },
    });
    try {
      writeFileSync(file, JSON.stringify(draftPrivacyPolicy()));
      expect(run().status).toBe(1);
      writeFileSync(file, JSON.stringify(publishedPrivacyFixture()));
      expect(run().status).toBe(0);
      expect(run("86400").status).toBe(1);
      writeFileSync(file, '{"private_secret":"do-not-echo-cli-value"');
      const broken = run();
      expect(broken.status).toBe(1);
      expect(broken.stderr).not.toContain("do-not-echo-cli-value");
    } finally { rmSync(directory, { recursive: true, force: true }); }
  });

  it("rejects production dotenv files before dependencies can hide an enabled service", () => {
    const directory = mkdtempSync(join(tmpdir(), "atlas-privacy-dotenv-"));
    const file = join(directory, "policy.json");
    writeFileSync(file, JSON.stringify(publishedPrivacyFixture()));
    try {
      for (const name of [".env", ".env.local", ".env.production", ".env.production.local"]) {
        writeFileSync(join(directory, name), "VITE_ATLAS_AFFILIATE_VIATOR_URL=https://example.invalid/hidden-service\n");
        const result = spawnSync(process.execPath, [resolve("scripts/check-privacy-policy.mjs"), "--file", file, "--require-published"], { cwd: directory, encoding: "utf8", env: {} });
        expect(result.status).toBe(1);
        expect(result.stderr).toContain("dotenv files are not allowed");
        expect(result.stderr).not.toContain("hidden-service");
        rmSync(join(directory, name));
      }
    } finally { rmSync(directory, { recursive: true, force: true }); }
  });
});

describe("public privacy HTTP status", () => {
  it("returns a no-store, noindex 503 draft with its review content intact", async () => {
    const response = privacyResponse(new Response("Review draft", { headers: { "Content-Type": "text/html" } }), "/privacy");
    expect(response.status).toBe(503);
    expect(response.headers.get("X-Robots-Tag")).toBe("noindex, nofollow");
    expect(response.headers.get("Cache-Control")).toBe("no-store");
    expect(response.headers.get("Referrer-Policy")).toBe("no-referrer");
    expect(await response.text()).toBe("Review draft");
  });

  it("allows a complete approved fixture to serve 200 without masking genuine route errors", () => {
    const config = validatePrivacyPolicy(publishedPrivacyFixture());
    const published = privacyResponse(new Response("Policy"), "/privacy/", config);
    expect(published.status).toBe(200);
    expect(published.headers.get("X-Robots-Tag")).toBeNull();
    expect(privacyResponse(new Response("Failure", { status: 500 }), "/privacy").status).toBe(500);
    const other = new Response("Trip");
    expect(privacyResponse(other, "/trip")).toBe(other);
  });
});
