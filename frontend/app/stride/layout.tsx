import type { Metadata } from "next";
import "./stride.css";
import { SurfaceShell } from "@/components/surface-shell";
import { StrideShell } from "./_components/shell";

export const metadata: Metadata = {
  title: "Stride · Savage Labs",
  description: "Manager Today dashboard, sample data only",
};

export default function StrideLayout({ children }: { children: React.ReactNode }) {
  return (
    <SurfaceShell>
      <StrideShell>{children}</StrideShell>
    </SurfaceShell>
  );
}
