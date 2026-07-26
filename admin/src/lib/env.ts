import { z } from "zod";

const deploymentEnvironments = ["development", "test", "staging", "production"] as const;
const placeholderMarkers = ["example", "placeholder", "changeme", "dummy", "mock", "localhost"];

function looksLikePlaceholder(value: string): boolean {
  const normalized = value.toLowerCase();
  return placeholderMarkers.some((marker) => normalized.includes(marker))
    || normalized.endsWith(".invalid")
    || normalized.endsWith(".test");
}

const urlSchema = z
  .url()
  .transform((value) => new URL(value))
  .refine((value) => value.username === "" && value.password === "", {
    message: "URLs must not contain credentials.",
  });

const schema = z.object({
  deploymentEnvironment: z.enum(deploymentEnvironments),
  e2eAuthBypassEnabled: z.boolean(),
  apiBaseUrl: urlSchema.refine((value) => value.pathname.replace(/\/$/, "").endsWith("/api/v1"), {
    message: "FLEXSCHOOLS_API_BASE_URL must end in /api/v1.",
  }),
  auth0Domain: z
    .string()
    .trim()
    .min(1)
    .refine((value) => !value.includes("/") && !value.includes(":"), {
      message: "AUTH0_DOMAIN must be a hostname without a scheme or path.",
    }),
  auth0ClientId: z.string().trim().min(8),
  auth0ClientSecret: z.string().min(16),
  auth0Secret: z.string().regex(/^[a-fA-F0-9]{64}$/, "AUTH0_SECRET must be 64 hexadecimal characters."),
  auth0Audience: z.string().trim().min(1),
  appBaseUrl: urlSchema,
});

export type AdminEnvironment = z.infer<typeof schema>;

type EnvironmentSource = Record<string, string | undefined>;

export function parseAdminEnvironment(source: EnvironmentSource): AdminEnvironment {
  if (source.NEXT_PUBLIC_FLEXSCHOOLS_API_BASE_URL || source.NEXT_PUBLIC_FLEXSCHOOLS_API_TOKEN) {
    throw new Error("The API origin and access tokens must never use NEXT_PUBLIC_ variables.");
  }
  if (
    source.NODE_ENV === "production"
    && source.FLEXSCHOOLS_DEPLOYMENT_ENV !== undefined
    && source.FLEXSCHOOLS_DEPLOYMENT_ENV !== "production"
  ) {
    throw new Error(
      "A production Node runtime requires FLEXSCHOOLS_DEPLOYMENT_ENV=production.",
    );
  }
  if (
    source.NODE_ENV === "production"
    && source.FLEXSCHOOLS_ADMIN_E2E_AUTH_BYPASS !== undefined
  ) {
    throw new Error(
      "FLEXSCHOOLS_ADMIN_E2E_AUTH_BYPASS must not be defined in production.",
    );
  }
  if (
    source.FLEXSCHOOLS_ADMIN_E2E_AUTH_BYPASS !== undefined
    && source.FLEXSCHOOLS_ADMIN_E2E_AUTH_BYPASS !== "1"
  ) {
    throw new Error("FLEXSCHOOLS_ADMIN_E2E_AUTH_BYPASS accepts only the explicit value 1.");
  }

  const deploymentEnvironment =
    source.FLEXSCHOOLS_DEPLOYMENT_ENV
    ?? (source.NODE_ENV === "test" ? "test" : source.NODE_ENV === "production" ? "production" : "development");

  const parsed = schema.safeParse({
    deploymentEnvironment,
    e2eAuthBypassEnabled: source.FLEXSCHOOLS_ADMIN_E2E_AUTH_BYPASS === "1",
    apiBaseUrl: source.FLEXSCHOOLS_API_BASE_URL,
    auth0Domain: source.AUTH0_DOMAIN,
    auth0ClientId: source.AUTH0_CLIENT_ID,
    auth0ClientSecret: source.AUTH0_CLIENT_SECRET,
    auth0Secret: source.AUTH0_SECRET,
    auth0Audience: source.AUTH0_AUDIENCE,
    appBaseUrl: source.APP_BASE_URL,
  });

  if (!parsed.success) {
    const summary = parsed.error.issues
      .map((issue) => `${issue.path.join(".") || "environment"}: ${issue.message}`)
      .join("; ");
    throw new Error(`Invalid FlexSchools Admin environment: ${summary}`);
  }

  const value = parsed.data;
  if (value.e2eAuthBypassEnabled) {
    const loopbackHosts = new Set(["127.0.0.1", "localhost", "::1"]);
    if (
      value.deploymentEnvironment !== "test"
      || !loopbackHosts.has(value.apiBaseUrl.hostname)
      || !loopbackHosts.has(value.appBaseUrl.hostname)
    ) {
      throw new Error(
        "The admin E2E authentication bypass is restricted to loopback test deployments.",
      );
    }
  }
  const requiresTls = value.deploymentEnvironment === "production" || value.deploymentEnvironment === "staging";
  if (requiresTls && (value.apiBaseUrl.protocol !== "https:" || value.appBaseUrl.protocol !== "https:")) {
    throw new Error("Staging and production API/application URLs must use HTTPS.");
  }
  if (
    value.deploymentEnvironment === "production"
    && (value.apiBaseUrl.hostname === "localhost" || value.appBaseUrl.hostname === "localhost")
  ) {
    throw new Error("Production URLs must not use localhost.");
  }
  if (value.deploymentEnvironment === "production") {
    const credentialValues = [
      value.apiBaseUrl.hostname,
      value.appBaseUrl.hostname,
      value.auth0Domain,
      value.auth0ClientId,
      value.auth0ClientSecret,
      value.auth0Audience,
    ];
    if (credentialValues.some(looksLikePlaceholder) || /^([a-f0-9])\1{63}$/i.test(source.AUTH0_SECRET ?? "")) {
      throw new Error("Production configuration must not use placeholder hosts or credentials.");
    }
  }

  return value;
}

let cachedEnvironment: AdminEnvironment | undefined;

export function getAdminEnvironment(): AdminEnvironment {
  cachedEnvironment ??= parseAdminEnvironment(process.env);
  return cachedEnvironment;
}
