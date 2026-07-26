import { FLEXFEES_HANDOFF_URL } from "@/lib/flexfees";
import { DjangoApiError } from "@/lib/server/django-api";
import { createFlexFeesHandoff } from "@/lib/server/public-payment";

type RouteContext = { params: Promise<{ token: string }> };

function handoffError(error: unknown): Response {
  if (error instanceof DjangoApiError) {
    return Response.json(
      {
        error: {
          code: error.code,
          message: error.message,
          details: error.details,
          request_id: error.requestId,
        },
      },
      { status: error.status },
    );
  }
  return Response.json(
    {
      error: {
        code: "flexfees_handoff_unavailable",
        message: "The FlexFees handoff is temporarily unavailable.",
        details: {},
        request_id: crypto.randomUUID(),
      },
    },
    { status: 503 },
  );
}

async function createHandoff(
  idempotencyKey: string,
  { params }: RouteContext,
): Promise<{ url: "https://flexfees.lsq.app/" } | Response> {
  try {
    const { token } = await params;
    return await createFlexFeesHandoff(token, idempotencyKey);
  } catch (error) {
    return handoffError(error);
  }
}

export async function GET(_request: Request, context: RouteContext) {
  const result = await createHandoff(
    `browser-handoff-${crypto.randomUUID()}`,
    context,
  );
  if (result instanceof Response) return result;
  if (result.url !== FLEXFEES_HANDOFF_URL) {
    return Response.json(
      {
        error: {
          code: "invalid_handoff_destination",
          message: "The FlexFees handoff destination is invalid.",
          details: {},
          request_id: crypto.randomUUID(),
        },
      },
      { status: 502 },
    );
  }
  return new Response(null, {
    status: 303,
    headers: {
      "Cache-Control": "no-store",
      Location: FLEXFEES_HANDOFF_URL,
      "Referrer-Policy": "no-referrer",
    },
  });
}

export async function POST(request: Request, context: RouteContext) {
  const idempotencyKey = request.headers.get("Idempotency-Key") ?? "";
  if (!/^[\x21-\x7e]{1,200}$/.test(idempotencyKey)) {
    return Response.json(
      {
        error: {
          code: "idempotency_key_required",
          message: "A valid Idempotency-Key header is required.",
          details: {},
          request_id: crypto.randomUUID(),
        },
      },
      { status: 422 },
    );
  }
  const result = await createHandoff(idempotencyKey, context);
  if (result instanceof Response) return result;
  return Response.json(result, {
    status: 201,
    headers: {
      "Cache-Control": "no-store",
      "Referrer-Policy": "no-referrer",
    },
  });
}
