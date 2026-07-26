import type { Metadata } from "next";
import { ArrowRight, ShieldCheck } from "lucide-react";
import { Brand } from "@/components/brand";
import { getLoginHref, sanitizeReturnPath } from "@/lib/auth/return-path";

export const metadata: Metadata = { title: "Operator sign in" };
export const dynamic = "force-dynamic";

export default async function LoginPage({
  searchParams,
}: {
  searchParams: Promise<{ reason?: string; next?: string }>;
}) {
  const { reason, next } = await searchParams;
  const returnPath = sanitizeReturnPath(next);
  return (
    <main className="loginPage">
      <section className="loginEditorial">
        <Brand />
        <div className="loginStatement">
          <p className="eyebrow eyebrowLight">FlexSchools network</p>
          <h1>Steward the platform<br />with clear authority.</h1>
          <p>
            A quiet, accountable workspace for the people who keep schools,
            identities and access policy in good order.
          </p>
        </div>
        <div className="loginPrinciples">
          <span>01</span><p><strong>Least privilege</strong>Every role exposes only the work it is meant to do.</p>
          <span>02</span><p><strong>Traceable changes</strong>Material actions carry an actor, timestamp and reason.</p>
          <span>03</span><p><strong>School context</strong>Memberships make scope explicit across the network.</p>
        </div>
        <small>Internal platform workspace · Lagos / Abuja</small>
      </section>
      <section className="loginPanel">
        <div className="loginFormWrap">
          <p className="eyebrow">Operator access</p>
          <h2>Sign in to the operator workspace</h2>
          <p className="loginLead">
            Continue through Auth0 Universal Login. MFA and the active platform
            permissions returned by FlexSchools are checked on every request.
          </p>
          {reason === "session" && (
            <p className="loginNotice" role="alert">
              Your session is missing or expired. Sign in again to continue.
            </p>
          )}
          <a className="primaryButton loginButton" href={getLoginHref(returnPath)}>
            Continue securely <ArrowRight size={15} />
          </a>
          <div className="securityNote">
            <ShieldCheck size={17} />
            <p>
              <strong>Auth0-protected session</strong>
              <span>Access and refresh tokens stay encrypted in an HTTP-only server session and are never sent to browser code.</span>
            </p>
          </div>
        </div>
      </section>
    </main>
  );
}
