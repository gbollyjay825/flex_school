const allowedRoutes = ["/", "/schools", "/users", "/access", "/audit", "/forbidden"] as const;

export function sanitizeReturnPath(value: string | null | undefined): string {
  if (!value || !value.startsWith("/") || value.startsWith("//") || value.includes("\\")) return "/";

  let url: URL;
  try {
    url = new URL(value, "https://admin.flexschools.invalid");
  } catch {
    return "/";
  }
  if (url.origin !== "https://admin.flexschools.invalid") return "/";
  if (!allowedRoutes.some((route) => route === "/" ? url.pathname === "/" : url.pathname === route || url.pathname.startsWith(`${route}/`))) {
    return "/";
  }
  return `${url.pathname}${url.search}`;
}

export function getLoginHref(returnPath?: string | null): string {
  const safePath = sanitizeReturnPath(returnPath);
  return `/auth/login?returnTo=${encodeURIComponent(safePath)}`;
}
