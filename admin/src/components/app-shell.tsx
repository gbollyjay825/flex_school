"use client";

import { useState } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  Activity,
  Building2,
  ChevronDown,
  ClipboardList,
  KeyRound,
  LayoutDashboard,
  LogOut,
  Menu,
  Search,
  UsersRound,
  X,
} from "lucide-react";
import type { AdminViewer, PermissionKey } from "@/lib/api/types";
import { hasPermission } from "@/lib/auth/permissions";
import { Brand } from "./brand";

type NavigationItem = {
  href: string;
  label: string;
  icon: React.ComponentType<{ size?: number; strokeWidth?: number }>;
  permission?: PermissionKey;
};

const navigation: NavigationItem[] = [
  { href: "/", label: "Overview", icon: LayoutDashboard },
  { href: "/operations", label: "Operations", icon: Activity, permission: "platform.dashboard.read" },
  { href: "/schools", label: "Schools", icon: Building2, permission: "platform.schools.read" },
  { href: "/users", label: "Users & memberships", icon: UsersRound, permission: "platform.users.read" },
  { href: "/access", label: "Roles & permissions", icon: KeyRound, permission: "platform.users.read" },
  { href: "/audit", label: "Audit history", icon: ClipboardList, permission: "platform.audit.read" },
];

export function AppShell({
  viewer,
  children,
}: {
  viewer: AdminViewer;
  children: React.ReactNode;
}) {
  const pathname = usePathname();
  const [open, setOpen] = useState(false);
  const visibleNavigation = navigation.filter(
    (item) => !item.permission || hasPermission(viewer.permissions, item.permission),
  );

  return (
    <div className="appShell">
      <aside className={open ? "sidebar sidebarOpen" : "sidebar"}>
        <div className="sidebarTop">
          <Brand />
          <button className="sidebarClose" onClick={() => setOpen(false)} aria-label="Close navigation">
            <X size={18} />
          </button>
        </div>
        <div className="environmentLabel"><span /> Operator workspace</div>
        <nav className="mainNav" aria-label="Main navigation">
          <p>Platform</p>
          {visibleNavigation.map((item) => {
            const Icon = item.icon;
            const active = item.href === "/" ? pathname === "/" : pathname.startsWith(item.href);
            return (
              <Link
                key={item.href}
                href={item.href}
                className={active ? "navItem navItemActive" : "navItem"}
                onClick={() => setOpen(false)}
              >
                <Icon size={17} strokeWidth={1.8} />
                <span>{item.label}</span>
              </Link>
            );
          })}
        </nav>
        <div className="policyNote">
          <KeyRound size={15} />
          <div><strong>Permission-filtered</strong><span>Navigation reflects your active role.</span></div>
        </div>
        <div className="viewerCard">
          <span className="avatar">{viewer.initials}</span>
          <span className="viewerCopy"><strong>{viewer.name}</strong><small>{viewer.role.name}</small></span>
          <a className="iconButton iconButtonDark" href="/auth/logout" aria-label="Sign out" title="Sign out">
              <LogOut size={16} />
          </a>
        </div>
      </aside>
      {open && <button className="sidebarScrim" onClick={() => setOpen(false)} aria-label="Close navigation" />}
      <div className="mainColumn">
        <header className="topbar">
          <button className="mobileMenu" onClick={() => setOpen(true)} aria-label="Open navigation">
            <Menu size={20} />
          </button>
          <Link className="topbarSearch" href="/schools">
            <Search size={16} />
            <span>Browse platform records</span>
          </Link>
          <div className="topbarContext">
            <span className="statusDot" />
            <span>Live API</span>
            <ChevronDown size={14} />
          </div>
        </header>
        <main className="pageCanvas">{children}</main>
      </div>
    </div>
  );
}
