import Link from "next/link";
import { FlexSchoolLogo } from "@/components/brand";

export default function NotFound() {
  return (
    <main className="grid min-h-screen place-items-center bg-[#0B1533] p-6 text-white">
      <div className="max-w-md text-center">
        <FlexSchoolLogo className="justify-center" />
        <p className="mt-12 text-xs font-bold tracking-[0.16em] text-[#9DB6FF]">
          PAGE NOT FOUND
        </p>
        <h1 className="mt-3 text-4xl font-black tracking-[-0.035em]">
          This page missed assembly.
        </h1>
        <p className="mt-4 leading-7 text-white/65">
          Head back to the public site or open the Greenfield portal demo.
        </p>
        <div className="mt-8 flex flex-wrap justify-center gap-3">
          <Link
            href="/"
            className="rounded-xl border border-white/20 px-5 py-3 text-sm font-bold hover:bg-white/10"
          >
            Go to website
          </Link>
          <Link
            href="/portal/"
            className="rounded-xl bg-[#2B5CF6] px-5 py-3 text-sm font-bold shadow-[0_12px_24px_-10px_rgba(43,92,246,.7)] hover:bg-[#3A69FF]"
          >
            Open school portal
          </Link>
        </div>
      </div>
    </main>
  );
}
