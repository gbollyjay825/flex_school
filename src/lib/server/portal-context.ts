import "server-only";

import { cache } from "react";
import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import { z } from "zod";

import { authLoginPath } from "@/lib/navigation";

import { getAuth0 } from "./auth0";
import { DjangoApiError, djangoApiRequest } from "./django-api";
import { isPortalTestAuthBypassEnabled } from "./env";

export const ACTIVE_SCHOOL_COOKIE = "flexschools_active_school";

const uuidSchema = z.uuid();
const codeListSchema = z.array(z.string().min(1)).default([]);

const authMeSchema = z.object({
  user: z.object({
    id: uuidSchema,
    email: z.email(),
    full_name: z.string().min(1),
    status: z.enum(["invited", "active", "suspended"]),
  }),
  platform: z.object({
    role_codes: codeListSchema,
    permission_codes: codeListSchema,
  }),
  memberships: z.array(
    z.object({
      id: uuidSchema,
      status: z.enum(["invited", "active", "suspended", "revoked"]),
      school: z.object({
        id: uuidSchema,
        name: z.string().min(1),
        slug: z.string().min(1),
        status: z.enum(["draft", "onboarding", "active", "suspended"]),
      }),
      role_codes: codeListSchema,
      permission_codes: codeListSchema,
    }),
  ),
});

export type AuthMe = z.infer<typeof authMeSchema>;
export type PortalMembership = AuthMe["memberships"][number];

export interface PortalContext {
  activeMembership: PortalMembership;
  memberships: PortalMembership[];
  platformPermissionCodes: string[];
  platformRoleCodes: string[];
  user: AuthMe["user"];
}

export type PortalContextResult =
  | { context: PortalContext; state: "ready" }
  | {
      message: string;
      requestId?: string;
      state: "api_unavailable" | "forbidden";
    };

const E2E_AUTH0_SUBJECT = "auth0|portal-e2e";

export async function resolvePortalContext(): Promise<PortalContextResult> {
    const testBypass = isPortalTestAuthBypassEnabled();
    const auth0 = testBypass ? null : getAuth0();
    if (auth0) {
    const session = await auth0.getSession();
    if (!session) redirect(authLoginPath("/portal"));
    }

    let rawAuthMe: unknown;
    try {
      const token = auth0 ? (await auth0.getAccessToken()).token : "";
      rawAuthMe = await djangoApiRequest<unknown>("/auth/me", {
        accessToken: token,
        headers: testBypass
          ? { "X-Test-Auth0-Subject": E2E_AUTH0_SUBJECT }
          : undefined,
        method: "GET",
      });
    } catch (error) {
      if (error instanceof DjangoApiError && error.status === 401) {
        redirect(authLoginPath("/portal"));
      }

      if (error instanceof DjangoApiError && error.status === 403) {
        return {
          message: error.message,
          requestId: error.requestId,
          state: "forbidden",
        };
      }

      return {
        message: "The school service is temporarily unavailable.",
        requestId:
          error instanceof DjangoApiError ? error.requestId : undefined,
        state: "api_unavailable",
      };
    }

    const parsed = authMeSchema.safeParse(rawAuthMe);
    if (!parsed.success) {
      return {
        message: "The school service returned an incompatible user profile.",
        state: "api_unavailable",
      };
    }

    const authMe = parsed.data;
    if (authMe.user.status !== "active") {
      return {
        message: "Your FlexSchools account is not active.",
        state: "forbidden",
      };
    }

    const activeMemberships = authMe.memberships.filter(
      (membership) =>
        membership.status === "active" &&
        membership.school.status === "active",
    );
    if (activeMemberships.length === 0) {
      return {
        message: "You do not have an active school membership.",
        state: "forbidden",
      };
    }

    const preferredSchoolId = (await cookies()).get(ACTIVE_SCHOOL_COOKIE)?.value;
    const activeMembership =
      activeMemberships.find(
        (membership) => membership.school.id === preferredSchoolId,
      ) ?? activeMemberships[0];

    return {
      context: {
        activeMembership,
        memberships: activeMemberships,
        platformPermissionCodes: authMe.platform.permission_codes,
        platformRoleCodes: authMe.platform.role_codes,
        user: authMe.user,
      },
      state: "ready",
    };
}

export const getPortalContext = cache(resolvePortalContext);

export async function requirePortalContext(): Promise<PortalContext> {
  const result = await getPortalContext();
  if (result.state !== "ready") {
    throw new DjangoApiError({
      code: result.state,
      message: result.message,
      requestId: result.requestId ?? crypto.randomUUID(),
      status: result.state === "forbidden" ? 403 : 503,
    });
  }
  return result.context;
}
