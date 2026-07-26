"use server";

import { redirect } from "next/navigation";

import {
  INVITATION_ACCEPTANCE_PATH,
  invitationAcceptancePath,
  normalizeInvitationToken,
} from "@/lib/invitations";
import { authLoginPath } from "@/lib/navigation";
import { getAuth0 } from "@/lib/server/auth0";
import { djangoApiRequest } from "@/lib/server/django-api";
import {
  type AcceptanceFailure,
  invitationFailureFromError,
} from "@/lib/server/invitation-acceptance";

function failurePath(
  token: string,
  failure: AcceptanceFailure,
): string {
  return invitationAcceptancePath(token, {
    requestId: failure.requestId,
    state: failure.state,
  });
}

export async function acceptInvitationAction(
  rawToken: string,
  formData: FormData,
): Promise<never> {
  void formData;
  const token = normalizeInvitationToken(rawToken);
  if (!token) {
    redirect(`${INVITATION_ACCEPTANCE_PATH}?state=invalid`);
  }

  const returnTo = invitationAcceptancePath(token);
  const auth0 = getAuth0();
  let hasSession = false;
  try {
    hasSession = Boolean(await auth0.getSession());
  } catch {
    redirect(failurePath(token, { state: "session_expired" }));
  }
  if (!hasSession) {
    redirect(authLoginPath(returnTo));
  }

  let accessToken: string;
  try {
    accessToken = (await auth0.getAccessToken()).token;
  } catch {
    redirect(failurePath(token, { state: "session_expired" }));
  }

  let failure: AcceptanceFailure | null = null;
  try {
    await djangoApiRequest<unknown>("/auth/invitations/accept", {
      accessToken,
      body: JSON.stringify({ token }),
      method: "POST",
    });
  } catch (error) {
    failure = invitationFailureFromError(error);
  }

  if (failure) {
    redirect(failurePath(token, failure));
  }
  redirect("/portal");
}
