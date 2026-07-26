import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { CheckoutActions } from "@/app/pay/[token]/CheckoutActions";

describe("public payment actions", () => {
  it("uses the exact privacy-safe FlexFees destination and disclosure", () => {
    render(
      <CheckoutActions
        initialCheckout={null}
        token="abcdefghijklmnopqrstuvwxyzABCDEFGH"
      />,
    );

    const link = screen.getByRole("link", { name: /continue to flexfees/i });
    expect(link).toHaveAttribute(
      "href",
      "/pay/abcdefghijklmnopqrstuvwxyzABCDEFGH/flexfees",
    );
    expect(link).toHaveAttribute("target", "_blank");
    expect(link).toHaveAttribute("rel", "nofollow noopener noreferrer");
    expect(link).toHaveAttribute(
      "data-external-destination",
      "https://flexfees.lsq.app/",
    );
    expect(link.getAttribute("data-external-destination")).not.toContain("?");
    expect(link.getAttribute("data-external-destination")).not.toContain("#");
    expect(
      screen.getByText(/application, eligibility, approval/i),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/flexschools does not submit an application/i),
    ).toBeInTheDocument();
  });

  it("does not claim success for an initialized checkout", () => {
    render(
      <CheckoutActions
        token="abcdefghijklmnopqrstuvwxyzABCDEFGH"
        initialCheckout={{
          access_code: "access",
          amount_kobo: 125_000,
          authorization_url: "https://checkout.paystack.com/access",
          currency: "NGN",
          initialized_at: "2026-07-26T10:00:00Z",
          reference: "FLEXSCHOOLS.reference",
          status: "initialized",
          succeeded_at: null,
        }}
      />,
    );

    expect(screen.getByText(/waiting for paystack verification/i)).toBeInTheDocument();
    expect(screen.queryByText(/payment confirmed by flexschools/i)).not.toBeInTheDocument();
  });
});
