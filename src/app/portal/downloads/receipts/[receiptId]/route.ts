import { servePortalSchoolDownload } from "@/lib/server/portal-download";

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;

function receiptFilename(receiptId: string, contentType: string): string {
  const extension =
    contentType === "image/png"
      ? "png"
      : contentType === "image/jpeg"
        ? "jpg"
        : "bin";
  return `receipt-${receiptId}.${extension}`;
}

export async function GET(
  request: Request,
  context: { params: Promise<{ receiptId: string }> },
) {
  const { receiptId } = await context.params;
  if (!UUID.test(receiptId)) return new Response("Not found", { status: 404 });

  const disposition =
    new URL(request.url).searchParams.get("download") === "1"
      ? "attachment"
      : "inline";
  return servePortalSchoolDownload({
    disposition,
    filename: (contentType) => receiptFilename(receiptId, contentType),
    permission: "school.payments.read",
    suffix: `/receipts/${receiptId}/file`,
  });
}
