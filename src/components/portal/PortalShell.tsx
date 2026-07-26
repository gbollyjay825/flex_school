"use client";

import * as Dialog from "@radix-ui/react-dialog";
import {
  Banknote,
  BookOpen,
  FileSpreadsheet,
  FileText,
  LayoutDashboard,
  LogOut,
  Menu,
  MessageSquareText,
  ReceiptText,
  RefreshCw,
  Settings2,
  ShieldCheck,
  Users,
  X,
} from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useState, type ReactNode } from "react";

import { selectActiveSchool } from "@/app/portal/_actions/session";
import {
  PORTAL_NAVIGATION_ITEMS,
  visiblePortalNavigation,
} from "@/lib/portal-navigation";
import type { PortalContext } from "@/lib/server/portal-context";

import { cn } from "./PortalUi";
import styles from "./portal.module.css";

const iconByHref = {
  "/portal": LayoutDashboard,
  "/portal/academics": BookOpen,
  "/portal/students": Users,
  "/portal/imports": FileSpreadsheet,
  "/portal/fees": Settings2,
  "/portal/invoices": FileText,
  "/portal/reconciliation": RefreshCw,
  "/portal/settlements": Banknote,
  "/portal/actions": MessageSquareText,
  "/portal/reports": ReceiptText,
  "/portal/settings": ShieldCheck,
} as const;

const pageTitles: Record<string, string> = Object.fromEntries(
  PORTAL_NAVIGATION_ITEMS.map((item) => [item.href, item.label]),
);

function roleLabel(roleCodes: string[]): string {
  const role = roleCodes[0];
  if (!role) return "School member";
  return role
    .split("_")
    .map((part) => `${part[0]?.toUpperCase() ?? ""}${part.slice(1)}`)
    .join(" ");
}

function Navigation({
  close,
  context,
}: {
  close?: () => void;
  context: PortalContext;
}) {
  const rawPathname = usePathname();
  const pathname =
    rawPathname.length > 1 ? rawPathname.replace(/\/$/, "") : rawPathname;
  const items = visiblePortalNavigation(
    context.activeMembership.permission_codes,
    context.platformPermissionCodes,
  );
  return (
    <nav className={styles.nav} aria-label="Portal navigation">
      {items.map((item) => {
        const Icon = iconByHref[item.href as keyof typeof iconByHref];
        const active =
          item.href === "/portal"
            ? pathname === item.href
            : pathname.startsWith(item.href);
        return (
          <Link
            key={item.href}
            href={item.href}
            onClick={close}
            className={cn(styles.navLink, active && styles.navLinkActive)}
            aria-current={active ? "page" : undefined}
          >
            <Icon size={18} strokeWidth={1.9} aria-hidden="true" />
            {item.label}
          </Link>
        );
      })}
    </nav>
  );
}

function SchoolIdentity({ context }: { context: PortalContext }) {
  return (
    <div className={styles.schoolIdentity}>
      <div className={styles.schoolBadge}>
        {context.activeMembership.school.name.charAt(0).toUpperCase()}
      </div>
      <div>
        <div className={styles.schoolName}>
          {context.activeMembership.school.name}
        </div>
        <div className={styles.schoolType}>
          {roleLabel(context.activeMembership.role_codes)}
        </div>
      </div>
    </div>
  );
}

function UserIdentity({ context }: { context: PortalContext }) {
  const initials = context.user.full_name
    .split(/\s+/)
    .slice(0, 2)
    .map((part) => part.charAt(0))
    .join("")
    .toUpperCase();
  return (
    <div className={styles.bursar}>
      <div className={styles.bursarAvatar}>{initials || "FS"}</div>
      <div className={styles.bursarDetails}>
        <div className={styles.bursarName}>{context.user.full_name}</div>
        <div className={styles.bursarRole}>
          {roleLabel(context.activeMembership.role_codes)}
        </div>
      </div>
      <a
        className={styles.logoutButton}
        href="/auth/logout"
        aria-label="Sign out"
      >
        <LogOut size={16} aria-hidden="true" />
      </a>
    </div>
  );
}

function WorkspaceSwitcher({ context }: { context: PortalContext }) {
  if (context.memberships.length < 2) return null;
  return (
    <form action={selectActiveSchool} className={styles.schoolSwitcher}>
      <label htmlFor="active-school">School workspace</label>
      <select
        id="active-school"
        name="school_id"
        defaultValue={context.activeMembership.school.id}
        onChange={(event) => event.currentTarget.form?.requestSubmit()}
      >
        {context.memberships.map((membership) => (
          <option key={membership.id} value={membership.school.id}>
            {membership.school.name}
          </option>
        ))}
      </select>
    </form>
  );
}

export function PortalShell({
  children,
  context,
}: {
  children: ReactNode;
  context: PortalContext;
}) {
  const [drawerOpen, setDrawerOpen] = useState(false);
  const rawPathname = usePathname();
  const pathname =
    rawPathname.length > 1 ? rawPathname.replace(/\/$/, "") : rawPathname;
  const title = pageTitles[pathname] ?? "School portal";

  return (
    <div className={styles.shell}>
      <aside className={styles.sidebar}>
        <SchoolIdentity context={context} />
        <WorkspaceSwitcher context={context} />
        <Navigation context={context} />
        <UserIdentity context={context} />
      </aside>

      <div className={styles.mainColumn}>
        <header className={styles.topbar}>
          <div className={styles.titleRow}>
            <button
              type="button"
              className={styles.menuButton}
              onClick={() => setDrawerOpen(true)}
              aria-label="Open navigation"
            >
              <Menu size={19} aria-hidden="true" />
            </button>
            <div>
              <h1 className={styles.pageTitle}>{title}</h1>
              <div className={styles.pageSubtitle}>
                {context.activeMembership.school.name} · live school workspace
              </div>
            </div>
          </div>
        </header>
        <main className={styles.content}>{children}</main>
      </div>

      <Dialog.Root open={drawerOpen} onOpenChange={setDrawerOpen}>
        <Dialog.Portal>
          <Dialog.Overlay className={styles.navOverlay} />
          <Dialog.Content className={styles.mobileNavContent}>
            <Dialog.Title className="sr-only">Portal navigation</Dialog.Title>
            <Dialog.Description className="sr-only">
              Navigate {context.activeMembership.school.name}.
            </Dialog.Description>
            <Dialog.Close
              className={cn(styles.iconButton, styles.mobileNavClose)}
            >
              <X size={16} aria-hidden="true" />
              <span className="sr-only">Close navigation</span>
            </Dialog.Close>
            <SchoolIdentity context={context} />
            <WorkspaceSwitcher context={context} />
            <Navigation
              close={() => setDrawerOpen(false)}
              context={context}
            />
            <UserIdentity context={context} />
          </Dialog.Content>
        </Dialog.Portal>
      </Dialog.Root>
    </div>
  );
}
