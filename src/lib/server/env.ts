import "server-only";

const REQUIRED_AUTH0_SECRET_HEX_LENGTH = 64;
const PLACEHOLDER_MARKERS = [
  "change_me",
  "changeme",
  "dummy",
  "example",
  "mock",
  "placeholder",
] as const;

export interface PortalRuntimeConfig {
  appBaseUrl: string;
  auth0Audience: string;
  auth0ClientId: string;
  auth0ClientSecret: string;
  auth0Domain: string;
  auth0Secret: string;
  djangoApiBaseUrl: string;
}

let cachedConfig: PortalRuntimeConfig | undefined;

function looksLikePlaceholder(value: string): boolean {
  const normalized = value.toLowerCase();
  return (
    PLACEHOLDER_MARKERS.some((marker) => normalized.includes(marker)) ||
    normalized.endsWith(".invalid") ||
    normalized.endsWith(".test")
  );
}

function rejectPublicApiConfiguration(): void {
  for (const name of [
    "NEXT_PUBLIC_DJANGO_API_BASE_URL",
    "NEXT_PUBLIC_FLEXSCHOOLS_API_BASE_URL",
    "NEXT_PUBLIC_FLEXSCHOOLS_API_TOKEN",
  ]) {
    if (process.env[name]?.trim()) {
      throw new Error(
        "The Django API origin and access tokens must remain server-only.",
      );
    }
  }
}

function required(name: string): string {
  const value = process.env[name]?.trim();
  if (!value) {
    throw new Error(`Missing required portal environment variable: ${name}`);
  }
  return value;
}

function absoluteUrl(
  name: string,
  value: string,
  options: { allowLoopbackHttp?: boolean } = {},
): string {
  let url: URL;
  try {
    url = new URL(value);
  } catch {
    throw new Error(`${name} must be an absolute URL.`);
  }

  const loopback =
    url.hostname === "localhost" ||
    url.hostname === "127.0.0.1" ||
    url.hostname === "::1";
  const secure =
    url.protocol === "https:" ||
    (options.allowLoopbackHttp && loopback && url.protocol === "http:");

  if (!secure || url.username || url.password || url.search || url.hash) {
    throw new Error(
      `${name} must be an HTTPS URL without credentials, query, or fragment.`,
    );
  }

  return url.toString().replace(/\/$/, "");
}

function auth0Domain(value: string): string {
  const normalized = value.replace(/^https?:\/\//, "").replace(/\/$/, "");
  if (
    !/^[a-z0-9.-]+$/i.test(normalized) ||
    normalized.includes("..") ||
    normalized.includes("/")
  ) {
    throw new Error("AUTH0_DOMAIN must be a valid Auth0 host name.");
  }
  return normalized;
}

export function hasCompleteAuth0Configuration(): boolean {
  return [
    "AUTH0_DOMAIN",
    "AUTH0_CLIENT_ID",
    "AUTH0_CLIENT_SECRET",
    "AUTH0_SECRET",
    "AUTH0_AUDIENCE",
    "APP_BASE_URL",
    "DJANGO_API_BASE_URL",
  ].every((name) => Boolean(process.env[name]?.trim()));
}

export function isPortalTestAuthBypassEnabled(): boolean {
  const enabled = process.env.FLEXSCHOOLS_E2E_AUTH_BYPASS === "1";
  if (enabled && process.env.NODE_ENV === "production") {
    throw new Error(
      "FLEXSCHOOLS_E2E_AUTH_BYPASS is forbidden in production.",
    );
  }
  return enabled;
}

export function getPortalRuntimeConfig(): PortalRuntimeConfig {
  rejectPublicApiConfiguration();
  if (cachedConfig) return cachedConfig;

  const auth0Secret = required("AUTH0_SECRET");
  if (
    auth0Secret.length !== REQUIRED_AUTH0_SECRET_HEX_LENGTH ||
    !/^[a-f0-9]+$/i.test(auth0Secret)
  ) {
    throw new Error(
      "AUTH0_SECRET must be a 32-byte, hex-encoded secret (64 hex characters).",
    );
  }

  const config: PortalRuntimeConfig = {
    appBaseUrl: absoluteUrl("APP_BASE_URL", required("APP_BASE_URL"), {
      allowLoopbackHttp: process.env.NODE_ENV !== "production",
    }),
    auth0Audience: required("AUTH0_AUDIENCE"),
    auth0ClientId: required("AUTH0_CLIENT_ID"),
    auth0ClientSecret: required("AUTH0_CLIENT_SECRET"),
    auth0Domain: auth0Domain(required("AUTH0_DOMAIN")),
    auth0Secret,
    djangoApiBaseUrl: absoluteUrl(
      "DJANGO_API_BASE_URL",
      required("DJANGO_API_BASE_URL"),
      { allowLoopbackHttp: true },
    ),
  };

  if (
    process.env.NODE_ENV === "production" &&
    process.env.FLEXSCHOOLS_E2E_AUTH_BYPASS
  ) {
    throw new Error(
      "FLEXSCHOOLS_E2E_AUTH_BYPASS must not be defined in production.",
    );
  }

  if (process.env.NODE_ENV === "production") {
    const appBaseUrl = new URL(config.appBaseUrl);
    const djangoApiBaseUrl = new URL(config.djangoApiBaseUrl);
    if (
      appBaseUrl.protocol !== "https:" ||
      djangoApiBaseUrl.protocol !== "https:"
    ) {
      throw new Error(
        "Production application and Django API URLs must use HTTPS.",
      );
    }
    if (
      [
        appBaseUrl.hostname,
        djangoApiBaseUrl.hostname,
        config.auth0Domain,
        config.auth0ClientId,
        config.auth0ClientSecret,
        config.auth0Audience,
      ].some(looksLikePlaceholder) ||
      /^([a-f0-9])\1{63}$/i.test(config.auth0Secret)
    ) {
      throw new Error(
        "Production configuration must not use placeholder hosts or credentials.",
      );
    }
  }

  cachedConfig = config;
  return config;
}

export function validateProductionPortalEnvironment(): void {
  if (process.env.NODE_ENV !== "production") return;
  getPortalRuntimeConfig();
}
