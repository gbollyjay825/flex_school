import "server-only";

import { DjangoApiError } from "./django-api";
import { portalApiDownload } from "./portal-api";
import { requirePortalContext } from "./portal-context";

const SAFE_CONTENT_TYPES = new Set([
  "application/octet-stream",
  "application/pdf",
  "application/zip",
  "image/jpeg",
  "image/png",
  "text/csv",
  "text/csv; charset=utf-8",
]);

type DownloadDisposition = "attachment" | "inline";
type DownloadFilename = string | ((contentType: string) => string);

function safeFilename(filename: string): string {
  return filename.replace(/[^A-Za-z0-9._-]/g, "_").slice(0, 160);
}

function resolveFilename(
  filename: DownloadFilename,
  contentType: string,
): string {
  return typeof filename === "function" ? filename(contentType) : filename;
}

export function portalDownloadForbidden(message: string): Response {
  const requestId = crypto.randomUUID();
  return Response.json(
    {
      error: {
        code: "permission_denied",
        details: {},
        message,
        request_id: requestId,
      },
    },
    {
      status: 403,
      headers: {
        "Cache-Control": "no-store",
        "X-Request-ID": requestId,
      },
    },
  );
}

export async function servePortalDownload(options: {
  apiPath: `/${string}`;
  disposition?: DownloadDisposition;
  filename: DownloadFilename;
  permission: string;
}): Promise<Response> {
  try {
    const download = await portalApiDownload(
      options.apiPath,
      options.permission,
    );
    const rawType = download.contentType.toLowerCase();
    const contentType = SAFE_CONTENT_TYPES.has(rawType)
      ? rawType
      : "application/octet-stream";
    const filename = resolveFilename(options.filename, contentType);
    return new Response(download.body, {
      headers: {
        "Cache-Control": "private, no-store",
        "Content-Disposition": `${options.disposition ?? "attachment"}; filename="${safeFilename(filename)}"`,
        "Content-Security-Policy": "default-src 'none'; sandbox",
        "Content-Type": contentType,
        "X-Content-Type-Options": "nosniff",
        "X-Request-ID": download.requestId,
      },
    });
  } catch (error) {
    const apiError =
      error instanceof DjangoApiError
        ? error
        : new DjangoApiError({
            code: "download_failed",
            message: "The requested file could not be downloaded.",
            requestId: crypto.randomUUID(),
            status: 500,
          });
    return Response.json(
      {
        error: {
          code: apiError.code,
          details: apiError.details,
          message: apiError.message,
          request_id: apiError.requestId,
        },
      },
      {
        status: apiError.status,
        headers: {
          "Cache-Control": "no-store",
          "X-Request-ID": apiError.requestId,
        },
      },
    );
  }
}

export async function servePortalSchoolDownload(options: {
  disposition?: DownloadDisposition;
  filename: DownloadFilename;
  permission: string;
  suffix: `/${string}`;
}): Promise<Response> {
  const context = await requirePortalContext();
  return servePortalDownload({
    apiPath: `/schools/${context.activeMembership.school.id}${options.suffix}`,
    disposition: options.disposition,
    filename: options.filename,
    permission: options.permission,
  });
}
