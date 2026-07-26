import Link from "next/link";
import { redirect } from "next/navigation";

import {
  type InvitationAcceptanceState,
  INVITATION_ACCEPTANCE_PATH,
  invitationAcceptancePath,
  normalizeInvitationAcceptanceState,
  normalizeInvitationToken,
  normalizeRequestId,
} from "@/lib/invitations";
import { authLoginPath } from "@/lib/navigation";
import { getAuth0 } from "@/lib/server/auth0";

import { acceptInvitationAction } from "./actions";

interface PageProps {
  searchParams: Promise<{
    request_id?: string | string[];
    state?: string | string[];
    token?: string | string[];
  }>;
}

const stateContent: Record<
  InvitationAcceptanceState,
  { heading: string; message: string }
> = {
  api_unavailable: {
    heading: "FlexSchools is temporarily unavailable",
    message:
      "Your invitation has not been changed. Wait a moment, then try again.",
  },
  conflict: {
    heading: "This invitation is no longer pending",
    message:
      "It may already have been accepted or revoked. Ask your school administrator if you still need access.",
  },
  expired: {
    heading: "This invitation has expired",
    message:
      "Ask your school administrator to resend the invitation before trying again.",
  },
  identity_mismatch: {
    heading: "This invitation belongs to a different account",
    message:
      "Sign out, then reopen the invitation email and sign in with the email address that received it.",
  },
  invalid: {
    heading: "This invitation link is not valid",
    message:
      "Use the complete link from your invitation email or ask your school administrator to resend it.",
  },
  session_expired: {
    heading: "Your sign-in session has expired",
    message: "Sign in again before accepting this invitation.",
  },
  unexpected: {
    heading: "The invitation could not be accepted",
    message:
      "Your invitation has not been changed. Try again or contact your school administrator.",
  },
};

export default async function InvitationAcceptancePage({
  searchParams,
}: PageProps) {
  const params = await searchParams;
  const token = normalizeInvitationToken(params.token);
  const state =
    normalizeInvitationAcceptanceState(params.state) ??
    (token ? null : "invalid");
  const requestId = normalizeRequestId(params.request_id);
  const returnTo = token
    ? invitationAcceptancePath(token)
    : `${INVITATION_ACCEPTANCE_PATH}?state=invalid`;
  const session = await getAuth0().getSession();
  if (!session) {
    redirect(authLoginPath(returnTo));
  }

  const content = state
    ? stateContent[state]
    : {
        heading: "Accept your school invitation",
        message:
          "Confirm to activate your FlexSchools membership. Use only an invitation sent directly to your email address.",
      };
  const canSubmit =
    Boolean(token) &&
    (state === null ||
      state === "api_unavailable" ||
      state === "session_expired" ||
      state === "unexpected");
  const action = token
    ? acceptInvitationAction.bind(null, token)
    : undefined;

  return (
    <main
      style={{
        minHeight: "100dvh",
        display: "grid",
        placeItems: "center",
        padding: "24px",
        background: "#f7f4ec",
        color: "#0b1533",
      }}
    >
      <section
        aria-labelledby="invitation-heading"
        style={{
          width: "min(100%, 560px)",
          background: "#ffffff",
          border: "1px solid #d8dce7",
          borderRadius: 16,
          padding: "clamp(24px, 5vw, 40px)",
          boxShadow: "0 20px 50px rgba(11, 21, 51, 0.08)",
        }}
      >
        <p
          style={{
            color: state ? "#9b2c23" : "#315fd5",
            fontSize: 12,
            fontWeight: 800,
            letterSpacing: "0.08em",
          }}
        >
          SCHOOL INVITATION
        </p>
        <h1 id="invitation-heading">{content.heading}</h1>
        <p aria-live="polite">{content.message}</p>

        {requestId ? (
          <p style={{ color: "#52607a", fontSize: 14 }}>
            Support reference: <code>{requestId}</code>
          </p>
        ) : null}

        {canSubmit && action ? (
          <form action={action} style={{ marginTop: 24 }}>
            <button
              type="submit"
              style={{
                minHeight: 44,
                border: 0,
                borderRadius: 8,
                padding: "0 20px",
                background: "#315fd5",
                color: "#ffffff",
                cursor: "pointer",
                fontWeight: 700,
              }}
            >
              Accept invitation
            </button>
          </form>
        ) : null}

        <p style={{ marginTop: 24 }}>
          {state === "identity_mismatch" ? (
            <>
              <a href="/auth/logout">Sign out</a>
              {" · "}
            </>
          ) : null}
          {state === "session_expired" && token ? (
            <>
              <a href={authLoginPath(invitationAcceptancePath(token))}>
                Sign in again
              </a>
              {" · "}
            </>
          ) : null}
          <Link href="/">Return to FlexSchools</Link>
        </p>
      </section>
    </main>
  );
}
