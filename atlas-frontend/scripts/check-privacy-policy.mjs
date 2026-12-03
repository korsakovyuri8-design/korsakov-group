#!/usr/bin/env node
import { existsSync, readFileSync } from "node:fs";
import { parseArgs } from "node:util";
import { validatePrivacyPolicy, requirePublishedPrivacy, checkPrivacyRetention, checkPrivacyServices } from "../src/lib/privacy/config.mjs";

try {
  const { values } = parseArgs({ options: {
    file: { type: "string" },
    "require-published": { type: "boolean", default: false },
    "check-retention-env": { type: "boolean", default: false },
  } });
  const file = values.file ?? process.env["ATLAS_PRIVACY_POLICY_FILE"];
  // The release runs this before dependency installation, so keep it Node-only.
  // Deployment supplies the reviewed environment explicitly and excludes dotenv.
  if ((values["require-published"] || values["check-retention-env"]) &&
      [".env", ".env.local", ".env.production", ".env.production.local"].some((path) => existsSync(path))) {
    throw new Error("Privacy policy: production dotenv files are not allowed at the release gate; supply the reviewed public build environment explicitly");
  }
  const config = validatePrivacyPolicy(file ? JSON.parse(readFileSync(file, "utf8")) : undefined);
  checkPrivacyServices(config, process.env);
  if (values["require-published"]) requirePublishedPrivacy(config);
  if (values["check-retention-env"]) checkPrivacyRetention(config, process.env["HOTELBOT_ATLAS_SESSION_TTL_SECONDS"]);
  console.log(JSON.stringify({ status: config.state, pending: config.pending, retentionCompared: values["check-retention-env"] }));
} catch (error) {
  // JSON parse and filesystem messages can include input/path content. Keep those private.
  console.error(error instanceof Error && error.message.startsWith("Privacy policy")
    ? error.message : "Privacy policy: configuration could not be read or parsed");
  process.exitCode = 1;
}
