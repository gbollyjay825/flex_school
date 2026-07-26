import type { Metadata, Viewport } from "next";
import { connection } from "next/server";
import "./globals.css";

export const metadata: Metadata = {
  title: {
    default: "Flex School — Fees sorted. Kids in class.",
    template: "%s · Flex School",
  },
  description:
    "School fee billing, collection and automatic reconciliation, with an optional privacy-safe handoff to FlexFees.",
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

export default async function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  await connection();

  return (
    <html lang="en" data-scroll-behavior="smooth">
      <body>{children}</body>
    </html>
  );
}
