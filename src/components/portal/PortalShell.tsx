"use client";

import * as Dialog from "@radix-ui/react-dialog";
import {
  Banknote,
  ChevronDown,
  FileText,
  LayoutDashboard,
  Menu,
  Plus,
  RefreshCw,
  Settings2,
  Users,
  X,
} from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, type ReactNode } from "react";

import { usePortalStore } from "@/store/portal-store";

import { GenerateInvoicesDialog } from "./GenerateInvoicesDialog";
import { cn } from "./PortalUi";
import styles from "./portal.module.css";

const navItems = [
  { href: "/portal", label: "Dashboard", icon: LayoutDashboard },
  { href: "/portal/invoices", label: "Invoices", icon: FileText },
  { href: "/portal/fees", label: "Fees setup", icon: Settings2 },
  {
    href: "/portal/reconciliation",
    label: "Reconciliation",
    icon: RefreshCw,
  },
  { href: "/portal/students", label: "Students", icon: Users },
  { href: "/portal/settlements", label: "Settlements", icon: Banknote },
] as const;

const pageTitles: Record<string, string> = {
  "/portal": "Dashboard",
  "/portal/invoices": "Invoices",
  "/portal/fees": "Fees setup",
  "/portal/reconciliation": "Reconciliation",
  "/portal/students": "Students",
  "/portal/settlements": "Settlements",
};

function Navigation({ onNavigate }: { onNavigate?: () => void }) {
  const rawPathname = usePathname();
  const pathname =
    rawPathname.length > 1 ? rawPathname.replace(/\/$/, "") : rawPathname;

  return (
    <nav className={styles.nav} aria-label="Portal navigation">
      {navItems.map((item) => {
        const Icon = item.icon;
        const active =
          item.href === "/portal"
            ? pathname === item.href
            : pathname.startsWith(item.href);
        return (
          <Link
            key={item.href}
            href={item.href}
            onClick={onNavigate}
            className={cn(styles.navLink, active && styles.navLinkActive)}
            aria-current={active ? "page" : undefined}
          >
            <Icon size={18} strokeWidth={1.9} />
            {item.label}
          </Link>
        );
      })}
    </nav>
  );
}

function SchoolHeader() {
  return (
    <>
      <div className={styles.schoolIdentity}>
        <div className={styles.schoolBadge}>G</div>
        <div>
          <div className={styles.schoolName}>Greenfield</div>
          <div className={styles.schoolType}>Model College</div>
        </div>
      </div>
      <div className={styles.termChip}>
        <span className={styles.liveDot} />
        Second Term · 2025/26
      </div>
    </>
  );
}

function Bursar() {
  return (
    <div className={styles.bursar}>
      <div className={styles.bursarAvatar}>HB</div>
      <div>
        <div className={styles.bursarName}>Hauwa Bello</div>
        <div className={styles.bursarRole}>Bursar</div>
      </div>
    </div>
  );
}

export function PortalShell({ children }: { children: ReactNode }) {
  const rawPathname = usePathname();
  const pathname =
    rawPathname.length > 1 ? rawPathname.replace(/\/$/, "") : rawPathname;
  const title = pageTitles[pathname] ?? "School portal";
  const openGenerationModal = usePortalStore(
    (state) => state.openGenerationModal,
  );
  const hasHydrated = usePortalStore((state) => state.hasHydrated);
  const navDrawerOpen = usePortalStore((state) => state.navDrawerOpen);
  const setNavDrawerOpen = usePortalStore(
    (state) => state.setNavDrawerOpen,
  );

  useEffect(() => {
    // Mark the point at which client-side controls are safe to exercise.
    usePortalStore.setState({ hasHydrated: true });
  }, []);

  return (
    <div
      className={styles.shell}
      data-portal-ready={hasHydrated ? "true" : "false"}
    >
      <aside className={styles.sidebar}>
        <SchoolHeader />
        <Navigation />
        <Bursar />
      </aside>

      <div className={styles.mainColumn}>
        <header className={styles.topbar}>
          <div className={styles.titleRow}>
            <button
              type="button"
              className={styles.menuButton}
              onClick={() => setNavDrawerOpen(true)}
              aria-label="Open navigation"
            >
              <Menu size={19} />
            </button>
            <div>
              <h1 className={styles.pageTitle}>{title}</h1>
              <div className={styles.pageSubtitle}>
                Greenfield Model College · Second Term 2025/26
              </div>
            </div>
          </div>
          <div className={styles.topActions}>
            <button
              type="button"
              className={styles.termButton}
              disabled
              aria-label="Academic term: Second Term"
              title="Second Term is the only demo term"
            >
              Second Term
              <ChevronDown size={13} />
            </button>
            <button
              type="button"
              className={styles.primaryButton}
              onClick={openGenerationModal}
            >
              <Plus size={16} strokeWidth={2.4} />
              Generate invoices
            </button>
          </div>
        </header>
        <main className={styles.content}>{children}</main>
      </div>

      <Dialog.Root open={navDrawerOpen} onOpenChange={setNavDrawerOpen}>
        <Dialog.Portal>
          <Dialog.Overlay className={styles.navOverlay} />
          <Dialog.Content className={styles.mobileNavContent}>
            <Dialog.Title className="sr-only">Portal navigation</Dialog.Title>
            <Dialog.Description className="sr-only">
              Navigate between Greenfield Model College portal sections.
            </Dialog.Description>
            <Dialog.Close className={cn(styles.iconButton, styles.mobileNavClose)}>
              <X size={16} />
              <span className="sr-only">Close navigation</span>
            </Dialog.Close>
            <SchoolHeader />
            <Navigation onNavigate={() => setNavDrawerOpen(false)} />
            <Bursar />
          </Dialog.Content>
        </Dialog.Portal>
      </Dialog.Root>

      <GenerateInvoicesDialog />
    </div>
  );
}
