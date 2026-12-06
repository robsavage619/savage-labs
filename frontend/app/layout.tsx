import type { Metadata, Viewport } from "next";
import { Geist, Geist_Mono } from "next/font/google";
import "./globals.css";
import { Providers } from "@/lib/providers";
import { TactileFeedback } from "@/components/tactile-feedback";
import { TabBar } from "@/components/tab-bar";

const geistSans = Geist({ variable: "--font-geist-sans", subsets: ["latin"] });
const geistMono = Geist_Mono({ variable: "--font-geist-mono", subsets: ["latin"] });

export const metadata: Metadata = {
  title: "Savage Labs",
  description: "Personal health intelligence platform",
  appleWebApp: { capable: true, title: "Savage Labs", statusBarStyle: "black-translucent" },
};

export const viewport: Viewport = { themeColor: "#05070a", viewportFit: "cover" };

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className={`${geistSans.variable} ${geistMono.variable} h-full`}>
      <head>
        <link rel="preconnect" href="https://fonts.googleapis.com" />
        <link rel="preconnect" href="https://fonts.gstatic.com" crossOrigin="anonymous" />
        {/* Load every weight the CSS actually asks for. Loading 900 alone meant
            .eyebrow (500), .shc-section-title (600), .metric-* (500) and the
            header HUD (500/700) all rendered synthesized or silently Black. */}
        <link href="https://fonts.googleapis.com/css2?family=Orbitron:wght@500;600;700;900&display=swap" rel="stylesheet" />
        {/* The Savage Labs wordmark: a scanline face that reads like a lab instrument's display. */}
        <link href="https://fonts.googleapis.com/css2?family=Sixtyfour:BLED,SCAN@0..100,-53..100&display=swap" rel="stylesheet" />
        {/* Console type systems — switchable on the console boards while Rob
            settles on one. Editorial was tried as the sole option and rejected
            on sight at length; a screenshot is not enough to judge a typeface. */}
        <link
          href="https://fonts.googleapis.com/css2?family=Bricolage+Grotesque:opsz,wdth,wght@12..96,75..100,400..800&family=Instrument+Sans:wght@400..700&family=JetBrains+Mono:wght@400;500;600&family=Archivo:wdth,wght@62..125,400..700&family=Space+Mono:wght@400;700&family=IBM+Plex+Mono:wght@400;500;600&display=swap"
          rel="stylesheet"
        />
      </head>
      <body className="min-h-full bg-[var(--bg)] text-[var(--foreground)] antialiased">
        <TactileFeedback />
        <Providers>{children}</Providers>
        <TabBar />
      </body>
    </html>
  );
}
