import "server-only";

import { Auth0Client } from "@auth0/nextjs-auth0/server";
import { getAdminEnvironment } from "@/lib/env";

let client: Auth0Client | undefined;

export function getAuth0(): Auth0Client {
  if (client) return client;

  const env = getAdminEnvironment();
  client = new Auth0Client({
    domain: env.auth0Domain,
    clientId: env.auth0ClientId,
    clientSecret: env.auth0ClientSecret,
    secret: env.auth0Secret,
    appBaseUrl: env.appBaseUrl.origin,
    authorizationParameters: {
      audience: env.auth0Audience,
      scope: "openid profile email offline_access",
    },
    enableAccessTokenEndpoint: false,
    signInReturnToPath: "/",
    tokenRefreshBuffer: 60,
    session: {
      rolling: true,
      absoluteDuration: 60 * 60 * 12,
      inactivityDuration: 60 * 30,
      cookie: {
        secure: env.appBaseUrl.protocol === "https:",
        sameSite: "lax",
        path: "/",
      },
    },
  });
  return client;
}
