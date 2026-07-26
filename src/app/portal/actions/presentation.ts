type SearchValues = Record<string, string | string[] | undefined>;

const uuidPattern =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;

export function allowedSearchValue<const T extends readonly string[]>(
  value: string | undefined,
  allowed: T,
): T[number] | undefined {
  return value && allowed.includes(value) ? (value as T[number]) : undefined;
}

export function validUuid(value: string | undefined): string | undefined {
  return value && uuidPattern.test(value) ? value : undefined;
}

export function formatUtcTimestamp(value: string | null): string {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "Unavailable";
  return new Intl.DateTimeFormat("en-GB", {
    dateStyle: "medium",
    timeStyle: "short",
    timeZone: "UTC",
  }).format(date);
}

export function pageHref(
  pathname: string,
  current: SearchValues,
  updates: Record<string, string | null | undefined>,
): string {
  const params = new URLSearchParams();
  for (const [key, raw] of Object.entries(current)) {
    const value = Array.isArray(raw) ? raw[0] : raw;
    if (
      value &&
      key !== "notice" &&
      key !== "error" &&
      key !== "request_id"
    ) {
      params.set(key, value);
    }
  }

  for (const [key, value] of Object.entries(updates)) {
    if (value) {
      params.set(key, value);
    } else {
      params.delete(key);
    }
  }

  const query = params.toString();
  return query ? `${pathname}?${query}` : pathname;
}
