import type { Metadata, Viewport } from "next";
import {
  Bricolage_Grotesque,
  Geist,
  Geist_Mono,
  Instrument_Sans,
  JetBrains_Mono,
} from "next/font/google";
import "./globals.css";
import "./afterburn.css";
import { Providers } from "@/lib/providers";
import { TactileFeedback } from "@/components/tactile-feedback";

const geistSans = Geist({ variable: "--font-geist-sans", subsets: ["latin"] });
const geistMono = Geist_Mono({ variable: "--font-geist-mono", subsets: ["latin"] });
// The three faces globals.css actually uses, served from this origin by next/font
// instead of a runtime request to Google.
const bricolage = Bricolage_Grotesque({
  variable: "--font-bricolage",
  subsets: ["latin"],
  axes: ["opsz", "wdth"],
});
const instrument = Instrument_Sans({ variable: "--font-instrument", subsets: ["latin"] });
const jetbrains = JetBrains_Mono({ variable: "--font-jetbrains", subsets: ["latin"] });

export const metadata: Metadata = {
  title: "Savage Labs",
  applicationName: "Savage Labs",
  description: "A sports-science lab with a sample size of one.",
  appleWebApp: { capable: true, title: "Savage Labs", statusBarStyle: "black-translucent" },
};

export const viewport: Viewport = { themeColor: "#090b17", viewportFit: "cover" };

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className={`${geistSans.variable} ${geistMono.variable} ${bricolage.variable} ${instrument.variable} ${jetbrains.variable} h-full`}>
      <body className="min-h-full bg-[var(--bg)] text-[var(--foreground)] antialiased">
        <TactileFeedback />
        <Providers>{children}</Providers>
      </body>
    </html>
  );
}
