"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

import { SURFACES } from "@/lib/sections";
import { GlassLens } from "@/components/liquid-glass/glass-lens";

/** Phone tab bar glyphs, one stroked path each on a 24px grid. */
const TAB_ICON: Record<string, string> = {
  today: "M12 3v2M12 19v2M3 12h2M19 12h2M5.6 5.6l1.4 1.4M17 17l1.4 1.4M5.6 18.4 7 17M17 7l1.4-1.4M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8Z",
  training: "M3 12h18M6 7v10M18 7v10M3.5 9.5v5M20.5 9.5v5",
  recovery: "M3 12h4l2-5 4 10 2-5h6",
  body: "M12 3a2 2 0 1 0 0 4 2 2 0 0 0 0-4ZM6 10h12M12 10v5M12 15l-3 6M12 15l3 6",
  healthspan: "M12 20s-7-4.4-7-10a4 4 0 0 1 7-2.6A4 4 0 0 1 19 10c0 5.6-7 10-7 10Z",
  lab: "M9 3h6M10 3v6l-5 9a2 2 0 0 0 1.8 3h10.4A2 2 0 0 0 19 18l-5-9V3M7.5 15h9",
};

/**
 * Phones only (CSS): the top tab row can't fit six surfaces at 390px.
 *
 * Lives in the root layout so it survives navigation; the glass lens only
 * travels if this element is not remounted per page.
 *
 * TRIAL: GlassLens finds its options by role="tab", so the links carry it even
 * though they navigate rather than switch a panel.
 */
export function TabBar() {
  const path = usePathname();
  const current = SURFACES.find((s) => (s.route === "/" ? path === "/" : path.startsWith(s.route)));

  return (
    <nav className="sl-tabbar" aria-label="Surfaces" data-glass-host role="tablist">
      <GlassLens value={current?.id ?? null} />
      {SURFACES.map((s) => {
        const active = s.id === current?.id;
        return (
          <Link
            key={s.id}
            href={s.route}
            role="tab"
            aria-selected={active}
            aria-current={active ? "page" : undefined}
            className="sl-tab no-tactile"
            onClick={(e) => {
              // Tapping the surface you are on returns to its top, as a phone tab bar does.
              if (!active) return;
              e.preventDefault();
              window.scrollTo({ top: 0, behavior: "smooth" });
            }}
          >
            {active && <span aria-hidden data-glass-highlight="" className="sl-tab-lens" />}
            <span className="sl-tab-body">
              <svg viewBox="0 0 24 24" aria-hidden="true">
                <path d={TAB_ICON[s.id]} />
              </svg>
              {s.label}
            </span>
          </Link>
        );
      })}
    </nav>
  );
}
