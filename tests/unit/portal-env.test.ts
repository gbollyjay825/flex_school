import { afterEach, describe, expect, it, vi } from "vitest";

vi.mock("server-only", () => ({}));

const validEnvironment = {
  APP_BASE_URL: "https://flexschools.ng",
  AUTH0_AUDIENCE: "https://api.flexschools.ng",
  AUTH0_CLIENT_ID: "client_7D4xs9aKpQ2",
  AUTH0_CLIENT_SECRET: "secret_9wK2pL7rM4sN8qT6",
  AUTH0_DOMAIN: "tenant.eu.auth0.com",
  AUTH0_SECRET:
    "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef",
  DJANGO_API_BASE_URL: "https://api.flexschools.ng",
  NODE_ENV: "production",
} as const;

async function environmentModule() {
  vi.resetModules();
  return import("@/lib/server/env");
}

function configure(
  overrides: Partial<Record<keyof typeof validEnvironment, string>> = {},
): void {
  for (const [name, value] of Object.entries({
    ...validEnvironment,
    ...overrides,
  })) {
    vi.stubEnv(name, value);
  }
}

afterEach(() => {
  vi.unstubAllEnvs();
  delete process.env.NEXT_PUBLIC_DJANGO_API_BASE_URL;
  delete process.env.NEXT_PUBLIC_FLEXSCHOOLS_API_BASE_URL;
  delete process.env.NEXT_PUBLIC_FLEXSCHOOLS_API_TOKEN;
  delete process.env.FLEXSCHOOLS_E2E_AUTH_BYPASS;
});

describe("portal production environment", () => {
  it("accepts a complete live server-only configuration", async () => {
    configure();
    const { getPortalRuntimeConfig } = await environmentModule();

    expect(getPortalRuntimeConfig()).toMatchObject({
      appBaseUrl: "https://flexschools.ng",
      djangoApiBaseUrl: "https://api.flexschools.ng",
    });
  });

  it("rejects browser-exposed API configuration", async () => {
    configure({ NODE_ENV: "development" });
    vi.stubEnv("NEXT_PUBLIC_FLEXSCHOOLS_API_TOKEN", "browser-token");
    const { getPortalRuntimeConfig } = await environmentModule();

    expect(() => getPortalRuntimeConfig()).toThrow(/must remain server-only/i);
  });

  it("rejects placeholder production credentials", async () => {
    configure({ AUTH0_CLIENT_SECRET: "placeholder-client-secret" });
    const { getPortalRuntimeConfig } = await environmentModule();

    expect(() => getPortalRuntimeConfig()).toThrow(/placeholder hosts or credentials/i);
  });

  it("rejects non-TLS production origins", async () => {
    configure({ DJANGO_API_BASE_URL: "http://127.0.0.1:8000" });
    const { getPortalRuntimeConfig } = await environmentModule();

    expect(() => getPortalRuntimeConfig()).toThrow(/must use HTTPS/i);
  });

  it("forbids the E2E authentication bypass in production", async () => {
    configure();
    vi.stubEnv("FLEXSCHOOLS_E2E_AUTH_BYPASS", "1");
    const { getPortalRuntimeConfig } = await environmentModule();

    expect(() => getPortalRuntimeConfig()).toThrow(/must not be defined/i);
  });
});
