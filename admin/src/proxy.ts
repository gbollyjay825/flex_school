import type { NextRequest } from "next/server";
import { NextResponse } from "next/server";
import { getAuth0 } from "@/lib/auth/auth0";
import {
  ADMIN_E2E_ROLE_COOKIE,
  adminE2ESubjectForRole,
} from "@/lib/auth/e2e-contract";
import { buildContentSecurityPolicy } from "@/lib/csp";
import { getAdminEnvironment } from "@/lib/env";
import { sanitizeReturnPath } from "@/lib/auth/return-path";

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
  const path = request.nextUrl.pathname;
  const environment = getAdminEnvironment();

  if (environment.e2eAuthBypassEnabled) {
    const subject = adminE2ESubjectForRole(
      request.cookies.get(ADMIN_E2E_ROLE_COOKIE)?.value,
    );
    if (path.startsWith("/auth/")) {
      const response = NextResponse.redirect(new URL("/login?reason=session", request.url));
      response.cookies.delete(ADMIN_E2E_ROLE_COOKIE);
      return applyCsp(response, csp);
    }
    if (path === "/login") {
      if (subject && request.nextUrl.searchParams.get("reason") !== "session") {
        return applyCsp(
          NextResponse.redirect(
            new URL(
              sanitizeReturnPath(request.nextUrl.searchParams.get("next")),
              request.url,
            ),
          ),
          csp,
        );
      }
      return nextWithCsp(csp);
    }
    if (!subject) {
      const url = new URL("/login", request.url);
      url.searchParams.set("next", sanitizeReturnPath(`${path}${request.nextUrl.search}`));
      url.searchParams.set("reason", "session");
      return applyCsp(NextResponse.redirect(url), csp);
    }
    return nextWithCsp(csp);
  }

  const auth0 = getAuth0();
  const authResponse = await auth0.middleware(request);

  if (path.startsWith("/auth/")) return applyCsp(authResponse, csp);

  const session = await auth0.getSession(request);
  if (path === "/login") {
    if (session && request.nextUrl.searchParams.get("reason") !== "session") {
      return applyCsp(
        NextResponse.redirect(
          new URL(
            sanitizeReturnPath(request.nextUrl.searchParams.get("next")),
            request.url,
          ),
        ),
        csp,
      );
    }
    return applyCsp(authResponse, csp);
  }

  if (!session) {
    const url = new URL("/login", request.url);
    url.searchParams.set("next", sanitizeReturnPath(`${path}${request.nextUrl.search}`));
    url.searchParams.set("reason", "session");
    return applyCsp(NextResponse.redirect(url), csp);
  }

  try {
    await auth0.getAccessToken(request, authResponse, {
      audience: environment.auth0Audience,
    });
  } catch {
    const url = new URL("/login", request.url);
    url.searchParams.set("next", sanitizeReturnPath(`${path}${request.nextUrl.search}`));
    url.searchParams.set("reason", "session");
    return applyCsp(NextResponse.redirect(url), csp);
  }

  return applyCsp(authResponse, csp);
}

export const config = {
  matcher: ["/((?!_next/static|_next/image|favicon.ico|icon.svg|robots.txt).*)"],
};
