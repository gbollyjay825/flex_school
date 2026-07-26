import { NextResponse } from "next/server";

import { publicCheckoutReturnCookieName } from "@/lib/public-payment";
import { DjangoApiError } from "@/lib/server/django-api";
import { initializePublicCheckout } from "@/lib/server/public-payment";

function errorResponse(error: unknown): Response {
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
        code: "checkout_unavailable",
        message: "Paystack checkout could not be started.",
        details: {},
        request_id: crypto.randomUUID(),
      },
    },
    { status: 503 },
  );
}

export async function POST(
  request: Request,
  { params }: { params: Promise<{ token: string }> },
) {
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
  try {
    const { token } = await params;
    const checkout = await initializePublicCheckout(token, idempotencyKey);
    const response = NextResponse.json(checkout, {
      status: 201,
      headers: { "Cache-Control": "no-store" },
    });
    response.cookies.set({
      name: publicCheckoutReturnCookieName(checkout.reference),
      value: token,
      httpOnly: true,
      maxAge: 2 * 60 * 60,
      path: "/payments/callback",
      priority: "high",
      sameSite: "lax",
      secure: process.env.NODE_ENV === "production",
    });
    return response;
  } catch (error) {
    return errorResponse(error);
  }
}
