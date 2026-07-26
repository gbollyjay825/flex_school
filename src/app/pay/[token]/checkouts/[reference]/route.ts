import { DjangoApiError } from "@/lib/server/django-api";
import { getPublicCheckout } from "@/lib/server/public-payment";

export async function GET(
  _request: Request,
  {
    params,
  }: {
    params: Promise<{ token: string; reference: string }>;
  },
) {
  try {
    const { token, reference } = await params;
    return Response.json(await getPublicCheckout(token, reference), {
      headers: { "Cache-Control": "no-store" },
    });
  } catch (error) {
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
          code: "checkout_status_unavailable",
          message: "Payment verification status is temporarily unavailable.",
          details: {},
          request_id: crypto.randomUUID(),
        },
      },
      { status: 503 },
    );
  }
}
