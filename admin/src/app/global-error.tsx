"use client";

export default function GlobalError({ reset }: { reset: () => void }) {
  return (
    <html lang="en">
      <body>
        <main className="plainState" role="alert">
          <p className="eyebrow">Admin unavailable</p>
          <h1>The operator service could not finish this request.</h1>
          <p>No operation was reported as successful. Retry or contact the on-call operator.</p>
          <button className="primaryButton" onClick={reset}>Retry</button>
        </main>
      </body>
    </html>
  );
}
