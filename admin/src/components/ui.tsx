import Link from "next/link";
import { ArrowLeft, ChevronRight } from "lucide-react";

export function PageHeader({
  eyebrow,
  title,
  description,
  actions,
  backHref,
}: {
  eyebrow: string;
  title: string;
  description: string;
  actions?: React.ReactNode;
  backHref?: string;
}) {
  return (
    <header className="pageHeader">
      <div>
        {backHref && (
          <Link className="backLink" href={backHref}>
            <ArrowLeft size={14} /> Back
          </Link>
        )}
        <p className="eyebrow">{eyebrow}</p>
        <h1>{title}</h1>
        <p className="pageDescription">{description}</p>
      </div>
      {actions && <div className="headerActions">{actions}</div>}
    </header>
  );
}

export function StatusBadge({ value }: { value: string }) {
  const normalized = value.toLowerCase();
  const tone = ["active", "success", "ready", "completed", "accepted", "paid"].includes(normalized)
    ? "positive"
    : ["onboarding", "invited", "pending", "draft", "not_started", "received", "running", "retrying"].includes(normalized)
      ? "pending"
      : ["archived", "denied", "suspended", "failure", "failed", "dead_letter", "revoked", "restricted", "attention", "not ready"].includes(normalized)
        ? "negative"
        : "neutral";
  return <span className={`statusBadge statusBadge-${tone}`}><span />{value}</span>;
}

export function TextLink({ href, children }: { href: string; children: React.ReactNode }) {
  return <Link className="textLink" href={href}>{children}<ChevronRight size={14} /></Link>;
}

export function EmptyState({ children }: { children: React.ReactNode }) {
  return <div className="emptyState">{children}</div>;
}
