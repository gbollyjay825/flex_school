import Link from "next/link";

export default function AuthenticationErrorPage() {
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
            color: "#b42318",
            fontSize: 12,
            fontWeight: 800,
            letterSpacing: "0.08em",
          }}
        >
          SIGN-IN NOT COMPLETED
        </p>
        <h1>We could not complete your sign-in</h1>
        <p>
          Your portal session was not created. Try again; if the problem
          continues, contact your school administrator.
        </p>
        <p>
          <a href="/auth/login?returnTo=%2Fportal">Try again</a>
          {" · "}
          <Link href="/">Return to FlexSchools</Link>
        </p>
      </section>
    </main>
  );
}
