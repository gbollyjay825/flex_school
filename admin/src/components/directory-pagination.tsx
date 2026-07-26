import Link from "next/link";
import { ArrowRight } from "lucide-react";

export function DirectoryPagination({
  nextCursor,
  hasMore,
  parameters,
  cursorParameter = "cursor",
  label = "Directory",
}: {
  nextCursor: string | null;
  hasMore: boolean;
  parameters: Record<string, string | undefined>;
  cursorParameter?: string;
  label?: string;
}) {
  if (!hasMore || !nextCursor) return null;
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(parameters)) {
    if (value) query.set(key, value);
  }
  query.set(cursorParameter, nextCursor);

  return (
    <nav className="directoryPagination" aria-label={`${label} pagination`}>
      <span>Use your browser’s Back control to return to the previous cursor.</span>
      <Link className="secondaryButton" href={`?${query.toString()}`}>
        Next page <ArrowRight size={14} />
      </Link>
    </nav>
  );
}
