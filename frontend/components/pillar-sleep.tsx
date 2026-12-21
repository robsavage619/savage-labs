"use client";

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api, type SleepEntry } from "@/lib/api";

import { Eyebrow, Metric } from "@/components/ui/metric";
import { PlainRead } from "@/components/plain-read";
import { sleepRead } from "@/lib/reads";

interface Stages {
  deep_min?: number;
  rem_min?: number;
  light_min?: number;
  awake_min?: number;
}

function parseStages(raw: string | null): Stages {
  if (!raw) return {};
  let obj: Record<string, unknown>;
  try {
    obj = JSON.parse(raw.replace(/'/g, '"'));
  } catch {
    return {};
  }
  // Normalized format
  if ("deep_min" in obj) return obj as Stages;
  // Raw WHOOP millisecond format
  const ms = (k: string) => typeof obj[k] === "number" ? Math.round((obj[k] as number) / 60000) : 0;
  return {
    deep_min: ms("total_slow_wave_sleep_time_milli"),
    rem_min: ms("total_rem_sleep_time_milli"),
    light_min: ms("total_light_sleep_time_milli"),
    awake_min: ms("total_awake_time_milli"),
  };
}

const STAGE_COLOR = {
  deep: "var(--stage-deep)",
  rem: "var(--stage-rem)",
  light: "var(--stage-light)",
  awake: "var(--stage-awake)",
} as const;

function SleepRow({ entry }: { entry: SleepEntry }) {
  const st = parseStages(entry.stages);
  const total = (st.deep_min ?? 0) + (st.rem_min ?? 0) + (st.light_min ?? 0) + (st.awake_min ?? 0);
  if (!total) return null;
  const segs = [
    { k: "deep" as const, min: st.deep_min ?? 0 },
    { k: "rem" as const, min: st.rem_min ?? 0 },
    { k: "light" as const, min: st.light_min ?? 0 },
    { k: "awake" as const, min: st.awake_min ?? 0 },
  ].filter((s) => s.min > 0);
  const d = new Date(entry.date + "T00:00:00");
  const wk = d.toLocaleDateString("en-US", { weekday: "short" });
  const md = d.toLocaleDateString("en-US", { month: "numeric", day: "numeric" });
  return (
    <div className="flex items-center gap-3 group min-w-0">
      <span className="text-[10.5px] text-[var(--text-dim)] w-14 tabular-nums shrink-0">
        <span className="text-[var(--text-muted)]">{wk}</span>{" "}
        <span className="text-[var(--text-faint)]">{md}</span>
      </span>
      <div className="flex h-[8px] flex-1 min-w-0 rounded-full overflow-hidden gap-px bg-[oklch(1_0_0/0.04)]">
        {segs.map((s) => (
          <div
            key={s.k}
            className="h-full transition-all"
            style={{ width: `${(s.min / total) * 100}%`, background: STAGE_COLOR[s.k] }}
            title={`${s.k}: ${s.min}m`}
          />
        ))}
      </div>
      <span className="text-[11.5px] text-[var(--text-muted)] tabular-nums w-10 shrink-0 text-right">
        {(total / 60).toFixed(1)}h
      </span>
    </div>
  );
}

/** "HH:MM:SS" -> "12:45 am". WHOOP serves the window as a local clock string. */
function clock12(hhmmss: string | null): string {
  if (!hhmmss) return "—";
  const [h, m] = hhmmss.split(":").map(Number);
  if (Number.isNaN(h) || Number.isNaN(m)) return "—";
  const ampm = h < 12 ? "am" : "pm";
  return `${((h + 11) % 12) + 1}:${m.toString().padStart(2, "0")} ${ampm}`;
}

export function PillarSleep() {
  const [nowMs] = useState(() => Date.now());
  const { data, isLoading } = useQuery({
    queryKey: ["sleep-7"],
    queryFn: () => api.sleepRecent(7),
    refetchInterval: 5 * 60 * 1000,
  });
  const stats = useQuery({ queryKey: ["stats-summary"], queryFn: api.statsSummary });
  const stateQ = useQuery({
    queryKey: ["daily-state"],
    queryFn: api.dailyState,
    staleTime: 5 * 60 * 1000,
  });
  const sleepState = stateQ.data?.sleep;
  // Plain-English layer, off the DailyState this panel already fetches. ONE
  // read only — the stage/consistency/debt reads still live in lib/reads.ts,
  // but four stacked paragraphs pushed the nightly bars below the fold.
  const dstate = stateQ.data;
  const nightRead = dstate ? sleepRead(dstate) : null;
  const spo2Last = sleepState?.spo2_avg_last ?? null;
  const effLast = sleepState?.efficiency_pct_last ?? null;
  const disturbLast = sleepState?.disturbance_count_last ?? null;
  const midpointStdev = sleepState?.midpoint_stdev_h_7d ?? null;
  const midpointLast = sleepState?.midpoint_local_h_last ?? null;
  const awakeLast = sleepState?.awake_min_last ?? null;

  // WHOOP's own recommended sleep window. Vendor output, not an SHC derivation
  // — Doherty 2025 catalogues these composite recommendations as undisclosed
  // and largely unvalidated, so it is labelled rather than presented as fact.
  // WHOOP also serves it only intermittently (1 of 31 rows carried it on
  // 2026-09-06) and `_private_daily` falls back to the newest prior row with no
  // upper bound, so a window with no age on it can be arbitrarily old.
  const winStart = sleepState?.optimal_bedtime_start ?? null;
  const winEnd = sleepState?.optimal_bedtime_end ?? null;
  const winAsOf = sleepState?.optimal_window_as_of ?? null;
  const tibMin = sleepState?.recommended_tib_min ?? null;
  const vsOptimal = sleepState?.midpoint_vs_optimal_h ?? null;
  const winAgeDays =
    winAsOf != null ? Math.floor((nowMs - new Date(`${winAsOf}T12:00:00`).getTime()) / 86_400_000) : null;
  // Past a week it is not a recommendation for tonight any more.
  const winUsable = winStart != null && winEnd != null && winAgeDays != null && winAgeDays <= 7;

  const entries = data ?? [];
  const parsed = entries.map((e) => ({ e, s: parseStages(e.stages) }));
  const totals = parsed.map(({ s }) => (s.deep_min ?? 0) + (s.rem_min ?? 0) + (s.light_min ?? 0) + (s.awake_min ?? 0));
  const totalMinutes = totals.reduce((a, b) => a + b, 0);
  const avgDeepPct = totalMinutes ? (parsed.reduce((a, { s }) => a + (s.deep_min ?? 0), 0) / totalMinutes) * 100 : 0;
  const avgRemPct = totalMinutes ? (parsed.reduce((a, { s }) => a + (s.rem_min ?? 0), 0) / totalMinutes) * 100 : 0;
  const avgHours = stats.data?.sleep.avg_7d ?? 0;
  const consistency = stats.data?.sleep.consistency_stdev ?? null;
  const debt = stats.data?.sleep.debt_7d_hours ?? null;

  const best = parsed.reduce<{ e: SleepEntry; total: number } | null>((best, cur) => {
    const total = (cur.s.deep_min ?? 0) + (cur.s.rem_min ?? 0) + (cur.s.light_min ?? 0);
    if (!best || total > best.total) return { e: cur.e, total };
    return best;
  }, null);

  const consistencyLabel =
    consistency == null
      ? "—"
      : consistency < 0.5
      ? "Tight"
      : consistency < 1.0
      ? "Steady"
      : consistency < 1.5
      ? "Variable"
      : "Scattered";

  const consistencyTone: "positive" | "neutral" | "negative" =
    consistency == null ? "neutral" : consistency < 0.8 ? "positive" : consistency < 1.3 ? "neutral" : "negative";

  return (
    <div className="@container shc-card shc-enter p-6 min-h-[320px] flex flex-col">
      <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
        <Eyebrow className="min-w-0">Sleep architecture</Eyebrow>
        {/* Not every tile is a 7-night aggregate: efficiency/SpO₂ and wakes are
            single-night values from DailyState. Headed "last 7 nights" alone, a
            wakes count of 14 read as a week's total instead of one bad night. */}
        <span className="text-[10.5px] text-[var(--text-dim)] tabular-nums min-w-0">
          last 7 nights · <span className="text-[var(--text-faint)]">1n = last night</span>
        </span>
      </div>

      {/* Six fixed columns overflow their card once the pillar drops below
          ~320px (measured 312 into 299 at a 1100px window). The earlier fix used
          `sm:grid-cols-6`, but `sm:` is a VIEWPORT breakpoint — at a 1728px
          window it still forced six columns into a 350px grid column. `@lg:`
          measures this card instead, so the split follows the track. */}
      <div className="grid grid-cols-3 @lg:grid-cols-6 gap-2 mt-3 min-w-0">
        <div className="min-w-0">
          <p className="text-[10px] text-[var(--text-dim)] uppercase tracking-wider">Avg</p>
          <Metric value={avgHours ? avgHours.toFixed(1) : "—"} unit="h" size="md" />
        </div>
        <div className="min-w-0">
          <p className="text-[10px] text-[var(--text-dim)] uppercase tracking-wider">Deep</p>
          <Metric
            value={avgDeepPct ? avgDeepPct.toFixed(0) : "—"}
            unit="%"
            size="md"
            tone={avgDeepPct >= 15 && avgDeepPct <= 25 ? "positive" : avgDeepPct ? "neutral" : "neutral"}
          />
        </div>
        <div className="min-w-0">
          <p className="text-[10px] text-[var(--text-dim)] uppercase tracking-wider">REM</p>
          <Metric
            value={avgRemPct ? avgRemPct.toFixed(0) : "—"}
            unit="%"
            size="md"
            tone={avgRemPct >= 20 && avgRemPct <= 28 ? "positive" : avgRemPct ? "neutral" : "neutral"}
          />
        </div>
        <div className="min-w-0" title="Sleep efficiency = time asleep / time in bed. >85% is the target. Falls back to overnight SpO₂ when efficiency data is unavailable.">
          <p className="text-[10px] text-[var(--text-dim)] uppercase tracking-wider">
            {effLast != null ? "Eff." : spo2Last != null ? "SpO₂" : "Eff."}{" "}
            <span className="text-[var(--text-faint)]">1n</span>
          </p>
          <Metric
            value={effLast != null ? effLast.toFixed(0) : spo2Last != null ? spo2Last.toFixed(1) : "—"}
            unit={effLast != null || spo2Last != null ? "%" : undefined}
            size="md"
            tone={
              effLast == null
                ? spo2Last == null
                  ? "neutral"
                  : spo2Last >= 95
                  ? "positive"
                  : spo2Last >= 90
                  ? "neutral"
                  : "negative"
                : effLast >= 85
                ? "positive"
                : effLast >= 75
                ? "neutral"
                : "negative"
            }
          />
        </div>
        <div className="min-w-0" title="Mid-sleep awakenings — Whoop disturbance count for last night.">
          <p className="text-[10px] text-[var(--text-dim)] uppercase tracking-wider">
            Wakes <span className="text-[var(--text-faint)]">1n</span>
          </p>
          <Metric
            value={disturbLast != null ? String(disturbLast) : "—"}
            size="md"
            tone={disturbLast == null ? "neutral" : disturbLast <= 3 ? "positive" : disturbLast <= 7 ? "neutral" : "negative"}
          />
        </div>
        <div className="min-w-0" title="Sleep midpoint variance over 7 nights — circadian/social jet-lag proxy. <0.75h = tight.">
          <p className="text-[10px] text-[var(--text-dim)] uppercase tracking-wider">Mid σ</p>
          <Metric
            value={midpointStdev != null ? midpointStdev.toFixed(2) : consistency != null ? consistency.toFixed(2) : "—"}
            unit={midpointStdev != null || consistency != null ? "h" : undefined}
            size="md"
            tone={
              midpointStdev == null
                ? consistencyTone
                : midpointStdev < 0.75
                ? "positive"
                : midpointStdev < 1.5
                ? "neutral"
                : "negative"
            }
          />
          {midpointLast != null && (
            <p className="text-[10px] text-[var(--text-muted)] tabular-nums mt-0.5">
              {(() => {
                // Convert decimal hours (24h) to 12h clock w/ am/pm.
                const total = ((midpointLast % 24) + 24) % 24;
                const h24 = Math.floor(total);
                const m = Math.round((total - h24) * 60);
                const ampm = h24 < 12 ? "am" : "pm";
                const h12 = ((h24 + 11) % 12) + 1;
                return `${h12}:${m.toString().padStart(2, "0")} ${ampm}`;
              })()}
            </p>
          )}
        </div>
      </div>

      {winUsable && (
        <div className="mt-3 rounded-md border border-[var(--border)] px-3 py-2">
          <div className="flex items-baseline justify-between flex-wrap gap-x-3 gap-y-1">
            <p className="text-[10px] text-[var(--text-dim)] uppercase tracking-wider">
              Target window · WHOOP
            </p>
            <span className="text-[9.5px] text-[var(--text-faint)] tabular-nums">
              {winAgeDays === 0 ? "today" : winAgeDays === 1 ? "yesterday" : `${winAgeDays}d ago`}
            </span>
          </div>
          <p className="mt-1 text-[13px] tabular-nums" style={{ fontFamily: "var(--font-orbitron)" }}>
            {clock12(winStart)} – {clock12(winEnd)}
          </p>
          <p className="mt-0.5 text-[10.5px] text-[var(--text-muted)] tabular-nums">
            {tibMin != null && <>needs {(tibMin / 60).toFixed(1)}h in bed</>}
            {vsOptimal != null && (
              <>
                {tibMin != null && " · "}
                you slept{" "}
                <span
                  style={{
                    color:
                      Math.abs(vsOptimal) < 0.5
                        ? "var(--positive)"
                        : Math.abs(vsOptimal) < 1.5
                        ? "var(--text-primary)"
                        : "var(--negative)",
                  }}
                >
                  {Math.abs(vsOptimal) < 0.08
                    ? "on centre"
                    : `${Math.abs(vsOptimal).toFixed(1)}h ${vsOptimal < 0 ? "early" : "late"}`}
                </span>
              </>
            )}
          </p>
        </div>
      )}

      {nightRead && (
        <PlainRead state={nightRead.state} className="mt-3">
          {nightRead.read}
        </PlainRead>
      )}

      <div className="mt-4 space-y-2">
        {isLoading || !entries.length
          ? Array.from({ length: 5 }).map((_, i) => <div key={i} className="shc-skeleton h-[16px]" />)
          : entries.slice(-7).map((e, i) => <SleepRow key={`${e.date}-${i}`} entry={e} />)}
      </div>

      <div className="flex flex-wrap gap-x-3 gap-y-1 mt-3 text-[9.5px] text-[var(--text-faint)] uppercase tracking-wider">
        {(["deep", "rem", "light", "awake"] as const).map((k) => (
          <span key={k} className="flex items-center gap-1">
            <span className="inline-block h-2 w-2 rounded-sm" style={{ background: STAGE_COLOR[k] }} />
            {k}
          </span>
        ))}
      </div>

      <div className="mt-auto pt-3 flex items-baseline justify-between text-[11.5px] text-[var(--text-muted)] gap-x-3 gap-y-1 flex-wrap min-w-0">
        {awakeLast != null && (
          <span className="tabular-nums">
            <span className="text-[var(--text-dim)]">Awake </span>
            <span className="text-[var(--text-primary)]">{Math.round(awakeLast)}m</span>
          </span>
        )}
        {best && (
          <span>
            <span className="text-[var(--text-dim)]">Best </span>
            <span className="text-[var(--text-primary)] tabular-nums">
              {new Date(best.e.date + "T00:00:00").toLocaleDateString("en-US", { weekday: "short", month: "short", day: "numeric" })}
            </span>
            <span className="text-[var(--text-dim)]"> · deep </span>
            <span className="tabular-nums">{(((best.e ? parseStages(best.e.stages).deep_min ?? 0 : 0) / best.total) * 100).toFixed(0)}%</span>
          </span>
        )}
        {debt != null && (
          <span className="tabular-nums">
            <span className="text-[var(--text-dim)]">7d debt </span>
            <span style={{ color: debt > 5 ? "var(--negative)" : debt > 2 ? "var(--neutral)" : "var(--positive)" }}>
              {debt > 0 ? "−" : ""}{Math.abs(debt).toFixed(1)}h
            </span>
          </span>
        )}
      </div>
    </div>
  );
}
