"use client";

import { ChevronRight, Search } from "lucide-react";
import { useMemo } from "react";

import { StudentDrawer } from "@/components/portal/StudentDrawer";
import {
  Avatar,
  cn,
  StatusPill,
} from "@/components/portal/PortalUi";
import styles from "@/components/portal/portal.module.css";
import {
  invoiceFilterCounts,
  invoices,
} from "@/lib/portal-fixtures";
import { formatNaira } from "@/lib/format";
import {
  usePortalStore,
  type InvoiceFilter,
} from "@/store/portal-store";

const filters: Array<{ id: InvoiceFilter; label: string }> = [
  { id: "all", label: "All" },
  { id: "overdue", label: "Overdue" },
  { id: "financed", label: "Financed" },
  { id: "sent", label: "Sent" },
];

export default function InvoicesPage() {
  const search = usePortalStore((state) => state.invoiceSearch);
  const filter = usePortalStore((state) => state.invoiceFilter);
  const setSearch = usePortalStore((state) => state.setInvoiceSearch);
  const setFilter = usePortalStore((state) => state.setInvoiceFilter);
  const openInvoice = usePortalStore((state) => state.openInvoiceDrawer);

  const filteredInvoices = useMemo(() => {
    const query = search.trim().toLowerCase();
    return invoices.filter((invoice) => {
      const matchesQuery =
        !query ||
        invoice.studentName.toLowerCase().includes(query) ||
        invoice.reference.toLowerCase().includes(query) ||
        invoice.className.toLowerCase().includes(query) ||
        invoice.guardian.toLowerCase().includes(query);
      const matchesFilter =
        filter === "all" || invoice.status.toLowerCase() === filter;
      return matchesQuery && matchesFilter;
    });
  }, [filter, search]);

  return (
    <>
      <div className={styles.toolbar}>
        <label className={styles.searchBox}>
          <Search size={16} strokeWidth={1.9} />
          <span className="sr-only">Search invoices</span>
          <input
            value={search}
            onChange={(event) => setSearch(event.target.value)}
            placeholder="Search student or invoice…"
          />
        </label>
        <div className={styles.filterPills} aria-label="Invoice filters">
          {filters.map((item) => (
            <button
              key={item.id}
              type="button"
              className={cn(
                styles.filterPill,
                filter === item.id && styles.filterPillActive,
              )}
              onClick={() => setFilter(item.id)}
              aria-pressed={filter === item.id}
            >
              {item.label} {invoiceFilterCounts[item.id]}
            </button>
          ))}
        </div>
      </div>

      <section className={styles.tableCard} aria-label="Second Term invoices">
        <div className={cn(styles.tableHeader, styles.invoiceHeader)}>
          <div>STUDENT</div>
          <div>CLASS</div>
          <div className={styles.alignRight}>AMOUNT</div>
          <div className={styles.alignCenter}>STATUS</div>
          <div className={styles.alignRight}>DUE</div>
          <div />
        </div>
        {filteredInvoices.length ? (
          filteredInvoices.map((invoice) => (
            <button
              key={invoice.id}
              type="button"
              className={cn(styles.tableRowButton, styles.invoiceRow)}
              onClick={() => openInvoice(invoice.id)}
              aria-label={`Open ${invoice.studentName}'s invoice`}
            >
              <span className={styles.personCell}>
                <Avatar
                  initials={invoice.initials}
                  color={invoice.avatarColor}
                />
                <span className={styles.personName}>{invoice.studentName}</span>
              </span>
              <span className={styles.mutedCell}>{invoice.className}</span>
              <span className={cn(styles.money, styles.alignRight)}>
                {formatNaira(invoice.amount)}
              </span>
              <span className={styles.alignCenter}>
                <StatusPill status={invoice.status} />
              </span>
              <span className={cn(styles.mutedCell, styles.alignRight)}>
                {invoice.dueDate ?? "—"}
              </span>
              <span className={styles.chevron}>
                <ChevronRight size={13} strokeWidth={2.5} />
              </span>
            </button>
          ))
        ) : (
          <div className={styles.emptyState}>
            No invoices match this search and filter.
          </div>
        )}
      </section>

      <StudentDrawer source="invoice" />
    </>
  );
}
