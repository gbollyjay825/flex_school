import "server-only";

type LogLevel = "info" | "warning" | "error";
type LogFieldValue = boolean | number | string | null | undefined;

export type ServerLogFields = {
  digest?: LogFieldValue;
  error_code?: LogFieldValue;
  error_type?: LogFieldValue;
  method?: LogFieldValue;
  outcome?: LogFieldValue;
  request_id?: LogFieldValue;
  route?: LogFieldValue;
  route_type?: LogFieldValue;
  router_kind?: LogFieldValue;
  status_code?: LogFieldValue;
};

const SERVICE = "flexschools-portal";
const RELEASE_PATTERN = /^[0-9a-f]{40}$/;
const REQUEST_ID_PATTERN = /^[^\x00-\x1f\x7f]{1,100}$/;
const TOKEN_PATTERN = /^[a-zA-Z0-9_.:/\[\]-]{1,200}$/;
const ALLOWED_FIELDS = new Set<keyof ServerLogFields>([
  "digest",
  "error_code",
  "error_type",
  "method",
  "outcome",
  "request_id",
  "route",
  "route_type",
  "router_kind",
  "status_code",
]);

function safeString(value: unknown, maximumLength = 200): string | undefined {
  if (typeof value !== "string") return undefined;
  const candidate = value.trim();
  if (
    !candidate
    || candidate.length > maximumLength
    || !TOKEN_PATTERN.test(candidate)
  ) {
    return undefined;
  }
  return candidate;
}

export function safeRequestId(value: unknown): string | undefined {
  if (Array.isArray(value)) return safeRequestId(value[0]);
  return typeof value === "string" && REQUEST_ID_PATTERN.test(value)
    ? value
    : undefined;
}

export function serverErrorFields(error: unknown): ServerLogFields {
  const errorType = error instanceof Error
    ? safeString(error.name, 80) ?? "Error"
    : "unknown";
  const digest = (
    typeof error === "object"
    && error !== null
    && "digest" in error
  )
    ? safeString((error as { digest?: unknown }).digest, 200)
    : undefined;

  return {
    error_type: errorType,
    ...(digest ? { digest } : {}),
  };
}

function releaseSha(): string | undefined {
  const candidate = (
    process.env.FLEXSCHOOLS_RELEASE_SHA
    ?? process.env.DEPLOYMENT_VERSION
    ?? ""
  ).trim();
  return RELEASE_PATTERN.test(candidate) ? candidate : undefined;
}

function safeField(
  key: keyof ServerLogFields,
  value: LogFieldValue,
): boolean | number | string | undefined {
  if (value === undefined || value === null) return undefined;
  if (key === "request_id") return safeRequestId(value);
  if (
    key === "router_kind"
    && (value === "App Router" || value === "Pages Router")
  ) {
    return value;
  }
  if (typeof value === "boolean") return value;
  if (typeof value === "number") {
    return Number.isFinite(value) ? value : undefined;
  }
  return safeString(value);
}

export function emitServerLog(
  level: LogLevel,
  event: string,
  fields: ServerLogFields = {},
): void {
  const record: Record<string, boolean | number | string> = {
    timestamp: new Date().toISOString(),
    level,
    service: SERVICE,
    event: safeString(event, 100) ?? "invalid_event",
  };
  const release = releaseSha();
  if (release) record.release_sha = release;

  for (const [rawKey, rawValue] of Object.entries(fields)) {
    const key = rawKey as keyof ServerLogFields;
    if (!ALLOWED_FIELDS.has(key)) continue;
    const value = safeField(key, rawValue);
    if (value !== undefined) record[key] = value;
  }

  const output = `${JSON.stringify(record)}\n`;
  if (level === "error") {
    process.stderr.write(output);
  } else {
    process.stdout.write(output);
  }
}
