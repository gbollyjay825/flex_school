import { describe, expect, it } from "vitest";
import { parseAdminEnvironment } from "./env";

const valid = {
  NODE_ENV: "test",
  FLEXSCHOOLS_DEPLOYMENT_ENV: "test",
  FLEXSCHOOLS_API_BASE_URL: "https://api.flexschools.test/api/v1",
  AUTH0_DOMAIN: "tenant.auth0.test",
  AUTH0_CLIENT_ID: "test-client-id",
  AUTH0_CLIENT_SECRET: "test-client-secret",
  AUTH0_SECRET: "1".repeat(64),
  AUTH0_AUDIENCE: "https://api.flexschools.test",
  APP_BASE_URL: "https://admin.flexschools.test",
};

describe("parseAdminEnvironment", () => {
  it("accepts explicit test configuration", () => {
    const result = parseAdminEnvironment(valid);
    expect(result.deploymentEnvironment).toBe("test");
    expect(result.e2eAuthBypassEnabled).toBe(false);
    expect(result.apiBaseUrl.pathname).toBe("/api/v1");
  });

  it("accepts the admin auth bypass only for an explicit loopback test stack", () => {
    const result = parseAdminEnvironment({
      ...valid,
      FLEXSCHOOLS_API_BASE_URL: "http://127.0.0.1:8510/api/v1",
      APP_BASE_URL: "http://127.0.0.1:3510",
      FLEXSCHOOLS_ADMIN_E2E_AUTH_BYPASS: "1",
    });

    expect(result.e2eAuthBypassEnabled).toBe(true);
  });

  it("refuses test deployment or E2E auth overrides in a production Node runtime", () => {
    expect(() => parseAdminEnvironment({
      ...valid,
      NODE_ENV: "production",
      FLEXSCHOOLS_DEPLOYMENT_ENV: "test",
    })).toThrow(/requires FLEXSCHOOLS_DEPLOYMENT_ENV=production/);
    expect(() => parseAdminEnvironment({
      ...valid,
      NODE_ENV: "production",
      FLEXSCHOOLS_DEPLOYMENT_ENV: "production",
      FLEXSCHOOLS_API_BASE_URL: "https://api.flexschools.ng/api/v1",
      APP_BASE_URL: "https://admin.flexschools.ng",
      FLEXSCHOOLS_ADMIN_E2E_AUTH_BYPASS: "1",
    })).toThrow(/must not be defined in production/);
  });

  it("rejects the admin auth bypass outside a loopback test stack", () => {
    expect(() => parseAdminEnvironment({
      ...valid,
      FLEXSCHOOLS_DEPLOYMENT_ENV: "production",
      FLEXSCHOOLS_API_BASE_URL: "https://api.flexschools.ng/api/v1",
      APP_BASE_URL: "https://admin.flexschools.ng",
      FLEXSCHOOLS_ADMIN_E2E_AUTH_BYPASS: "1",
    })).toThrow(/restricted to loopback test deployments/);
    expect(() => parseAdminEnvironment({
      ...valid,
      FLEXSCHOOLS_ADMIN_E2E_AUTH_BYPASS: "1",
    })).toThrow(/restricted to loopback test deployments/);
  });

  it("requires the exact bypass opt-in value", () => {
    expect(() => parseAdminEnvironment({
      ...valid,
      FLEXSCHOOLS_ADMIN_E2E_AUTH_BYPASS: "true",
    })).toThrow(/explicit value 1/);
  });

  it("rejects insecure production origins", () => {
    expect(() => parseAdminEnvironment({
      ...valid,
      FLEXSCHOOLS_DEPLOYMENT_ENV: "production",
      FLEXSCHOOLS_API_BASE_URL: "http://api.flexschools.ng/api/v1",
    })).toThrow(/must use HTTPS/);
  });

  it("rejects public API origins and tokens", () => {
    expect(() => parseAdminEnvironment({
      ...valid,
      NEXT_PUBLIC_FLEXSCHOOLS_API_BASE_URL: "https://api.flexschools.ng/api/v1",
    })).toThrow(/must never use NEXT_PUBLIC/);
  });

  it("rejects malformed session secrets", () => {
    expect(() => parseAdminEnvironment({ ...valid, AUTH0_SECRET: "short" }))
      .toThrow(/64 hexadecimal characters/);
  });

  it("fails a production runtime before serving when credentials are missing", () => {
    expect(() => parseAdminEnvironment({
      NODE_ENV: "production",
      FLEXSCHOOLS_DEPLOYMENT_ENV: "production",
    })).toThrow(/Invalid FlexSchools Admin environment/);
  });

  it("rejects placeholder production hosts and credentials", () => {
    expect(() => parseAdminEnvironment({
      ...valid,
      FLEXSCHOOLS_DEPLOYMENT_ENV: "production",
      FLEXSCHOOLS_API_BASE_URL: "https://api.example.invalid/api/v1",
      APP_BASE_URL: "https://admin.flexschools.ng",
    })).toThrow(/must not use placeholder/);
  });
});
