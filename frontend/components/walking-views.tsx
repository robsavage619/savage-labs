"use client";

import { useQuery } from "@tanstack/react-query";
import { useState } from "react";

import { Lines, fmtX, niceTicks, useWidth } from "@/components/kit";

/**
 * Walking and everyday movement, read from the server's descriptive envelopes.
 * The server computes every count and eligibility; this file only draws them.
 * Fetchers live here until the routes are wired into lib/api.ts
 * (see docs/audits/pc-recovery-body-wiring.md).
 */

const BASE = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8000";

async function get<T>(path: string): Promise<T> {
  const res = await fetch(`${BASE}${path}`, { cache: "no-store" });
  if (!res.ok) throw new Error(`${res.status} ${path}`);
  return res.json();
}

interface Envelope<D> {
  as_of: string;
  status: "descriptive" | "insufficient";
  reasons: string[];
  freshness: { newest_reading: string | null; age_days: number | null; stale_after_days: number; stale: boolean };
  counts: Record<string, unknown>;
  data: D;
}

interface Quart {
  n: number;
  median: number | null;
  q1: number | null;
  q3: number | null;
}

interface LagStat {
  all: Quart;
  isolated: Quart;
  missing: number;
  lag_day_is_court: number;
  window_overlaps_other_court: number;
  lag_day_is_lift: number;
}

type GaitKey = "walking_speed_m_s" | "walking_step_length_m" | "walking_double_support_pct" | "walking_asymmetry_pct";

export type GaitAfterCourt = Envelope<{
  window_start: string;
  window_end: string;
  units: Record<GaitKey, string>;
  history: ({ week: string; court_dates: string[]; eras: string[] } & Record<GaitKey, { median: number | null; n_days: number; min: number | null; max: number | null }>)[];
  lags: Record<GaitKey, Record<"-1" | "+1" | "+2", LagStat>>;
  overlap_span_days: number;
  lab_eligible: boolean;
}>;

export type WalkingHr = Envelope<{
  window_start: string;
  window_end: string;
  units: { hr: string; speed: string };
  weeks: { week: string; hr_median: number | null; hr_min: number | null; hr_max: number | null; hr_days: number; speed_median: number | null; speed_min: number | null; speed_max: number | null; speed_days: number; matched_days: number; eras: string[] }[];
  historical_tests: { metric: string; n: number; last_date: string | null }[];
}>;

export type MovementDaily = Envelope<{
  window_start: string;
  window_end: string;
  days: { date: string; weekday: number; steps: number | null; activity_min: number; court_min: number; recording: "samples" | "daily_total" | null }[];
  weekdays: { weekday: number; steps: Quart; activity_min_median: number | null }[];
  complete_weeks: string[];
  split_supported: false;
}>;

const GAIT: { key: GaitKey; label: string; d: number }[] = [
  { key: "walking_speed_m_s", label: "Walking speed", d: 2 },
  { key: "walking_step_length_m", label: "Step length", d: 1 },
  { key: "walking_double_support_pct", label: "Double support", d: 1 },
  { key: "walking_asymmetry_pct", label: "Asymmetry", d: 1 },
];
const LAGS = [
  { k: "-1", label: "Day before", short: "Day before" },
  { k: "+1", label: "Day after", short: "Day after" },
  { k: "+2", label: "Two days after", short: "2 days after" },
] as const;
const DOW = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

/** Table cells and focus rings use Afterburn tokens only; the kit owns the chart chrome. */
const th = "text-left font-medium pr-4 pb-2 text-[11px] uppercase tracking-[.06em] text-[var(--text-muted)] border-b border-[var(--hairline-strong)] align-bottom";
const td = "pr-4 py-1.5 tabular-nums align-top border-b border-[var(--hairline)]";
const rowHead = `${td} font-normal text-left text-[var(--text-primary)]`;
const focus = "focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--series-3)]";
const capText = "text-[12px] leading-[1.5] text-[var(--text-dim)]";
const DATA_FONT = { fontFamily: "var(--font-data)" } as const;
const fmt = (v: number | null, d: number) => (v == null ? "no data" : v.toFixed(d));
const fy = (s: string) => `${fmtX(s)} ${s.slice(0, 4)}`;
const range = (q: Quart, d: number) => (q.n === 0 ? "no data" : `${fmt(q.median, d)} (${fmt(q.q1, d)}–${fmt(q.q3, d)})`);
/** The server stores SI; Rob reads imperial. Units not listed here show as served. */
const IMPERIAL: Record<string, { u: string; k: number }> = { "m/s": { u: "mph", k: 2.23694 }, m: { u: "in", k: 39.3701 } };
const disp = (unit: string) => IMPERIAL[unit] ?? { u: unit, k: 1 };
const sc = (v: number | null, k: number) => (v == null ? null : v * k);
const scq = (q: Quart, k: number): Quart => ({ ...q, median: sc(q.median, k), q1: sc(q.q1, k), q3: sc(q.q3, k) });

/**
 * A weekly median with the lowest and highest daily median of that week as violet edges.
 * Edges are separate series, so a week with no reading leaves all three open.
 */
function trend(name: string, color: string, med: (number | null)[], lo: (number | null)[], hi: (number | null)[]) {
  return [
    { name: `${name}, weekly median`, color, y: med },
    { name: "Highest day in the week", color: "var(--series-3)", y: hi },
    { name: "Lowest day in the week", color: "var(--series-3)", y: lo },
  ];
}

/** Newest reading and its age. Stale is stated in words and with a marker, never color alone. */
function Fresh({ f, asOf }: { f: Envelope<unknown>["freshness"]; asOf: string }) {
  return (
    <p className={`${capText} flex flex-wrap items-center gap-x-2`} role={f.stale ? "status" : undefined}>
      {f.stale && (
        <b className="px-1.5 py-px border border-[var(--series-3)] text-[var(--text-primary)] text-[11px] uppercase tracking-[.06em]" style={DATA_FONT}>
          ◆ Stale
        </b>
      )}
      <span>
        {f.newest_reading
          ? `Newest reading ${fy(f.newest_reading)}, ${f.age_days} day${f.age_days === 1 ? "" : "s"} before ${fy(asOf)}${f.stale ? `. Older than ${f.stale_after_days} days, so recent weeks may be missing, not zero.` : "."}`
          : "No reading on file."}
      </span>
    </p>
  );
}

function Status({ q, what }: { q: { isPending: boolean; isError: boolean; error: Error | null; refetch: () => unknown }; what: string }) {
  if (q.isPending) return <p className="k-empty" role="status">Loading {what}…</p>;
  if (q.isError)
    return (
      <div className="k-empty" role="alert">
        <p>Couldn&apos;t load {what}: {q.error?.message}</p>
        <button type="button" className={`mt-2 underline pointer-coarse:min-h-11 ${focus}`} onClick={() => q.refetch()}>
          Retry
        </button>
      </div>
    );
  return null;
}

/** The server says there is nothing to draw: show why, never an empty plot. */
function Insufficient({ what, reasons }: { what: string; reasons: string[] }) {
  return (
    <div className="k-empty" role="status">
      <p>Not enough {what} to draw yet.</p>
      <ul className="mt-2 list-disc pl-5 space-y-1">
        {reasons.map((r) => (
          <li key={r}>{r}</li>
        ))}
      </ul>
    </div>
  );
}

function Method({ reasons, children }: { reasons: string[]; children?: React.ReactNode }) {
  return (
    <details className={`mt-1 text-[12.5px] leading-[1.5] text-[var(--text-dim)] ${focus}`}>
      <summary className={`cursor-pointer min-h-8 pointer-coarse:min-h-11 flex items-center text-[var(--text-muted)] ${focus}`} style={DATA_FONT}>
        Method and limits
      </summary>
      <ul className="mt-2 list-disc pl-5 space-y-1">
        {reasons.map((r) => (
          <li key={r}>{r}</li>
        ))}
      </ul>
      {children}
    </details>
  );
}

function Picker<T extends string>({ label, options, value, onChange }: { label: string; options: { key: T; label: string }[]; value: T; onChange: (v: T) => void }) {
  return (
    <div role="group" aria-label={label} className="lf-tabs flex-wrap">
      {options.map((o) => (
        <button key={o.key} type="button" className={value === o.key ? "on" : ""} aria-pressed={value === o.key} onClick={() => onChange(o.key)}>
          {o.label}
        </button>
      ))}
    </div>
  );
}

/** One chart's key: swatch, name and unit, so the plot is readable without the guide. */
function Key({ items }: { items: { color?: string; dashed?: boolean; label: string }[] }) {
  return (
    <div className="k-legend" style={{ marginTop: 0 }}>
      {items.map((it) => (
        <span key={it.label}>
          {it.dashed ? (
            <i aria-hidden style={{ width: 0, height: 11, background: "none", borderLeft: "2px dashed var(--text-dim)", transform: "none" }} />
          ) : (
            <i aria-hidden style={{ background: it.color }} />
          )}
          {it.label}
        </span>
      ))}
    </div>
  );
}

function Chart({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <figure className="flex flex-col gap-1.5 m-0">
      <figcaption className="text-[11px] uppercase tracking-[.06em] text-[var(--text-muted)]" style={DATA_FONT}>
        {title}
      </figcaption>
      {children}
    </figure>
  );
}

function Table({ label, caption, children }: { label: string; caption: string; children: React.ReactNode }) {
  return (
    <div className={`overflow-x-auto ${focus}`} tabIndex={0} role="region" aria-label={label}>
      <table className="text-[12px]" style={DATA_FONT}>
        <caption className="text-left text-[var(--text-dim)] pb-2">{caption}</caption>
        {children}
      </table>
    </div>
  );
}

type Row = { label: string; q: Quart; color: string };

/** Median point and middle-half interval per row on one shared scale. The point is the estimate; violet is the spread. */
function Intervals({ rows, unit, d, label }: { rows: Row[]; unit: string; d: number; label: string }) {
  const [ref, W] = useWidth();
  const have = rows.filter((r) => r.q.n > 0 && r.q.q1 != null && r.q.q3 != null && r.q.median != null);
  if (!have.length) return <div ref={ref} className="k-empty">No lag has a reading yet.</div>;
  const ticks = niceTicks(Math.min(...have.map((r) => r.q.q1!)), Math.max(...have.map((r) => r.q.q3!)), 3);
  const lo = ticks[0];
  const hi = ticks[ticks.length - 1];
  const RH = 22;
  const P = { l: 96, r: 40, t: 6, b: 24 };
  const H = P.t + rows.length * RH + P.b;
  const x = (v: number) => P.l + ((v - lo) / (hi - lo || 1)) * (W - P.l - P.r);
  return (
    <div className="k-chart" ref={ref}>
      <svg width={W} height={H} viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`${label}. Median and middle half per day, in ${unit}. The table below lists every value.`}>
        {ticks.map((t) => (
          <g key={t}>
            <line x1={x(t)} x2={x(t)} y1={P.t} y2={H - P.b} className={t === lo ? "k-axis" : "k-gridline"} />
            <text x={x(t)} y={H - 6} className="k-tick" textAnchor="middle">
              {t.toFixed(d)}
            </text>
          </g>
        ))}
        {rows.map((r, i) => {
          const cy = P.t + i * RH + RH / 2;
          const ok = r.q.n > 0 && r.q.q1 != null && r.q.q3 != null && r.q.median != null;
          return (
            <g key={r.label}>
              {i % 2 === 0 && (
                <text x={P.l - 10} y={cy + 4} className="k-tick" textAnchor="end">
                  {r.label.split("|")[0]}
                </text>
              )}
              {ok ? (
                <>
                  <rect x={x(r.q.q1!)} y={cy - 5} width={Math.max(2, x(r.q.q3!) - x(r.q.q1!))} height={10} fill="var(--chart-band)" stroke="var(--series-3)" strokeWidth={1} />
                  <rect x={x(r.q.median!) - 5} y={cy - 5} width={10} height={10} transform={`rotate(45 ${x(r.q.median!)} ${cy})`} fill={r.color} stroke="var(--card)" strokeWidth={1.5} />
                  <text x={x(r.q.q3!) + 8} y={cy + 4} className="k-tick">
                    n={r.q.n}
                  </text>
                </>
              ) : (
                <text x={P.l + 6} y={cy + 4} className="k-tick">
                  no data
                </text>
              )}
            </g>
          );
        })}
      </svg>
    </div>
  );
}

// ── Recovery → Walking after court days ─────────────────────────────────────

export function GaitAfterCourtView() {
  const q = useQuery({ queryKey: ["walking", "gait-after-court"], queryFn: () => get<GaitAfterCourt>("/api/walking/gait-after-court?weeks=52") });
  const [metric, setMetric] = useState<GaitKey>("walking_speed_m_s");
  if (!q.data) return <Status q={q} what="walking data" />;
  const { data, reasons, counts, status, freshness, as_of } = q.data;
  if (status === "insufficient") return <Insufficient what="walking or court data" reasons={reasons} />;
  const g = GAIT.find((x) => x.key === metric)!;
  const { u: unit, k: kf } = disp(data.units[metric]);
  const labels = data.history.map((w) => w.week);
  const marks = data.history.filter((w) => w.court_dates.length > 0).map((w) => ({ at: w.week, label: "" }));
  const gaps = data.history.filter((w) => w[metric].n_days === 0).length;
  const changes = data.history.filter((w, i) => i > 0 && w.eras.join() !== data.history[i - 1].eras.join() && w.eras.length && data.history[i - 1].eras.length);
  const lag = data.lags[metric];
  const after = lag["+1"];
  const before = lag["-1"];
  const rows: Row[] = LAGS.flatMap(({ k, short }) => [
    { label: `${short}|all`, q: scq(lag[k].all, kf), color: "var(--series-1)" },
    { label: `${short}|isolated`, q: scq(lag[k].isolated, kf), color: "var(--series-2)" },
  ]);
  return (
    <div className="flex flex-col gap-4">
      <Picker label="Walking measure" options={GAIT} value={metric} onChange={setMetric} />
      <p className="text-[14px] leading-[1.55]">
        {g.label} the day after a court date: median {fmt(sc(after.all.median, kf), g.d)} {unit} across {after.all.n} dates, against {fmt(sc(before.all.median, kf), g.d)} {unit} the
        day before across {before.all.n}. {after.window_overlaps_other_court} of the day-after values sit within {data.overlap_span_days} days of another court date, so only {after.isolated.n} are isolated.
      </p>
      <Chart title={`${g.label}, weekly median (${unit})`}>
        <Key items={[{ dashed: true, label: "week with court" }]} />
        <Lines labels={labels} series={trend(g.label, "var(--series-1)", data.history.map((w) => sc(w[metric].median, kf)), data.history.map((w) => sc(w[metric].min, kf)), data.history.map((w) => sc(w[metric].max, kf)))} marks={marks} fmt={(v) => v.toFixed(g.d)} height={170} />
        <p className={capText}>
          Weekly median of daily medians, {fy(data.window_start)} to {fy(data.window_end)}. Open breaks are weeks with no reading ({gaps}).
          {changes.length > 0 && ` Recording method changed in the week of ${fmtX(changes[changes.length - 1].week)}.`}
        </p>
        <Fresh f={freshness} asOf={as_of} />
      </Chart>
      <Chart title={`${g.label} around ${String(counts.court_dates)} court dates (${unit})`}>
        <Key
          items={[
            { color: "var(--series-1)", label: "all dates" },
            { color: "var(--series-2)", label: `no other court within ${data.overlap_span_days} days` },
            { color: "var(--series-3)", label: "middle half" },
          ]}
        />
        <Intervals rows={rows} unit={unit} d={g.d} label={`${g.label} before and after court dates`} />
      </Chart>
      <Table label={`${g.label} around court dates, table`} caption={`${g.label} (${unit}) around ${String(counts.court_dates)} court dates: median (middle half)`}>
        <thead>
          <tr>
            <th scope="col" className={th}>Day</th>
            <th scope="col" className={th}>All dates</th>
            <th scope="col" className={th}>No other court within {data.overlap_span_days} days</th>
            <th scope="col" className={th}>Lag day is court</th>
            <th scope="col" className={th}>Lag day has lifting</th>
            <th scope="col" className={th}>No reading</th>
          </tr>
        </thead>
        <tbody>
          {LAGS.map(({ k, label }) => {
            const s = lag[k];
            return (
              <tr key={k}>
                <th scope="row" className={rowHead}>{label}</th>
                <td className={td}>{range(scq(s.all, kf), g.d)} · n={s.all.n}</td>
                <td className={td}>{range(scq(s.isolated, kf), g.d)} · n={s.isolated.n}</td>
                <td className={td}>{s.lag_day_is_court}</td>
                <td className={td}>{s.lag_day_is_lift}</td>
                <td className={td}>{s.missing}</td>
              </tr>
            );
          })}
        </tbody>
      </Table>
      <Method reasons={reasons}>
        <p className="mt-2">
          {data.lab_eligible
            ? "Enough isolated court dates at every lag for a Lab question, which would also need weekday, lifting and device coverage."
            : "Not eligible for a Lab question yet."}
        </p>
      </Method>
    </div>
  );
}

// ── Recovery → Walking heart rate over time ─────────────────────────────────

const median = (xs: number[]) => {
  const s = [...xs].sort((a, b) => a - b);
  const m = s.length >> 1;
  return s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2;
};

export function WalkingHrView() {
  const q = useQuery({ queryKey: ["walking", "hr-weekly"], queryFn: () => get<WalkingHr>("/api/walking/hr-weekly?weeks=104") });
  if (!q.data) return <Status q={q} what="walking heart rate" />;
  const { data, reasons, counts, status, freshness, as_of } = q.data;
  if (status === "insufficient") return <Insufficient what="walking heart rate" reasons={reasons} />;
  const w = data.weeks;
  const labels = w.map((x) => x.week);
  const withHr = w.filter((x) => x.hr_median != null);
  const early = withHr.slice(0, 8);
  const recent = withHr.slice(-8);
  const span = (xs: typeof withHr) => (xs.length ? `${fy(xs[0].week)} to ${fy(xs[xs.length - 1].week)}` : "no weeks");
  const stat = (xs: typeof withHr) => {
    const v = xs.map((x) => x.hr_median!);
    return v.length ? `${median(v).toFixed(1)} bpm (weeks ranged ${Math.min(...v).toFixed(0)}–${Math.max(...v).toFixed(0)})` : "no data";
  };
  const last = w.slice(-12).reverse();
  const sp = disp(data.units.speed);
  return (
    <div className="flex flex-col gap-4">
      <p className="text-[14px] leading-[1.55]">
        Weekly median walking heart rate was {stat(early)} in the first {early.length} weeks with readings ({span(early)}) and {stat(recent)} in the latest {recent.length} ({span(recent)}), from{" "}
        {String(counts.hr_days)} days. Walking speed is drawn separately; {String(counts.matched_days)} days have both.
      </p>
      <Chart title="Walking heart rate, weekly median (bpm)">
        <Lines labels={labels} series={trend("Walking heart rate", "var(--series-1)", w.map((x) => x.hr_median), w.map((x) => x.hr_min), w.map((x) => x.hr_max))} fmt={(v) => `${Math.round(v)}`} height={150} />
        <p className={capText}>{fy(data.window_start)} to {fy(data.window_end)}. Open breaks are weeks with no reading.</p>
        <Fresh f={freshness} asOf={as_of} />
      </Chart>
      <Chart title={`Walking speed, weekly median (${sp.u})`}>
        <Lines labels={labels} series={trend("Walking speed", "var(--series-2)", w.map((x) => sc(x.speed_median, sp.k)), w.map((x) => sc(x.speed_min, sp.k)), w.map((x) => sc(x.speed_max, sp.k)))} fmt={(v) => v.toFixed(2)} height={120} />
        <p className={capText}>Same weeks, its own scale. Not a ratio and not a fixed-workload test.</p>
      </Chart>
      <Table label="Walking heart rate and speed by week, table" caption="Latest 12 weeks">
        <thead>
          <tr>
            <th scope="col" className={th}>Week of</th>
            <th scope="col" className={th}>Heart rate (bpm)</th>
            <th scope="col" className={th}>Days</th>
            <th scope="col" className={th}>Speed ({sp.u})</th>
            <th scope="col" className={th}>Days</th>
            <th scope="col" className={th}>Days with both</th>
          </tr>
        </thead>
        <tbody>
          {last.map((x) => (
            <tr key={x.week}>
              <th scope="row" className={rowHead}>{fmtX(x.week)}</th>
              <td className={td}>{fmt(x.hr_median, 0)}</td>
              <td className={td}>{x.hr_days}</td>
              <td className={td}>{fmt(sc(x.speed_median, sp.k), 2)}</td>
              <td className={td}>{x.speed_days}</td>
              <td className={td}>{x.matched_days}</td>
            </tr>
          ))}
        </tbody>
      </Table>
      <Method reasons={reasons}>
        <p className="mt-2">Historical standardized tests, kept on their own scale and out of coaching:</p>
        <ul className="mt-1 pl-5 list-disc">
          {data.historical_tests.map((t) => (
            <li key={t.metric}>
              {t.metric === "six_min_walk_test_m" ? "Six-minute walk" : "One-minute heart-rate recovery"}: {t.n} readings, last {t.last_date ? fy(t.last_date) : "never"}
            </li>
          ))}
        </ul>
      </Method>
    </div>
  );
}

// ── Body → Movement outside logged activity ─────────────────────────────────

const ZERO = [{ y: 0, label: "" }];

export function MovementDailyView() {
  const q = useQuery({ queryKey: ["walking", "movement-daily"], queryFn: () => get<MovementDaily>("/api/walking/movement-daily?weeks=8") });
  if (!q.data) return <Status q={q} what="daily movement" />;
  const { data, reasons, counts, status, freshness, as_of } = q.data;
  if (status === "insufficient") return <Insufficient what="step data" reasons={reasons} />;
  const labels = data.days.map((d) => d.date);
  const gaps = data.days.filter((d) => d.steps == null);
  return (
    <div className="flex flex-col gap-4">
      <p className="text-[14px] leading-[1.55]">
        Daily steps beside logged activity minutes for the last {`${data.days.length / 7} complete weeks`} ({fy(data.window_start)} to {fy(data.window_end)}). Steps can&apos;t yet be split
        into inside and outside workouts, so this shows daily totals only{gaps.length ? `, with ${gaps.length} days missing` : ""}.
      </p>
      <Chart title="Steps per day">
        <Key items={[{ color: "var(--series-1)", label: "Steps per day" }]} />
        <Lines labels={labels} series={[{ name: "Steps per day", color: "var(--series-1)", y: data.days.map((d) => d.steps) }]} refs={ZERO} fmt={(v) => (v % 1000 === 0 ? `${v / 1000}k` : Math.round(v).toLocaleString("en-US"))} height={150} />
        <p className={capText}>Open breaks are days with no step total, not zero.</p>
        <Fresh f={freshness} asOf={as_of} />
      </Chart>
      <Chart title="Logged activity per day (minutes)">
        <Key items={[{ color: "var(--series-2)", label: "Logged activity, minutes" }]} />
        <Lines labels={labels} series={[{ name: "Logged activity minutes per day", color: "var(--series-2)", y: data.days.map((d) => d.activity_min) }]} refs={ZERO} fmt={(v) => `${Math.round(v)}`} height={110} />
        <p className={capText}>Every source merged, so overlapping logs count once.</p>
      </Chart>
      <Table
        label="Steps and activity by weekday, table"
        caption={`Like weekdays over ${String(counts.complete_weeks)} complete week${counts.complete_weeks === 1 ? "" : "s"} (every day has a step total)`}
      >
        <thead>
          <tr>
            <th scope="col" className={th}>Day</th>
            <th scope="col" className={th}>Steps, median (middle half)</th>
            <th scope="col" className={th}>Weeks</th>
            <th scope="col" className={th}>Activity min, median</th>
          </tr>
        </thead>
        <tbody>
          {data.weekdays.map((w) => (
            <tr key={w.weekday}>
              <th scope="row" className={rowHead}>{DOW[w.weekday]}</th>
              <td className={td}>{range(w.steps, 0)}</td>
              <td className={td}>{w.steps.n}</td>
              <td className={td}>{fmt(w.activity_min_median, 0)}</td>
            </tr>
          ))}
        </tbody>
      </Table>
      <Method reasons={reasons}>
        {gaps.length > 0 && <p className="mt-2">Days with no step total: {gaps.map((d) => fmtX(d.date)).join(", ")}.</p>}
      </Method>
    </div>
  );
}
