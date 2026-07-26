export type PageSearchParams = Promise<
  Record<string, string | string[] | undefined>
>;

export function firstSearchValue(
  params: Record<string, string | string[] | undefined>,
  key: string,
): string | undefined {
  const value = params[key];
  return Array.isArray(value) ? value[0] : value;
}

const mutationIdPattern = /^[A-Za-z0-9_-]{8,160}$/;

export function mutationIdForPage(
  params: Record<string, string | string[] | undefined>,
): string {
  const retryMutationId = firstSearchValue(params, "retry_mutation_id");
  return retryMutationId && mutationIdPattern.test(retryMutationId)
    ? retryMutationId
    : crypto.randomUUID();
}

export function portalReturnTo(
  pathname: string,
  params: Record<string, string | string[] | undefined>,
): string {
  const query = new URLSearchParams();
  for (const [key, raw] of Object.entries(params)) {
    const value = Array.isArray(raw) ? raw[0] : raw;
    if (
      value &&
      key !== "notice" &&
      key !== "error" &&
      key !== "request_id" &&
      key !== "retry_mutation_id"
    ) {
      query.set(key, value);
    }
  }
  const suffix = query.toString();
  return suffix ? `${pathname}?${suffix}` : pathname;
}
