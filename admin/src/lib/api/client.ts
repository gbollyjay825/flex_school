import "server-only";

import { headers as nextHeaders } from "next/headers";

import { createClient } from "@/generated/django/client/client.gen";
import {
  emitServerLog,
  safeRequestId,
  serverErrorFields,
} from "@/lib/server-logging";

export type ApiErrorEnvelope = {
  error?: {
    code?: string;
    message?: string;
    details?: Record<string, unknown>;
    request_id?: string;
  };
};

export class AdminApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    message: string,
    readonly requestId: string | null,
    readonly details: Record<string, unknown>,
  ) {
    super(message);
    this.name = "AdminApiError";
  }
}

export type ApiResponseType = "json" | "arrayBuffer" | "text";

export type ApiRequestOptions = RequestInit & {
  responseType?: ApiResponseType;
};

export type ApiRequest = <T>(path: string, options?: ApiRequestOptions) => Promise<T>;

async function getIncomingRequestId(): Promise<string | null> {
  try {
    return (await nextHeaders()).get("x-request-id");
  } catch {
    return null;
  }
}

export function createApiRequest({
  baseUrl,
  getAccessToken,
  getRequestId = getIncomingRequestId,
  getTestAuthSubject,
  fetchImpl = fetch,
  timeoutMs = 10_000,
}: {
  baseUrl: URL;
  getAccessToken: () => Promise<string | null>;
  getRequestId?: () => Promise<string | null>;
  getTestAuthSubject?: () => Promise<string | null>;
  fetchImpl?: typeof fetch;
  timeoutMs?: number;
}): ApiRequest {
  const generatedClient = createClient({
    baseUrl: baseUrl.toString().replace(/\/$/, ""),
    fetch: fetchImpl,
    responseStyle: "fields",
    throwOnError: false,
  });

  return async function request<T>(path: string, options: ApiRequestOptions = {}): Promise<T> {
    const [token, testSubject, originatingRequestId] = await Promise.all([
      getAccessToken(),
      getTestAuthSubject?.() ?? Promise.resolve(null),
      getRequestId(),
    ]);
    const requestId = safeRequestId(originatingRequestId) ?? crypto.randomUUID();
    const {
      responseType = "json",
      method = "GET",
      body,
      headers: inputHeaders,
      signal,
    } = options;
    const headers = new Headers(inputHeaders);
    headers.delete("Authorization");
    headers.delete("X-Test-Auth0-Subject");
    if (!headers.has("Accept")) headers.set("Accept", "application/json");
    if (body && !headers.has("Content-Type")) headers.set("Content-Type", "application/json");
    if ((token && testSubject) || (!token && !testSubject)) {
      emitServerLog("warning", "admin_api_auth_context_invalid", {
        error_code: "admin_auth_context_invalid",
        method: method.toUpperCase(),
        request_id: requestId,
        status_code: 401,
      });
      throw new AdminApiError(
        401,
        "admin_auth_context_invalid",
        "A single server-side admin authentication context is required.",
        requestId,
        {},
      );
    }
    if (testSubject) {
      headers.set("X-Test-Auth0-Subject", testSubject);
    } else {
      headers.set("Authorization", `Bearer ${token}`);
    }
    headers.set("X-Request-ID", requestId);
    let result;
    try {
      result = await generatedClient.request<T, ApiErrorEnvelope, false>({
        url: path,
        method: method.toUpperCase() as "GET" | "POST" | "PATCH" | "PUT" | "DELETE",
        body,
        bodySerializer: null,
        cache: "no-store",
        headers,
        parseAs: responseType,
        signal: signal ?? AbortSignal.timeout(timeoutMs),
      });
    } catch (error) {
      emitServerLog("error", "admin_api_request_failed", {
        ...serverErrorFields(error),
        error_code: "api_unavailable",
        method: method.toUpperCase(),
        request_id: requestId,
        status_code: 503,
      });
      throw new AdminApiError(
        503,
        "api_unavailable",
        "The platform service is temporarily unavailable.",
        requestId,
        {},
      );
    }

    if (result.error !== undefined) {
      const response = result.response;
      const payload = result.error as ApiErrorEnvelope | null;
      if (!response) {
        emitServerLog("error", "admin_api_request_failed", {
          error_code: "api_unavailable",
          method: method.toUpperCase(),
          request_id: requestId,
          status_code: 503,
        });
        throw new AdminApiError(
          503,
          "api_unavailable",
          "The platform service is temporarily unavailable.",
          requestId,
          {},
        );
      }
      const responseRequestId = safeRequestId(
        payload?.error?.request_id ?? response.headers.get("X-Request-ID"),
      ) ?? requestId;
      if (response.ok) {
        emitServerLog("error", "admin_api_response_invalid", {
          error_code: "invalid_api_response",
          method: method.toUpperCase(),
          request_id: responseRequestId,
          status_code: 502,
        });
        throw new AdminApiError(
          502,
          "invalid_api_response",
          "The platform service returned an unreadable response.",
          responseRequestId,
          {},
        );
      }
      const errorCode = payload?.error?.code ?? "api_request_failed";
      emitServerLog(
        response.status >= 500 ? "error" : "warning",
        "admin_api_request_rejected",
        {
          error_code: errorCode,
          method: method.toUpperCase(),
          request_id: responseRequestId,
          status_code: response.status,
        },
      );
      throw new AdminApiError(
        response.status,
        errorCode,
        payload?.error?.message ?? `Admin API request failed (${response.status}).`,
        responseRequestId,
        payload?.error?.details ?? {},
      );
    }

    return result.data as T;
  };
}

export function buildDirectoryQuery(query: {
  cursor?: string;
  q?: string;
  status?: string;
  schoolId?: string;
  userId?: string;
  actorUserId?: string;
  outcome?: string;
  action?: string;
  occurredFrom?: string;
  occurredBefore?: string;
  includeRevoked?: boolean;
  includeArchived?: boolean;
  pageSize?: number;
} = {}): string {
  const parameters = new URLSearchParams();
  if (query.cursor) parameters.set("cursor", query.cursor);
  if (query.q?.trim()) parameters.set("q", query.q.trim());
  if (query.status && query.status !== "all") parameters.set("status", query.status);
  if (query.schoolId) parameters.set("school_id", query.schoolId);
  if (query.userId) parameters.set("user_id", query.userId);
  if (query.actorUserId) parameters.set("actor_user_id", query.actorUserId);
  if (query.outcome && query.outcome !== "all") parameters.set("outcome", query.outcome);
  if (query.action?.trim()) parameters.set("action", query.action.trim());
  if (query.occurredFrom) parameters.set("occurred_from", query.occurredFrom);
  if (query.occurredBefore) parameters.set("occurred_before", query.occurredBefore);
  if (query.includeRevoked) parameters.set("include_revoked", "true");
  if (query.includeArchived) parameters.set("include_archived", "true");
  parameters.set("page_size", String(Math.min(Math.max(query.pageSize ?? 25, 1), 100)));
  return `?${parameters.toString()}`;
}
