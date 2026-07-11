import type { CSSProperties } from "react";

type MarkProps = {
  size?: number;
  className?: string;
  style?: CSSProperties;
  label?: string;
};

export function SchoolMark({
  size = 34,
  className,
  style,
  label,
}: MarkProps) {
  return (
    <span
      className={className}
      aria-label={label}
      aria-hidden={label ? undefined : true}
      style={{
        width: size,
        height: size,
        borderRadius: Math.round(size * 0.32),
        background: "var(--fs-blue)",
        display: "inline-flex",
        alignItems: "center",
        justifyContent: "center",
        flexShrink: 0,
        ...style,
      }}
    >
      <svg
        width={Math.round(size * 0.54)}
        height={Math.round(size * 0.54)}
        viewBox="0 0 24 24"
        fill="none"
      >
        <path d="M12 4.2 4.2 8.6 12 13l7.8-4.4L12 4.2Z" fill="#fff" />
        <path
          d="M19.6 9.4v3.5"
          stroke="#fff"
          strokeWidth="1.7"
          strokeLinecap="round"
        />
        <circle cx="19.6" cy="14.6" r="1.2" fill="#fff" />
        <path
          d="M7.6 12.5v2.7c0 1.4 1.9 2.6 4.4 2.6s4.4-1.2 4.4-2.6v-2.7"
          stroke="#fff"
          strokeWidth="1.7"
          strokeLinecap="round"
        />
      </svg>
    </span>
  );
}

export function FlexSchoolLogo({
  compact = false,
  className,
}: {
  compact?: boolean;
  className?: string;
}) {
  return (
    <span
      className={className}
      style={{ display: "inline-flex", alignItems: "center", gap: compact ? 8 : 10 }}
    >
      <SchoolMark size={compact ? 28 : 34} />
      <span
        style={{
          fontSize: compact ? 14 : 17,
          fontWeight: 900,
          letterSpacing: "-0.02em",
          whiteSpace: "nowrap",
        }}
      >
        Flex School
      </span>
    </span>
  );
}

export function FlexFeesMark({
  size = 24,
  color = "currentColor",
  className,
}: MarkProps & { color?: string }) {
  return (
    <svg
      className={className}
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      aria-hidden="true"
    >
      <path d="M5 8 12 4l7 4-7 4-7-4Z" fill={color} />
      <path
        d="m5 12 7 4 7-4M5 16l7 4 7-4"
        stroke={color}
        strokeWidth="2.4"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}
