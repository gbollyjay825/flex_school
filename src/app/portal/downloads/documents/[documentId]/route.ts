import { isFamilyOnlyPortalContext } from "@/lib/portal-permissions";
import {
  portalDownloadForbidden,
  servePortalSchoolDownload,
} from "@/lib/server/portal-download";
import { requirePortalContext } from "@/lib/server/portal-context";

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;

export async function GET(
  _request: Request,
  context: { params: Promise<{ documentId: string }> },
) {
  const { documentId } = await context.params;
  if (!UUID.test(documentId)) return new Response("Not found", { status: 404 });
  const portalContext = await requirePortalContext();
  if (isFamilyOnlyPortalContext(portalContext)) {
    return portalDownloadForbidden(
      "Guardian document downloads are unavailable until Django can verify the family relationship for the document.",
    );
  }
  return servePortalSchoolDownload({
    filename: `flexschools-document-${documentId}.pdf`,
    permission: "school.invoices.read",
    suffix: `/billing-documents/${documentId}`,
  });
}
