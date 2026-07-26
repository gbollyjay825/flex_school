import type { NextRequest } from "next/server";
import { NextResponse } from "next/server";

import {
  authLoginPath,
  isInvitationAcceptancePath,
  isPortalPath,
  safeAuthenticationReturnPath,
} from "@/lib/navigation";
import { buildContentSecurityPolicy } from "@/lib/csp";
import { getAuth0 } from "@/lib/server/auth0";
import {
  getPortalRuntimeConfig,
  hasCompleteAuth0Configuration,
  isPortalTestAuthBypassEnabled,
} from "@/lib/server/env";

type CspContext = {
  policy: string;
  requestHeaders: Headers;
};

function createCspContext(request: NextRequest): CspContext {
  const nonce = Buffer.from(crypto.randomUUID()).toString("base64");
  const policy = buildContentSecurityPolicy(
    nonce,
    process.env.NODE_ENV === "development",
  );
  const requestHeaders = new Headers(request.headers);
  requestHeaders.set("x-nonce", nonce);
  requestHeaders.set("Content-Security-Policy", policy);
  return { policy, requestHeaders };
}

function applyCsp(response: NextResponse, context: CspContext): NextResponse {
  const forwardingResponse = NextResponse.next({
    request: { headers: context.requestHeaders },
  });
  for (const [name, value] of forwardingResponse.headers.entries()) {
    if (
      name === "x-middleware-override-headers" ||
      name.startsWith("x-middleware-request-")
    ) {
      response.headers.set(name, value);
    }
  }
  response.headers.set("Content-Security-Policy", context.policy);
  return response;
}

function nextWithCsp(context: CspContext): NextResponse {
  return applyCsp(NextResponse.next(), context);
}

export async function proxy(request: NextRequest) {
  const csp = createCspContext(request);

  if (isPortalTestAuthBypassEnabled()) {
    return nextWithCsp(csp);
  }

  const pathname = request.nextUrl.pathname;
  const protectedPortalRoute =
    isPortalPath(pathname) || isInvitationAcceptancePath(pathname);

  if (!hasCompleteAuth0Configuration()) {
    if (protectedPortalRoute) {
      return applyCsp(
        NextResponse.redirect(new URL("/auth/configuration", request.url)),
        csp,
      );
    }
    return nextWithCsp(csp);
  }

  if (pathname === "/auth/login") {
    const suppliedReturnTo = request.nextUrl.searchParams.get("returnTo");
    const safeReturnTo = safeAuthenticationReturnPath(suppliedReturnTo);
    if (suppliedReturnTo && suppliedReturnTo !== safeReturnTo) {
      const sanitized = request.nextUrl.clone();
      sanitized.searchParams.set("returnTo", safeReturnTo);
      return applyCsp(NextResponse.redirect(sanitized), csp);
    }
  }

  const auth0 = getAuth0();
  if (protectedPortalRoute) {
    const session = await auth0.getSession(request);
    if (!session) {
      const returnTo = `${pathname}${request.nextUrl.search}`;
      return applyCsp(
        NextResponse.redirect(
          new URL(authLoginPath(returnTo), request.url),
        ),
        csp,
      );
    }
  }

  const response = await auth0.middleware(request);

  if (protectedPortalRoute) {
    const config = getPortalRuntimeConfig();
    try {
      await auth0.getAccessToken(request, response, {
        audience: config.auth0Audience,
      });
    } catch {
      return applyCsp(
        NextResponse.redirect(
          new URL(
            authLoginPath(`${pathname}${request.nextUrl.search}`),
            request.url,
          ),
        ),
        csp,
      );
    }
  }

  return applyCsp(response, csp);
}

export const config = {
  matcher: [
    "/((?!_next/static|_next/image|favicon.ico|icon.png|apple-icon.png|robots.txt|sitemap.xml|.*\\.(?:svg|png|jpg|jpeg|gif|webp)$).*)",
  ],
};
