import "server-only";

import type { InvitationAcceptanceState } from "@/lib/invitations";

import { DjangoApiError } from "./django-api";

export interface AcceptanceFailure {
  requestId?: string;
  state: InvitationAcceptanceState;
}

export function invitationFailureFromError(error: unknown): AcceptanceFailure {
  if (!(error instanceof DjangoApiError)) {
    return { state: "unexpected" };
  }

  let state: InvitationAcceptanceState;
  switch (error.code) {
    case "invitation_identity_mismatch":
      state = "identity_mismatch";
      break;
    case "invitation_expired":
      state = "expired";
      break;
    case "invalid_invitation":
    case "validation_error":
      state = "invalid";
      break;
    case "authentication_required":
      state = "session_expired";
      break;
    case "api_unavailable":
      state = "api_unavailable";
      break;
    default:
      if (error.status === 401) {
        state = "session_expired";
      } else if (error.status === 409) {
        state = "conflict";
      } else if (error.status >= 500) {
        state = "api_unavailable";
      } else {
        state = "unexpected";
      }
  }
  return { requestId: error.requestId, state };
}
