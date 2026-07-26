import {
  INVITATION_ACCEPTANCE_PATH,
  invitationAcceptancePath,
  normalizeInvitationToken,
} from "@/lib/invitations";

const DEFAULT_PORTAL_RETURN_PATH = "/portal";
const NAVIGATION_BASE_URL = "https://portal.invalid";

/**
 * Auth0 accepts a returnTo value from the query string. Keep that navigation
 * inside the authenticated portal so a crafted link cannot become an open
 * redirect or bounce a user into an authentication endpoint.
 */
export function safePortalReturnPath(
  candidate: string | null | undefined,
): string {
  if (!candidate || candidate.includes("\\")) {
    return DEFAULT_PORTAL_RETURN_PATH;
  }

  try {
    const base = new URL(NAVIGATION_BASE_URL);
    const resolved = new URL(candidate, base);
    const isPortalPath =
      resolved.pathname === "/portal" ||
      resolved.pathname.startsWith("/portal/");

    if (resolved.origin !== base.origin || !isPortalPath) {
      return DEFAULT_PORTAL_RETURN_PATH;
    }

    return `${resolved.pathname}${resolved.search}`;
  } catch {
    return DEFAULT_PORTAL_RETURN_PATH;
  }
}

export function safeAuthenticationReturnPath(
  candidate: string | null | undefined,
): string {
  if (!candidate || candidate.includes("\\")) {
    return DEFAULT_PORTAL_RETURN_PATH;
  }

  try {
    const base = new URL(NAVIGATION_BASE_URL);
    const resolved = new URL(candidate, base);
    if (resolved.origin !== base.origin) {
      return DEFAULT_PORTAL_RETURN_PATH;
    }
    if (isPortalPath(resolved.pathname)) {
      return `${resolved.pathname}${resolved.search}`;
    }
    if (!isInvitationAcceptancePath(resolved.pathname)) {
      return DEFAULT_PORTAL_RETURN_PATH;
    }
    const tokenValues = resolved.searchParams.getAll("token");
    const token = normalizeInvitationToken(tokenValues[0]);
    if (
      !token ||
      tokenValues.length !== 1 ||
      [...resolved.searchParams.keys()].some((key) => key !== "token")
    ) {
      return `${INVITATION_ACCEPTANCE_PATH}?state=invalid`;
    }
    return invitationAcceptancePath(token);
  } catch {
    return DEFAULT_PORTAL_RETURN_PATH;
  }
}

export function authLoginPath(returnTo = DEFAULT_PORTAL_RETURN_PATH): string {
  const safeReturnTo = safeAuthenticationReturnPath(returnTo);
  return `/auth/login?returnTo=${encodeURIComponent(safeReturnTo)}`;
}

export function isPortalPath(pathname: string): boolean {
  return pathname === "/portal" || pathname.startsWith("/portal/");
}

export function isInvitationAcceptancePath(pathname: string): boolean {
  return pathname === INVITATION_ACCEPTANCE_PATH;
}
