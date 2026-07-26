"use server";

import { cookies } from "next/headers";
import { revalidatePath } from "next/cache";

import {
  ACTIVE_SCHOOL_COOKIE,
  requirePortalContext,
} from "@/lib/server/portal-context";

export async function selectActiveSchool(formData: FormData): Promise<void> {
  const requestedSchoolId = formData.get("school_id");
  if (typeof requestedSchoolId !== "string") {
    throw new Error("A school must be selected.");
  }

  const context = await requirePortalContext();
  const allowed = context.memberships.some(
    (membership) => membership.school.id === requestedSchoolId,
  );
  if (!allowed) {
    throw new Error("You do not have an active membership for that school.");
  }

  (await cookies()).set(ACTIVE_SCHOOL_COOKIE, requestedSchoolId, {
    httpOnly: true,
    secure: process.env.NODE_ENV === "production",
    sameSite: "lax",
    path: "/portal",
    maxAge: 8 * 60 * 60,
  });
  revalidatePath("/portal", "layout");
}
