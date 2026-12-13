"use client";

import "./cut-review.css";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { Lines, niceTicks, useWidth } from "@/components/kit";

// Types and fetch live here until wiring moves them into lib/api.ts (docs/audits/pc-cutreview-wiring.md).
interface Lift {
  exercise: string; verdict: "held" | "higher" | "lower" | "unknown"; reason: string | null; position?: string;
  recent_lbs?: number; baseline_lbs?: number; delta_lbs?: number; noise_band_lbs?: number; review?: boolean; note?: string;
}
interface Span { from: string; to: string; weeks: string }
export interface CutReviewReport {
  as_of: string; status: string; reasons: string[];
  data:
    | { phase: string; label: string; visible: false }
    | {
        phase: "cut"; label: string; visible: true; success: string; claims: string;
        strength: {
          windows: { recent: Span; baseline: Span }; denominator: number; held: number; changed: number; changed_higher: number;
          changed_lower: number; unknown: number; review: string[]; review_text: string | null; lifts: Lift[]; method: string;
        };
        conditioning: {
          windows: { recent: Span }; weeks: { week: string; court: number; structured: number; unidentified: number }[];
          court_minutes: number; court_weeks_recorded: number; structured_aerobic_minutes: number | null; structured_status: string;
          unidentified_minutes: number; court_coverage: string; configured_reference_min_wk: number; configured_reference_note: string;
          link: string; method: string;
        };
        weight: {
          windows: { recent: Span }; weeks: { week: string; weighins: number; mean_lbs: number | null; covered: boolean }[]; covered_weeks: number;
          seven_day_average: { lbs: number | null; weighins: number; through: string | null; as_of: string };
          trend: null | { from_week: string; to_week: string; change_lbs: number; noise_band_lbs: number | null; direction: string };
          trend_status: string;
        };
        waist: {
          readings: { date: string; inches: number }[]; consistent_count: number; excluded_other_source: number;
          trend: null | { from: string; to: string; change_in: number }; status: string;
        };
        decision: { kind: string; text: string };
      };
}

const BASE = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8000";
async function load(): Promise<CutReviewReport> {
  const res = await fetch(`${BASE}/api/training/cut-review`, { cache: "no-store" });
  if (!res.ok) throw new Error(`${res.status} /api/training/cut-review`);
  return res.json();
}

const md = (iso: string) => new Date(`${iso}T12:00:00Z`).toLocaleDateString("en-US", { month: "short", day: "numeric", timeZone: "UTC" });
const range = (s: Span) => `${md(s.from)} to ${md(s.to)} (${s.weeks} weeks)`;
const sgn = (n: number, unit: string) => `${n > 0 ? "+" : n < 0 ? "−" : ""}${Math.abs(n)} ${unit}`;

function Spark({ pts, label, kind }: { pts: { week: string; v: number | null }[]; label: string; kind: "line" | "bars" }) {
  const [ref, W] = useWidth(360);
  const H = 76;
  const P = { l: 40, r: 8, t: 8, b: 20 };
  const vals = pts.flatMap((p) => (p.v == null ? [] : [p.v]));
  if (vals.length === 0) return <p className="cr-note">No values in these weeks.</p>;
  const lo0 = kind === "bars" ? 0 : Math.min(...vals);
  const hi0 = Math.max(...vals);
  const pad = kind === "bars" ? 0 : (hi0 - lo0) * 0.2 || 1;
  const ticks = niceTicks(lo0 - pad, hi0 + pad, 2);
  const lo = Math.min(ticks[0], lo0 - pad);
  const hi = Math.max(ticks[ticks.length - 1], hi0 + pad, lo + 1);
  const slot = (W - P.l - P.r) / pts.length;
  const x = (i: number) => P.l + slot * (i + 0.5);
  const y = (v: number) => P.t + (1 - (v - lo) / (hi - lo)) * (H - P.t - P.b);
  const known = pts.map((p, i) => ({ ...p, i })).filter((p) => p.v != null) as { week: string; v: number; i: number }[];
  if (kind === "line" && pts.length >= 2 && known.length >= 2) {
    return (
      <div className="cr-spark" role="img" aria-label={`${label}: ${pts.map((p) => `${md(p.week)} ${p.v ?? "no data"}`).join(", ")}`}>
        <span className="cr-cap">{label}</span>
        <Lines labels={pts.map((p) => p.week)} series={[{ name: label, color: "var(--series-1)", y: pts.map((p) => p.v) }]} height={120} fmt={(v) => String(Math.round(v * 10) / 10)} />
      </div>
    );
  }
  return (
    <div className="cr-spark" ref={ref}>
      <span className="cr-cap">{label}</span>
      <svg width={W} height={H} role="img" aria-label={`${label}: ${pts.map((p) => `${md(p.week)} ${p.v ?? "no data"}`).join(", ")}`}>
        {ticks.map((t) => (
          <g key={t}>
            <line x1={P.l} x2={W - P.r} y1={y(t)} y2={y(t)} className="tr-week" />
            <text x={P.l - 6} y={y(t) + 4} textAnchor="end" className="tr-tick">{t}</text>
          </g>
        ))}
        {kind === "line" && known.length > 1 && <path className="cr-line" d={known.map((p, k) => `${k ? "L" : "M"}${x(p.i).toFixed(1)},${y(p.v).toFixed(1)}`).join("")} />}
        {pts.map((p, i) =>
          p.v == null ? (
            <text key={p.week} x={x(i)} y={H - 26} textAnchor="middle" className="cr-miss">no data</text>
          ) : kind === "bars" ? (
            <rect key={p.week} x={x(i) - Math.min(18, slot * 0.3)} y={y(p.v)} width={Math.min(36, slot * 0.6)} height={y(lo) - y(p.v)} className="cr-bar" rx={2}>
              <title>{`week of ${md(p.week)}: ${p.v}`}</title>
            </rect>
          ) : (
            <circle key={p.week} cx={x(i)} cy={y(p.v)} r={3.5} className="cr-dot"><title>{`week of ${md(p.week)}: ${p.v}`}</title></circle>
          ),
        )}
        {pts.map((p, i) => (
          <text key={`l${p.week}`} x={x(i)} y={H - 4} textAnchor="middle" className="tr-tick">{md(p.week)}</text>
        ))}
      </svg>
    </div>
  );
}

function Shell({ children }: { children: React.ReactNode }) {
  return <section className="tr-card cr" id="cut-review" aria-labelledby="cr-h">{children}</section>;
}

export function CutReview() {
  const q = useQuery({ queryKey: ["cut-review"], queryFn: load, staleTime: 5 * 60 * 1000 });
  if (q.error && !q.data) {
    return (
      <Shell>
        <p className="tr-err" role="alert">
          Couldn&apos;t load the cut review: {String(q.error)}{" "}
          <button className="btn btn-ghost" onClick={() => q.refetch()}>Retry</button>
        </p>
      </Shell>
    );
  }
  const d = q.data?.data;
  if (!d || !d.visible) return null;
  const { strength: s, conditioning: c, weight: w, waist, decision } = d;
  const decided = s.held + s.changed;
  const unknownWhy = Array.from(new Set(s.lifts.filter((l) => l.verdict === "unknown" && l.reason).map((l) => l.reason as string))).slice(0, 3);
  return (
    <Shell>
      <div className="cr-head">
        <span className="tr-label">{d.label} · retention check</span>
        <h3 id="cr-h">Cut review</h3>
        <p>{d.success}</p>
      </div>

      <div className="cr-row">
        <div className="cr-name">
          <b>Strength</b>
          <span>{range(s.windows.recent)} against the {s.windows.baseline.weeks} weeks before</span>
        </div>
        <div>
          <div className="cr-fig">
            <b>{s.held}</b><span>held</span>
            <b>{s.changed}</b><span>changed{s.changed ? ` (${s.changed_higher} higher, ${s.changed_lower} lower)` : ""}</span>
            <b>{s.unknown}</b><span>unknown</span>
            <span>of {s.denominator} lifts trained in the window</span>
          </div>
          <p className="cr-sent">
            {decided === 0
              ? "No lift has enough like-for-like weeks to judge yet."
              : `${s.held} of ${decided} judged lifts stayed within their own noise band.`}
          </p>
          {s.review_text && <p className="cr-warn" role="note">{s.review.join(", ")}: {s.review_text}</p>}
          <details>
            <summary>Lifts, noise bands and why some are unknown</summary>
            <p className="cr-note">{s.method}</p>
            {unknownWhy.length > 0 && <p className="cr-note">Most common reasons a lift is unknown: {unknownWhy.join("; ")}.</p>}
            <div className="cr-scroll">
              <table className="cr-table">
                <caption className="tr-label" style={{ textAlign: "left", paddingBottom: 6 }}>Absolute estimated 1RM in lb; “–” means no verdict</caption>
                <thead><tr><th scope="col">Lift</th><th scope="col">Recent</th><th scope="col">Before</th><th scope="col">Band ±</th><th scope="col">Read</th></tr></thead>
                <tbody>
                  {s.lifts.map((l) => (
                    <tr key={l.exercise}>
                      <td>{l.exercise}</td>
                      <td>{l.recent_lbs ?? "–"}</td>
                      <td>{l.baseline_lbs ?? "–"}</td>
                      <td>{l.noise_band_lbs ?? "–"}</td>
                      <td>{l.verdict === "unknown" ? "unknown" : l.verdict}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </details>
        </div>
      </div>

      <div className="cr-row">
        <div className="cr-name">
          <b>Conditioning</b>
          <span>{range(c.windows.recent)}</span>
        </div>
        <div>
          <div className="cr-fig">
            <b>{c.court_minutes}</b><span>recorded court min in {c.court_weeks_recorded} of {c.weeks.length} weeks</span>
            <b>{c.structured_aerobic_minutes ?? "unknown"}</b><span>structured low-impact aerobic min</span>
          </div>
          <Spark pts={c.weeks.map((x) => ({ week: x.week, v: x.structured }))} label="Structured aerobic minutes per week" kind="bars" />
          <p className="cr-sent">
            Court coverage is unknown, so a week with no entry is not a rest week. Structured aerobic work: {c.structured_status}.
            {c.unidentified_minutes > 0 ? ` ${c.unidentified_minutes} minutes of unidentified activity are not counted as aerobic work.` : ""}
          </p>
          <p className="cr-note">Configured reference {c.configured_reference_min_wk} min/week of non-court cardio, {c.configured_reference_note}. {c.method}</p>
          <div className="cr-links"><Link href={c.link}>Aerobic base →</Link></div>
        </div>
      </div>

      <div className="cr-row">
        <div className="cr-name">
          <b>Weight and waist</b>
          <span>{range(w.windows.recent)}</span>
        </div>
        <div>
          <div className="cr-fig">
            <b>{w.seven_day_average.lbs ?? "unknown"}</b>
            <span>
              lb 7-day average{w.seven_day_average.lbs != null ? `, ${w.seven_day_average.weighins} weigh-ins through ${md(w.seven_day_average.through ?? w.seven_day_average.as_of)}` : ""}
            </span>
            <b>{w.covered_weeks}</b><span>of {w.weeks.length} weeks covered (3+ weigh-ins)</span>
          </div>
          <Spark pts={w.weeks.map((x) => ({ week: x.week, v: x.mean_lbs }))} label="Weekly mean weight in pounds" kind="line" />
          <p className="cr-sent">
            {w.trend
              ? w.trend.direction === "steady"
                ? `Weight is steady within day-to-day variation (${sgn(w.trend.change_lbs, "lb")} from ${md(w.trend.from_week)} to ${md(w.trend.to_week)}).`
                : `Weekly mean weight went ${sgn(w.trend.change_lbs, "lb")} from ${md(w.trend.from_week)} to ${md(w.trend.to_week)}, beyond day-to-day variation.`
              : `No trend yet: ${w.trend_status}.`}
          </p>
          <p className="cr-note">
            Waist (same-method tape only):{" "}
            {waist.trend
              ? `${sgn(waist.trend.change_in, "in")} from ${md(waist.trend.from)} to ${md(waist.trend.to)}.`
              : `${waist.status}.`}
            {waist.readings.length > 0 ? ` Readings: ${waist.readings.map((r) => `${md(r.date)} ${r.inches} in`).join(", ")}.` : ""}
            {waist.excluded_other_source > 0 ? ` ${waist.excluded_other_source} reading from another source is left out.` : ""}
          </p>
          <div className="cr-links"><Link href="/body#tape">Tape progress →</Link><Link href="/body#composition">Weight on Body →</Link></div>
        </div>
      </div>

      <div className="cr-decide" role="status">
        <b>Decision</b>
        <p>{decision.text}</p>
      </div>
    </Shell>
  );
}
