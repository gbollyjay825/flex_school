import type { Metadata } from "next";
import Link from "next/link";
import { Plus, Search } from "lucide-react";
import { DirectoryPagination } from "@/components/directory-pagination";
import { PageHeader, StatusBadge, TextLink } from "@/components/ui";
import { getAdminApi } from "@/lib/api";
import { hasPermission } from "@/lib/auth/permissions";
import { requirePermission } from "@/lib/auth/session";
import { formatDate } from "@/lib/format";

export const metadata: Metadata = { title: "Schools" };

export default async function SchoolsPage({
  searchParams,
}: {
  searchParams: Promise<{ q?: string; status?: string; cursor?: string }>;
}) {
  const viewer = await requirePermission("platform.schools.read");
  const { q = "", status = "all", cursor } = await searchParams;
  const schools = await (await getAdminApi()).listSchools({ q, status, cursor });

  return (
    <>
      <PageHeader
        eyebrow="School directory"
        title="Schools"
        description="Every tenant on the FlexSchools network, with its authoritative lifecycle and onboarding state."
        actions={hasPermission(viewer.permissions, "platform.schools.manage")
          ? <Link className="primaryButton" href="/schools/new"><Plus size={15} /> Add school</Link>
          : undefined}
      />
      <section className="paperPanel tablePanel">
        <form className="filterBar">
          <label className="searchField">
            <Search size={16} />
            <span className="srOnly">Search schools</span>
            <input name="q" defaultValue={q} placeholder="Search name or slug" />
          </label>
          <label className="selectField">
            <span>Status</span>
            <select name="status" defaultValue={status}>
              <option value="all">All schools</option>
              <option value="draft">Draft</option>
              <option value="onboarding">Onboarding</option>
              <option value="active">Active</option>
              <option value="suspended">Suspended</option>
            </select>
          </label>
          <button className="secondaryButton">Apply filters</button>
          <span className="resultCount">Showing {schools.items.length}{schools.hasMore ? "+" : ""} schools</span>
        </form>
        <div className="tableScroll" tabIndex={0} aria-label="Scrollable school directory">
          <table className="dataTable">
            <thead>
              <tr><th>School</th><th>Status</th><th>Plan</th><th>Contact</th><th>Onboarding</th><th>Joined</th><th><span className="srOnly">Open</span></th></tr>
            </thead>
            <tbody>
              {schools.items.map((school) => (
                <tr key={school.id}>
                  <td>
                    <Link className="entityCell" href={`/schools/${school.id}`}>
                      <span className="schoolMonogram">{school.name.split(" ").map((word) => word[0]).join("").slice(0, 2)}</span>
                      <span>
                        <strong>{school.name}</strong>
                        <small>{school.slug} · {[school.city, school.state].filter(Boolean).join(", ") || "Location not set"}</small>
                      </span>
                    </Link>
                  </td>
                  <td><StatusBadge value={school.status} /></td>
                  <td>{school.planCode || "—"}</td>
                  <td><span className="twoLine"><strong>{school.contactEmail || "Not set"}</strong><small>{school.contactPhone || "No phone"}</small></span></td>
                  <td><span className="twoLine"><strong>{school.onboardingStep.replaceAll("_", " ")}</strong><small>{school.onboardingCompletedAt ? "Completed" : "In progress"}</small></span></td>
                  <td>{formatDate(school.createdAt)}</td>
                  <td><TextLink href={`/schools/${school.id}`}>View</TextLink></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {schools.items.length === 0 && <p className="noResults">No schools match those filters.</p>}
        <DirectoryPagination nextCursor={schools.nextCursor} hasMore={schools.hasMore} parameters={{ q, status }} label="Schools" />
      </section>
    </>
  );
}
