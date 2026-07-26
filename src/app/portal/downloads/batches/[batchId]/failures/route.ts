import { isFamilyOnlyPortalContext } from "@/lib/portal-permissions";
import {
  portalDownloadForbidden,
  servePortalSchoolDownload,
} from "@/lib/server/portal-download";
import { requirePortalContext } from "@/lib/server/portal-context";

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;

export async function GET(
  _request: Request,
  context: { params: Promise<{ batchId: string }> },
) {
  const { batchId } = await context.params;
  if (!UUID.test(batchId)) return new Response("Not found", { status: 404 });
  const portalContext = await requirePortalContext();
  if (isFamilyOnlyPortalContext(portalContext)) {
    return portalDownloadForbidden(
      "Invoice batch exports are not available to guardian accounts.",
    );
  }
  return servePortalSchoolDownload({
    filename: `invoice-batch-${batchId}-failures.csv`,
    permission: "school.invoices.read",
    suffix: `/invoice-batches/${batchId}/failures.csv`,
  });
}
