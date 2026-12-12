import type { Metadata, Viewport } from "next";
import "./stride.css";
import { StrideShell } from "./_components/shell";

export const metadata: Metadata = {
  title: "STRIDE · Sample",
  description: "Manager Today dashboard, sample data only",
};

// Dark is forced for this route group only: the meta tag is per-route, and stride.css
// paints html/body from the server-rendered .stride-root before any script runs.
export const viewport: Viewport = { colorScheme: "dark", themeColor: "#0C0D0E" };

export default function StrideLayout({ children }: { children: React.ReactNode }) {
  return <StrideShell>{children}</StrideShell>;
}
