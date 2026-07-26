import "server-only";

import { isFamilyOnlyPortalContext } from "@/lib/portal-permissions";

import { DjangoApiError } from "./django-api";
import { getInvoices, getStudents } from "./portal-domain";
import { requirePortalContext } from "./portal-context";

const MAX_CURSOR_PAGES = 100;

function denied(resource: "invoice" | "student"): DjangoApiError {
  return new DjangoApiError({
    code: "permission_denied",
    details: { resource },
    message: `The ${resource} is not linked to your guardian account.`,
    requestId: crypto.randomUUID(),
    status: 403,
  });
}

async function linkedStudentIds(): Promise<Set<string>> {
  const ids = new Set<string>();
  const seenCursors = new Set<string>();
  let cursor: string | undefined;
  for (let pageNumber = 0; pageNumber < MAX_CURSOR_PAGES; pageNumber += 1) {
    const page = await getStudents({ cursor });
    for (const student of page.items) ids.add(student.id);
    if (!page.has_more || !page.next_cursor) return ids;
    if (seenCursors.has(page.next_cursor)) break;
    seenCursors.add(page.next_cursor);
    cursor = page.next_cursor;
  }
  throw denied("student");
}

export async function assertFamilyStudentAccess(
  studentId: string,
): Promise<void> {
  const context = await requirePortalContext();
  if (!isFamilyOnlyPortalContext(context)) return;
  if (!(await linkedStudentIds()).has(studentId)) throw denied("student");
}

export async function assertFamilyInvoiceAccess(
  invoiceId: string,
): Promise<void> {
  const context = await requirePortalContext();
  if (!isFamilyOnlyPortalContext(context)) return;

  for (const studentId of await linkedStudentIds()) {
    const seenCursors = new Set<string>();
    let cursor: string | undefined;
    for (let pageNumber = 0; pageNumber < MAX_CURSOR_PAGES; pageNumber += 1) {
      const page = await getInvoices({ cursor, studentId });
      if (page.items.some((invoice) => invoice.id === invoiceId)) return;
      if (!page.has_more || !page.next_cursor) break;
      if (seenCursors.has(page.next_cursor)) break;
      seenCursors.add(page.next_cursor);
      cursor = page.next_cursor;
    }
  }
  throw denied("invoice");
}
