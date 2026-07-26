import "server-only";

import { headers } from "next/headers";

import { getPortalRuntimeConfig } from "./env";
import { emitServerLog, serverErrorFields } from "./structured-logging";

const API_PREFIX = "/api/v1";
const REQUEST_ID_PATTERN = /^[\x20-\x7e]{1,100}$/;

export interface DjangoErrorEnvelope {
  error: {
    code: string;
    message: string;
    details: unknown;
    request_id: string;
  };
}

export class DjangoApiError extends Error {
  readonly code: string;
  readonly details: unknown;
  readonly requestId: string;
  readonly status: number;

  constructor(options: {
    code: string;
    details?: unknown;
    message: string;
    requestId: string;
    status: number;
  }) {
    super(options.message);
    this.name = "DjangoApiError";
    this.code = options.code;
    this.details = options.details ?? {};
    this.requestId = options.requestId;
    this.status = options.status;
  }
}

export interface DjangoApiRequestOptions extends Omit<RequestInit, "headers"> {
  accessToken: string;
  headers?: Record<string, string>;
  idempotencyKey?: string;
  schoolId?: string;
}

export type DjangoPublicApiRequestOptions = Omit<
  DjangoApiRequestOptions,
  "accessToken" | "schoolId"
>;

export interface DjangoDownload {
  body: ArrayBuffer;
  contentType: string;
  requestId: string;
}

function validRequestId(candidate: string | null): string {
  return candidate && REQUEST_ID_PATTERN.test(candidate)
    ? candidate
    : crypto.randomUUID();
}

function isErrorEnvelope(value: unknown): value is DjangoErrorEnvelope {
  if (!value || typeof value !== "object" || !("error" in value)) return false;
  const error = (value as { error?: unknown }).error;
  return Boolean(
    error &&
      typeof error === "object" &&
      "code" in error &&
      typeof (error as { code: unknown }).code === "string" &&
      "message" in error &&
      typeof (error as { message: unknown }).message === "string" &&
      "request_id" in error &&
      typeof (error as { request_id: unknown }).request_id === "string",
  );
}

async function performDjangoApiRequest<T>(
  path: `/${string}`,
  options: DjangoApiRequestOptions | DjangoPublicApiRequestOptions,
  accessToken?: string,
): Promise<T> {
  if (path.startsWith("//") || path.includes("://")) {
    throw new Error("Django API path must be relative to /api/v1.");
  }

  const incomingHeaders = await headers();
  const requestId = validRequestId(incomingHeaders.get("x-request-id"));
  const config = getPortalRuntimeConfig();
  const url = new URL(`${API_PREFIX}${path}`, `${config.djangoApiBaseUrl}/`);
  const {
    accessToken: _optionAccessToken,
    headers: suppliedHeaders,
    idempotencyKey,
    schoolId,
    ...requestInit
  } = options as DjangoApiRequestOptions;
  void _optionAccessToken;
  const method = (requestInit.method ?? "GET").toUpperCase();
  const requestHeaders = new Headers(suppliedHeaders);

  requestHeaders.set("Accept", "application/json");
  if (accessToken) {
    requestHeaders.set("Authorization", `Bearer ${accessToken}`);
  }
  requestHeaders.set("X-Request-ID", requestId);
  if (schoolId) {
    requestHeaders.set("X-School-ID", schoolId);
  }
  if (idempotencyKey) {
    requestHeaders.set("Idempotency-Key", idempotencyKey);
  }
  if (requestInit.body && !(requestInit.body instanceof FormData)) {
    requestHeaders.set("Content-Type", "application/json");
  }

  let response: Response;
  try {
    response = await fetch(url, {
      ...requestInit,
      headers: requestHeaders,
      cache: requestInit.cache ?? "no-store",
      signal: requestInit.signal ?? AbortSignal.timeout(10_000),
    });
  } catch (error) {
    emitServerLog("error", "django_api_request_failed", {
      ...serverErrorFields(error),
      error_code: "api_unavailable",
      method,
      request_id: requestId,
      status_code: 503,
    });
    throw new DjangoApiError({
      code: "api_unavailable",
      message: "The school service is temporarily unavailable.",
      requestId,
      status: 503,
    });
  }

  const responseRequestId = validRequestId(
    response.headers.get("x-request-id") ?? requestId,
  );
  const contentType = response.headers.get("content-type") ?? "";
  let payload: unknown = null;
  if (contentType.includes("application/json")) {
    try {
      payload = (await response.json()) as unknown;
    } catch (error) {
      emitServerLog("error", "django_api_response_invalid", {
        ...serverErrorFields(error),
        error_code: "invalid_api_response",
        method,
        request_id: responseRequestId,
        status_code: response.status,
      });
      throw new DjangoApiError({
        code: "invalid_api_response",
        message: "The school service returned an unreadable response.",
        requestId: responseRequestId,
        status: 502,
      });
    }
  }

  if (!response.ok) {
    if (isErrorEnvelope(payload)) {
      const errorRequestId = validRequestId(
        payload.error.request_id || responseRequestId,
      );
      emitServerLog(
        response.status >= 500 ? "error" : "warning",
        "django_api_request_rejected",
        {
          error_code: payload.error.code,
          method,
          request_id: errorRequestId,
          status_code: response.status,
        },
      );
      throw new DjangoApiError({
        code: payload.error.code,
        details: payload.error.details,
        message: payload.error.message,
        requestId: errorRequestId,
        status: response.status,
      });
    }

    emitServerLog(
      response.status >= 500 ? "error" : "warning",
      "django_api_request_rejected",
      {
        error_code: "unexpected_api_response",
        method,
        request_id: responseRequestId,
        status_code: response.status,
      },
    );
    throw new DjangoApiError({
      code: "unexpected_api_response",
      message: "The school service returned an unexpected response.",
      requestId: responseRequestId,
      status: response.status,
    });
  }

  return payload as T;
}

export async function djangoApiRequest<T>(
  path: `/${string}`,
  options: DjangoApiRequestOptions,
): Promise<T> {
  return performDjangoApiRequest(path, options, options.accessToken);
}

export async function djangoPublicApiRequest<T>(
  path: `/${string}`,
  options: DjangoPublicApiRequestOptions = {},
): Promise<T> {
  return performDjangoApiRequest(path, options);
}

export async function djangoApiDownload(
  path: `/${string}`,
  options: DjangoApiRequestOptions,
): Promise<DjangoDownload> {
  if (path.startsWith("//") || path.includes("://")) {
    throw new Error("Django API path must be relative to /api/v1.");
  }

  const incomingHeaders = await headers();
  const requestId = validRequestId(incomingHeaders.get("x-request-id"));
  const config = getPortalRuntimeConfig();
  const url = new URL(`${API_PREFIX}${path}`, `${config.djangoApiBaseUrl}/`);
  const requestHeaders = new Headers(options.headers);
  const method = (options.method ?? "GET").toUpperCase();
  requestHeaders.set(
    "Accept",
    "application/json,image/png,image/jpeg,application/pdf,text/csv,application/octet-stream",
  );
  if (options.accessToken) {
    requestHeaders.set("Authorization", `Bearer ${options.accessToken}`);
  }
  requestHeaders.set("X-Request-ID", requestId);
  if (options.schoolId) requestHeaders.set("X-School-ID", options.schoolId);

  let response: Response;
  try {
    response = await fetch(url, {
      method: options.method ?? "GET",
      headers: requestHeaders,
      cache: "no-store",
      signal: options.signal ?? AbortSignal.timeout(30_000),
    });
  } catch (error) {
    emitServerLog("error", "django_api_request_failed", {
      ...serverErrorFields(error),
      error_code: "api_unavailable",
      method,
      request_id: requestId,
      status_code: 503,
    });
    throw new DjangoApiError({
      code: "api_unavailable",
      message: "The school service is temporarily unavailable.",
      requestId,
      status: 503,
    });
  }

  const responseRequestId = validRequestId(
    response.headers.get("x-request-id") ?? requestId,
  );
  if (!response.ok) {
    const contentType = response.headers.get("content-type") ?? "";
    let payload: unknown = null;
    if (contentType.includes("application/json")) {
      try {
        payload = (await response.json()) as unknown;
      } catch (error) {
        emitServerLog("error", "django_api_response_invalid", {
          ...serverErrorFields(error),
          error_code: "invalid_api_response",
          method,
          request_id: responseRequestId,
          status_code: response.status,
        });
        throw new DjangoApiError({
          code: "invalid_api_response",
          message: "The school service returned an unreadable response.",
          requestId: responseRequestId,
          status: 502,
        });
      }
    }
    if (isErrorEnvelope(payload)) {
      const errorRequestId = validRequestId(
        payload.error.request_id || responseRequestId,
      );
      emitServerLog(
        response.status >= 500 ? "error" : "warning",
        "django_api_request_rejected",
        {
          error_code: payload.error.code,
          method,
          request_id: errorRequestId,
          status_code: response.status,
        },
      );
      throw new DjangoApiError({
        code: payload.error.code,
        details: payload.error.details,
        message: payload.error.message,
        requestId: errorRequestId,
        status: response.status,
      });
    }
    emitServerLog(
      response.status >= 500 ? "error" : "warning",
      "django_api_request_rejected",
      {
        error_code: "unexpected_api_response",
        method,
        request_id: responseRequestId,
        status_code: response.status,
      },
    );
    throw new DjangoApiError({
      code: "unexpected_api_response",
      message: "The school service returned an unexpected response.",
      requestId: responseRequestId,
      status: response.status,
    });
  }

  return {
    body: await response.arrayBuffer(),
    contentType:
      response.headers.get("content-type") ?? "application/octet-stream",
    requestId: responseRequestId,
  };
}
