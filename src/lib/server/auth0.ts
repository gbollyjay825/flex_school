import "server-only";

import { Auth0Client } from "@auth0/nextjs-auth0/server";
import { NextResponse } from "next/server";

import { safeAuthenticationReturnPath } from "@/lib/navigation";
import { getPortalRuntimeConfig } from "./env";

let auth0Client: Auth0Client | undefined;

export function getAuth0(): Auth0Client {
  if (auth0Client) return auth0Client;

  const config = getPortalRuntimeConfig();
  auth0Client = new Auth0Client({
    appBaseUrl: config.appBaseUrl,
    domain: config.auth0Domain,
    clientId: config.auth0ClientId,
    clientSecret: config.auth0ClientSecret,
    secret: config.auth0Secret,
    signInReturnToPath: "/portal",
    authorizationParameters: {
      audience: config.auth0Audience,
      scope: "openid profile email offline_access",
    },
    enableAccessTokenEndpoint: false,
    tokenRefreshBuffer: 60,
    onCallback: async (error, context) => {
      if (error) {
        return NextResponse.redirect(new URL("/auth/error", config.appBaseUrl));
      }
      return NextResponse.redirect(
        new URL(
          safeAuthenticationReturnPath(context.returnTo),
          `${config.appBaseUrl}/`,
        ),
      );
    },
    session: {
      rolling: true,
      absoluteDuration: 8 * 60 * 60,
      inactivityDuration: 60 * 60,
      cookie: {
        sameSite: "lax",
        secure: process.env.NODE_ENV === "production",
        path: "/",
      },
    },
  });

  return auth0Client;
}
