export function buildContentSecurityPolicy(
  nonce: string,
  isDevelopment: boolean,
): string {
  return `
    default-src 'self';
    base-uri 'self';
    connect-src 'self'${isDevelopment ? " http: ws:" : ""};
    font-src 'self';
    form-action 'self';
    frame-ancestors 'none';
    frame-src 'none';
    img-src 'self' blob: data:;
    object-src 'none';
    script-src 'self' 'nonce-${nonce}' 'strict-dynamic'${isDevelopment ? " 'unsafe-eval'" : ""};
    style-src 'self' 'unsafe-inline';
    ${isDevelopment ? "" : "upgrade-insecure-requests;"}
  `
    .replace(/\s{2,}/g, " ")
    .trim();
}
