import Link from "next/link";

export default function NotFound() {
  return (
    <main className="plainState">
      <p className="eyebrow">404 · Not found</p>
      <h1>That record is not in this register.</h1>
      <p>It may have moved, or the identifier may be incomplete.</p>
      <Link className="secondaryButton" href="/">Return to overview</Link>
    </main>
  );
}
