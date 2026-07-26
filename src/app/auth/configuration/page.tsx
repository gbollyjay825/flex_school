import { authLoginPath } from "@/lib/navigation";
import Link from "next/link";

export default function AuthenticationConfigurationPage() {
  return (
    <main
      style={{
        minHeight: "100dvh",
        display: "grid",
        placeItems: "center",
        padding: "24px",
        background: "#f7f4ec",
        color: "#0b1533",
      }}
    >
      <section style={{ width: "min(100%, 560px)" }}>
        <p
          style={{
            color: "#315fd5",
            fontSize: 12,
            fontWeight: 800,
            letterSpacing: "0.08em",
          }}
        >
          AUTHENTICATION UNAVAILABLE
        </p>
        <h1>School sign-in is not configured in this environment</h1>
        <p>
          The public site is available, but the secure portal needs its Auth0
          and Django API configuration before it can accept a sign-in.
        </p>
        <p>
          <a href={authLoginPath("/portal")}>Try sign-in again</a>
          {" · "}
          <Link href="/">Return to FlexSchools</Link>
        </p>
      </section>
    </main>
  );
}
