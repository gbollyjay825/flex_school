export const INVITATION_ACCEPTANCE_PATH = "/auth/invitations/accept";

const INVITATION_TOKEN_PATTERN = /^[A-Za-z0-9:_-]{32,500}$/;
const REQUEST_ID_PATTERN = /^[\x20-\x7e]{1,100}$/;

export const invitationAcceptanceStates = [
  "api_unavailable",
  "conflict",
  "expired",
  "identity_mismatch",
  "invalid",
  "session_expired",
  "unexpected",
] as const;

export type InvitationAcceptanceState =
  (typeof invitationAcceptanceStates)[number];

export function normalizeInvitationToken(
  value: string | string[] | null | undefined,
): string | null {
  if (typeof value !== "string") return null;
  const token = value.trim();
  return INVITATION_TOKEN_PATTERN.test(token) ? token : null;
}

export function normalizeInvitationAcceptanceState(
  value: string | string[] | null | undefined,
): InvitationAcceptanceState | null {
  if (
    typeof value !== "string" ||
    !invitationAcceptanceStates.includes(
      value as InvitationAcceptanceState,
    )
  ) {
    return null;
  }
  return value as InvitationAcceptanceState;
}

export function normalizeRequestId(
  value: string | string[] | null | undefined,
): string | null {
  return typeof value === "string" && REQUEST_ID_PATTERN.test(value)
    ? value
    : null;
}

export function invitationAcceptancePath(
  token: string,
  options: {
    requestId?: string;
    state?: InvitationAcceptanceState;
  } = {},
): string {
  const normalizedToken = normalizeInvitationToken(token);
  if (!normalizedToken) {
    throw new Error("A valid invitation token is required.");
  }
  const query = new URLSearchParams({ token: normalizedToken });
  if (options.state) query.set("state", options.state);
  const requestId = normalizeRequestId(options.requestId);
  if (requestId) query.set("request_id", requestId);
  return `${INVITATION_ACCEPTANCE_PATH}?${query.toString()}`;
}
