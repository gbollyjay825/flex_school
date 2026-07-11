import type { Metadata, Viewport } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: {
    default: "Flex School — Fees sorted. Kids in class.",
    template: "%s · Flex School",
  },
  description:
    "School fee billing, collection and automatic reconciliation, with FlexFees financing built in.",
  applicationName: "Flex School",
  keywords: [
    "school fees",
    "school fee collection",
    "Nigeria schools",
    "FlexFees",
    "school finance",
  ],
};

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  themeColor: "#0B1533",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en" data-scroll-behavior="smooth">
      <body>{children}</body>
    </html>
  );
}
