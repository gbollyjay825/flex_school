import { servePortalSchoolDownload } from "@/lib/server/portal-download";

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;

export async function GET(
  _request: Request,
  context: { params: Promise<{ exportId: string }> },
) {
  const { exportId } = await context.params;
  if (!UUID.test(exportId)) return new Response("Not found", { status: 404 });
  return servePortalSchoolDownload({
    filename: `flexschools-report-${exportId}.csv`,
    permission: "school.reporting.read",
    suffix: `/reports/exports/${exportId}/download`,
  });
}
