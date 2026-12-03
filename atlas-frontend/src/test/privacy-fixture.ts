import { draftPrivacyPolicy, type PrivacyPolicy } from "@/lib/privacy/config.mjs";

/** Synthetic test input only. These values are not an operator decision or deployment facts. */
export function publishedPrivacyFixture(): PrivacyPolicy {
  return {
    ...draftPrivacyPolicy(),
    publicationApproved: true,
    effectiveDate: "2026-12-01",
    inactivityTtlSeconds: 172800,
    hosting: { provider: "TEST FIXTURE host", country: "TEST FIXTURE country" },
    dataRetention: { en: "TEST FIXTURE retention statement.", ru: "ТЕСТОВОЕ описание хранения." },
    backupRetention: { en: "TEST FIXTURE backup statement.", ru: "ТЕСТОВОЕ описание резервных копий." },
    externalServicesReviewed: true,
  };
}
