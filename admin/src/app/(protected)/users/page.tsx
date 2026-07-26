import type { Metadata } from "next";
import Link from "next/link";
import { Plus, Search } from "lucide-react";
import { DirectoryPagination } from "@/components/directory-pagination";
import { PageHeader, StatusBadge, TextLink } from "@/components/ui";
import { getAdminApi } from "@/lib/api";
import { hasPermission } from "@/lib/auth/permissions";
import { requirePermission } from "@/lib/auth/session";
import { formatDate, formatDateTime } from "@/lib/format";

export const metadata: Metadata = { title: "Users & memberships" };

export default async function UsersPage({
  searchParams,
}: {
  searchParams: Promise<{ q?: string; status?: string; cursor?: string }>;
}) {
  const viewer = await requirePermission("platform.users.read");
  const { q = "", status = "all", cursor } = await searchParams;
  const users = await (await getAdminApi()).listUsers({ q, status, cursor });

  return (
    <>
      <PageHeader
        eyebrow="Identity register"
        title="Users & memberships"
        description="Authoritative platform identities. Open a record to inspect memberships and role assignments."
        actions={hasPermission(viewer.permissions, "platform.users.manage")
          ? <Link className="primaryButton" href="/users/new"><Plus size={15} /> Add user</Link>
          : undefined}
      />
      <section className="paperPanel tablePanel">
        <form className="filterBar">
          <label className="searchField">
            <Search size={16} />
            <span className="srOnly">Search users</span>
            <input name="q" defaultValue={q} placeholder="Search name or email" />
          </label>
          <label className="selectField">
            <span>Status</span>
            <select name="status" defaultValue={status}>
              <option value="all">All users</option>
              <option value="active">Active</option>
              <option value="invited">Invited</option>
              <option value="suspended">Suspended</option>
            </select>
          </label>
          <button className="secondaryButton">Apply filters</button>
          <span className="resultCount">Showing {users.items.length}{users.hasMore ? "+" : ""} users</span>
        </form>
        <div className="tableScroll" tabIndex={0} aria-label="Scrollable user directory">
          <table className="dataTable">
            <thead><tr><th>User</th><th>Status</th><th>Created</th><th>Last active</th><th>Identity ID</th><th><span className="srOnly">Open</span></th></tr></thead>
            <tbody>
              {users.items.map((user) => (
                <tr key={user.id}>
                  <td>
                    <Link className="entityCell" href={`/users/${user.id}`}>
                      <span className="avatar avatarLight">{user.initials}</span>
                      <span><strong>{user.name}</strong><small>{user.email}</small></span>
                    </Link>
                  </td>
                  <td><StatusBadge value={user.status} /></td>
                  <td>{formatDate(user.createdAt)}</td>
                  <td>{user.lastActiveAt ? formatDateTime(user.lastActiveAt) : "Never"}</td>
                  <td className="monoCell">{user.id}</td>
                  <td><TextLink href={`/users/${user.id}`}>View</TextLink></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {users.items.length === 0 && <p className="noResults">No users match those filters.</p>}
        <DirectoryPagination nextCursor={users.nextCursor} hasMore={users.hasMore} parameters={{ q, status }} label="Users" />
      </section>
    </>
  );
}
