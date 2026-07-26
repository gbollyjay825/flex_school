"use client";

import { useEffect } from "react";

export default function AppError({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  useEffect(() => {
    console.error("Admin route failed", error.digest ?? error.name);
  }, [error]);

  return (
    <main className="plainState" role="alert">
      <p className="eyebrow">Service interruption</p>
      <h1>The live platform data is unavailable.</h1>
      <p>
        No change has been assumed or recorded. Check the Django API and your
        session, then retry this request.
      </p>
      <button className="primaryButton" onClick={reset}>Try again</button>
    </main>
  );
}
