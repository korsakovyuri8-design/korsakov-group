/** Public policy values only. Never pass a server environment object here. */
export const POLICY_OPERATOR = Object.freeze({
  name: "IURII KORSAKOV",
  brand: "Korsakov Group",
  email: "yuri@korsakovgroup.com",
});

const TOP_LEVEL_FIELDS = new Set([
  "schemaVersion", "publicationApproved", "effectiveDate", "inactivityTtlSeconds",
  "hosting", "dataRetention", "backupRetention", "externalServicesReviewed", "externalServices",
]);

function object(value, label, keys) {
  if (!value || typeof value !== "object" || Array.isArray(value)) {
    throw new Error(`Privacy policy: ${label} must be an object`);
  }
  if (Object.keys(value).some((key) => !keys.has(key))) {
    // Only the field group is reported; do not echo unexpected secret values.
    throw new Error(`Privacy policy: unexpected fields in ${label}`);
  }
  return value;
}

function text(value, label, maximum = 4000) {
  if (typeof value !== "string" || value.length > maximum || /[\u0000-\u0008\u000b\u000c\u000e-\u001f]/u.test(value)) {
    throw new Error(`Privacy policy: invalid ${label}`);
  }
  return value.trim();
}

function localized(value, label) {
  const input = object(value, label, new Set(["en", "ru"]));
  return { en: text(input.en, `${label}.en`), ru: text(input.ru, `${label}.ru`) };
}

export function draftPrivacyPolicy() {
  return {
    schemaVersion: 1,
    publicationApproved: false,
    effectiveDate: "",
    inactivityTtlSeconds: null,
    hosting: { provider: "", country: "" },
    dataRetention: { en: "", ru: "" },
    backupRetention: { en: "", ru: "" },
    externalServicesReviewed: false,
    externalServices: [{
      id: "osrm",
      name: "OSRM",
      description: {
        en: "When you request a road route, Atlas sends the start and destination coordinates to router.project-osrm.org to calculate a route estimate. The route request does not include your ticket text, booking reference, travel dates or Atlas access key.",
        ru: "Когда вы запрашиваете автомобильный маршрут, Atlas отправляет координаты начала и конца в router.project-osrm.org для расчёта маршрута. Этот запрос не содержит текста билета, номера бронирования, дат поездки или ключа доступа Atlas.",
      },
    }],
  };
}

export function validatePrivacyPolicy(value = draftPrivacyPolicy()) {
  const input = object(value, "policy", TOP_LEVEL_FIELDS);
  if (input.schemaVersion !== 1 || typeof input.publicationApproved !== "boolean" ||
      typeof input.externalServicesReviewed !== "boolean") {
    throw new Error("Privacy policy: invalid schema or approval flags");
  }
  const effectiveDate = text(input.effectiveDate, "effectiveDate", 10);
  if (effectiveDate && (!/^\d{4}-\d{2}-\d{2}$/u.test(effectiveDate) ||
      Number.isNaN(Date.parse(`${effectiveDate}T00:00:00Z`)) ||
      new Date(`${effectiveDate}T00:00:00Z`).toISOString().slice(0, 10) !== effectiveDate)) {
    throw new Error("Privacy policy: effectiveDate must be a real ISO calendar date");
  }
  if (input.inactivityTtlSeconds !== null &&
      (!Number.isSafeInteger(input.inactivityTtlSeconds) || input.inactivityTtlSeconds <= 0)) {
    throw new Error("Privacy policy: inactivityTtlSeconds must be an explicit positive integer or null for a draft");
  }
  const hosting = object(input.hosting, "hosting", new Set(["provider", "country"]));
  if (!Array.isArray(input.externalServices) || input.externalServices.length > 30) {
    throw new Error("Privacy policy: externalServices must be an array");
  }
  const ids = new Set();
  const externalServices = input.externalServices.map((item) => {
    const service = object(item, "externalServices entry", new Set(["id", "name", "description"]));
    const id = text(service.id, "service id", 80);
    if (!/^[a-z0-9][a-z0-9-]*$/u.test(id) || ids.has(id)) {
      throw new Error("Privacy policy: invalid or duplicate service id");
    }
    ids.add(id);
    return { id, name: text(service.name, "service name", 200), description: localized(service.description, "service description") };
  });
  const policy = {
    schemaVersion: 1,
    publicationApproved: input.publicationApproved,
    effectiveDate,
    inactivityTtlSeconds: input.inactivityTtlSeconds,
    hosting: { provider: text(hosting.provider, "hosting provider", 300), country: text(hosting.country, "hosting country", 300) },
    dataRetention: localized(input.dataRetention, "dataRetention"),
    backupRetention: localized(input.backupRetention, "backupRetention"),
    externalServicesReviewed: input.externalServicesReviewed,
    externalServices,
  };
  const pending = [];
  if (!policy.publicationApproved) pending.push("approval");
  if (!policy.effectiveDate) pending.push("effective-date");
  if (policy.inactivityTtlSeconds === null) pending.push("inactivity-period");
  if (!policy.hosting.provider || !policy.hosting.country) pending.push("hosting");
  if (!policy.dataRetention.en || !policy.dataRetention.ru) pending.push("retention-and-deletion");
  if (!policy.backupRetention.en || !policy.backupRetention.ru) pending.push("backups");
  if (!policy.externalServicesReviewed || !ids.has("osrm") || externalServices.some((item) =>
    !item.name || !item.description.en || !item.description.ru)) pending.push("external-services");
  if (policy.publicationApproved && pending.length) {
    throw new Error(`Privacy policy: approval cannot publish incomplete fields (${pending.join(", ")})`);
  }
  return { state: policy.publicationApproved ? "published" : "draft", pending, operator: POLICY_OPERATOR, policy };
}

export function requirePublishedPrivacy(config) {
  if (config.state !== "published") {
    throw new Error(`Privacy policy is a draft (${config.pending.join(", ")})`);
  }
  return config;
}

export function checkPrivacyRetention(config, actualBackendTtl) {
  requirePublishedPrivacy(config);
  const value = typeof actualBackendTtl === "string" ? actualBackendTtl.trim() : "";
  if (!/^\d+$/u.test(value) || !Number.isSafeInteger(Number(value)) || Number(value) <= 0) {
    throw new Error("Privacy policy: an explicit HOTELBOT_ATLAS_SESSION_TTL_SECONDS is required for comparison");
  }
  if (Number(value) !== config.policy.inactivityTtlSeconds) {
    throw new Error("Privacy policy: declared inactivity period does not match HOTELBOT_ATLAS_SESSION_TTL_SECONDS");
  }
  return config;
}

/** Compare only public integration switches; do not serialize the environment. */
export function checkPrivacyServices(config, environment = {}) {
  if (config.state !== "published") return config;
  const enabled = [
    ["kiwitaxi", ["VITE_ATLAS_AFFILIATE_KIWITAXI_URL", "VITE_ATLAS_AFFILIATE_KIWITAXI_MNE_URL", "VITE_ATLAS_AFFILIATE_KIWITAXI_UZ_URL"]],
    ["discovercars", ["VITE_ATLAS_AFFILIATE_DISCOVERCARS_URL"]],
    ["viator", ["VITE_ATLAS_AFFILIATE_VIATOR_URL"]],
    ["concierge", ["VITE_ATLAS_CONCIERGE_URL"]],
  ];
  const declared = new Set(config.policy.externalServices.map((service) => service.id));
  for (const [id, keys] of enabled) {
    if (keys.some((key) => typeof environment[key] === "string" && environment[key].trim()) && !declared.has(id)) {
      throw new Error(`Privacy policy: enabled service ${id} is missing from externalServices`);
    }
  }
  return config;
}
