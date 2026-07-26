export function Brand({ compact = false }: { compact?: boolean }) {
  return (
    <span className={compact ? "brand brandCompact" : "brand"}>
      <span className="brandMark" aria-hidden="true">
        <svg viewBox="0 0 28 28" fill="none">
          <path d="M5.5 10.2 14 5.5l8.5 4.7L14 15l-8.5-4.8Z" fill="currentColor" />
          <path d="M9.2 14v3.5c0 1.7 2.1 3 4.8 3s4.8-1.3 4.8-3V14" stroke="currentColor" strokeWidth="2" strokeLinecap="round" />
        </svg>
      </span>
      <span>
        <strong>FlexSchools</strong>
        {!compact && <small>Platform administration</small>}
      </span>
    </span>
  );
}
