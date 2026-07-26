const UTC_DATE_PATTERN = /^\d{4}-\d{2}-\d{2}$/;
const ONE_DAY_MS = 24 * 60 * 60 * 1000;

export type AuditDateRange = {
  occurredFrom?: string;
  occurredBefore?: string;
  error?: string;
};

function parseUtcDate(value: string): Date | null {
  if (!UTC_DATE_PATTERN.test(value)) return null;
  if (Number(value.slice(0, 4)) < 1) return null;
  const parsed = new Date(`${value}T00:00:00.000Z`);
  return Number.isNaN(parsed.valueOf()) || parsed.toISOString().slice(0, 10) !== value
    ? null
    : parsed;
}

/**
 * Convert inclusive UTC calendar-date filters into the API's half-open UTC range.
 *
 * The end date becomes the following midnight so every instant on that date is
 * included without relying on local timezones or fractional-second precision.
 */
export function buildAuditDateRange(
  dateFrom: string,
  dateTo: string,
): AuditDateRange {
  const normalizedFrom = dateFrom.trim();
  const normalizedTo = dateTo.trim();
  const from = normalizedFrom ? parseUtcDate(normalizedFrom) : null;
  const to = normalizedTo ? parseUtcDate(normalizedTo) : null;

  if (normalizedFrom && !from) {
    return { error: "From date must be a valid UTC calendar date." };
  }
  if (normalizedTo && !to) {
    return { error: "Through date must be a valid UTC calendar date." };
  }
  if (from && to && from > to) {
    return { error: "Through date must be the same as or later than from date." };
  }
  const exclusiveEnd = to ? new Date(to.valueOf() + ONE_DAY_MS) : null;
  if (exclusiveEnd && exclusiveEnd.getUTCFullYear() > 9999) {
    return { error: "Through date is outside the supported UTC date range." };
  }

  return {
    occurredFrom: from?.toISOString(),
    occurredBefore: exclusiveEnd?.toISOString(),
  };
}
