export type PolicyText = { en: string; ru: string };
export type PrivacyPolicy = {
  schemaVersion: 1;
  publicationApproved: boolean;
  effectiveDate: string;
  inactivityTtlSeconds: number | null;
  hosting: { provider: string; country: string };
  dataRetention: PolicyText;
  backupRetention: PolicyText;
  externalServicesReviewed: boolean;
  externalServices: Array<{ id: string; name: string; description: PolicyText }>;
};
export type PrivacyConfig = {
  state: "draft" | "published";
  pending: string[];
  operator: { name: string; brand: string; email: string };
  policy: PrivacyPolicy;
};
export const POLICY_OPERATOR: Readonly<PrivacyConfig["operator"]>;
export function draftPrivacyPolicy(): PrivacyPolicy;
export function validatePrivacyPolicy(value?: unknown): PrivacyConfig;
export function requirePublishedPrivacy(config: PrivacyConfig): PrivacyConfig;
export function checkPrivacyRetention(config: PrivacyConfig, actualBackendTtl?: string): PrivacyConfig;
export function checkPrivacyServices(config: PrivacyConfig, environment?: Record<string, string | undefined>): PrivacyConfig;
