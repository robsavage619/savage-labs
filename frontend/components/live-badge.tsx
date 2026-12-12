"use client";

import { useReducedMotion } from "framer-motion";
import { useHealth, type Level } from "@/components/health-summary";

const TONE: Record<Level, { color: string; pulse: number | null }> = {
  checking: { color: "var(--text-dim)", pulse: null },
  unknown: { color: "var(--text-dim)", pulse: null },
  live: { color: "var(--positive)", pulse: 2 },
  stale: { color: "var(--neutral)", pulse: 3.4 },
  degraded: { color: "var(--negative)", pulse: 4.8 },
  offline: { color: "var(--negative)", pulse: null },
};

/**
 * Connection, critical-read and per-source health in one word. It says LIVE only when
 * sync times came back valid, no critical read failed, and every source is on time.
 * The newest sync never decides: the worst source does. Checking and unknown stay neutral
 * with no pulse.
 */
export function LiveBadge() {
  const h = useHealth();
  const still = useReducedMotion();
  const { color, pulse } = TONE[h.level];
  return (
    <span className="sl-live-badge" style={{ color }} role="status" title={h.detail} aria-label={`Data status: ${h.label}. ${h.detail}`}>
      <span
        className="sl-live-dot"
        aria-hidden="true"
        style={{ background: color, animation: pulse && !still ? undefined : "none", animationDuration: pulse ? `${pulse}s` : undefined }}
      />
      {h.label}
    </span>
  );
}
