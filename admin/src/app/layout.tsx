import type { Metadata, Viewport } from "next";
import { connection } from "next/server";
import "./globals.css";

export const metadata: Metadata = {
  title: {
    default: "FlexSchools Admin",
    template: "%s · FlexSchools Admin",
  },
  description: "Platform operations for the FlexSchools network.",
  applicationName: "FlexSchools Admin",
  robots: { index: false, follow: false },
};

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  themeColor: "#101a35",
};

export default async function RootLayout({ children }: { children: React.ReactNode }) {
  await connection();

  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
