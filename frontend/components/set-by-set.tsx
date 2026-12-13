"use client";

import "./set-by-set.css";
import { useState } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { niceTicks, useWidth } from "@/components/kit";

// Types and fetch live here until wiring moves them into lib/api.ts (docs/audits/pc-setbyset-wiring.md).
interface SbsSet { n: number; reps: number; rpe: number | null; set_type: string }
interface SbsSession {
  id: string; date: string; name: string; side: string | null; equipment: string; load_lbs: number; unit: string;
  position: number | null; of: number | null; bucket: string; superset: boolean; order_known: boolean;
  note_flags: string[]; sets: SbsSet[]; set_count: number; total_reps: number; final_minus_first: number | null;
}
export interface SbsReport {
  as_of: string; status: string; reasons: string[];
  counts: { raw: number; eligible: number; independent_units: number; excluded_by_reason: Record<string, number>; missing: Record<string, number> };
  data: {
    movement: string | null; load_key: number | null;
    movements: { id: string; label: string; sessions: number; last: string }[];
    loads: { load_key: number; label: string; sessions: number }[];
    sessions: SbsSession[];
    comparison: null | { a: SbsSession; b: SbsSession; table: { n: number; a: SbsSet | null; b: SbsSet | null }[]; warnings: string[]; sentence: string; selected_by: string };
    buckets: Record<string, string>;
    ingest_audit: Record<string, string | number | boolean>;
    method: string;
  };
}
type Sel = { movement: string | null; load: number | null; a: string | null; b: string | null };

const BASE = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8000";
async function load(sel: Sel): Promise<SbsReport> {
  const q = new URLSearchParams();
  if (sel.a && sel.b) { q.set("a", sel.a); q.set("b", sel.b); }
  else { if (sel.movement) q.set("movement", sel.movement); if (sel.load != null) q.set("load", String(sel.load)); }
  const res = await fetch(`${BASE}/api/training/set-compare?${q}`, { cache: "no-store" });
  if (!res.ok) throw new Error(`${res.status} /api/training/set-compare`);
  return res.json();
}

const KEY = "sbs-selection";
const EMPTY: Sel = { movement: null, load: null, a: null, b: null };
// The selection survives leaving for an evidence link and coming back, for this tab only.
function restore(): Sel {
  if (typeof window === "undefined") return EMPTY;
  try {
    const s = sessionStorage.getItem(KEY);
    return s ? (JSON.parse(s) as Sel) : EMPTY;
  } catch {
    return EMPTY;
  }
}
const fmt = (iso: string) => new Date(`${iso}T12:00:00Z`).toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric", timeZone: "UTC" });
const lbs = (s: SbsSession) => `${s.load_lbs} lb${s.unit === "each hand" ? " each hand" : ""}`;
const rpe = (n: number | null) => (n == null ? "–" : String(n));
const sgn = (n: number | null) => (n == null ? "–" : n > 0 ? `+${n}` : String(n));

function PairedBars({ a, b, table }: { a: SbsSession; b: SbsSession; table: NonNullable<SbsReport["data"]["comparison"]>["table"] }) {
  const [ref, W] = useWidth(640);
  const H = 220;
  const P = { l: 52, r: 12, t: 22, b: 70 };
  const n = table.length;
  const max = Math.max(1, ...table.flatMap((r) => [r.a?.reps ?? 0, r.b?.reps ?? 0]));
  const ticks = niceTicks(0, max, 4);
  const hi = Math.max(ticks[ticks.length - 1], max);
  const y = (v: number) => P.t + (1 - v / hi) * (H - P.t - P.b);
  const slot = (W - P.l - P.r) / n;
  const bw = Math.max(6, Math.min(30, slot * 0.34));
  const cx = (i: number) => P.l + slot * (i + 0.5);
  const base = y(0);
  return (
    <div className="sbs-chart" ref={ref}>
      <svg width={W} height={H} role="img" aria-label={`Reps per set, A ${fmt(a.date)} against B ${fmt(b.date)}; the table below has every value`}>
        {ticks.map((t) => (
          <g key={t}>
            <line x1={P.l} x2={W - P.r} y1={y(t)} y2={y(t)} className="k-gridline" />
            <text x={P.l - 8} y={y(t) + 4} textAnchor="end" className="tr-tick">{t}</text>
          </g>
        ))}
        <text x={P.l - 8} y={12} textAnchor="end" className="tr-tick">reps</text>
        {table.map((r, i) => (
          <g key={r.n}>
            {([[r.a, -bw - 1, "sbs-bar-a", "A"], [r.b, 1, "sbs-bar-b", "B"]] as const).map(([s, dx, cls, tag]) =>
              s ? (
                <g key={tag}>
                  <rect x={cx(i) + dx} y={y(s.reps)} width={bw} height={base - y(s.reps)} className={cls} >
                    <title>{`${tag}, set ${r.n}: ${s.reps} reps, RPE ${rpe(s.rpe)}`}</title>
                  </rect>
                  <text x={cx(i) + dx + bw / 2} y={y(s.reps) - 5} textAnchor="middle" className="sbs-val">{s.reps}</text>
                </g>
              ) : (
                <text key={tag} x={cx(i) + dx + bw / 2} y={base - 6} textAnchor="middle" className="sbs-gap">no set</text>
              ),
            )}
            <text x={cx(i)} y={base + 16} textAnchor="middle" className="tr-tick">{r.n}</text>
            <text x={cx(i)} y={base + 44} textAnchor="middle" className="sbs-rpe-a">{r.a ? rpe(r.a.rpe) : ""}</text>
            <text x={cx(i)} y={base + 60} textAnchor="middle" className="sbs-rpe-b">{r.b ? rpe(r.b.rpe) : ""}</text>
          </g>
        ))}
        <line x1={P.l} x2={W - P.r} y1={base} y2={base} className="k-axis" />
        <text x={P.l - 8} y={base + 16} textAnchor="end" className="tr-tick">set</text>
        <text x={P.l - 8} y={base + 44} textAnchor="end" className="sbs-rpe-a">A RPE</text>
        <text x={P.l - 8} y={base + 60} textAnchor="end" className="sbs-rpe-b">B RPE</text>
      </svg>
    </div>
  );
}

export function SetBySet() {
  const [sel, setSel] = useState<Sel>(restore);
  const change = (next: Sel) => {
    setSel(next);
    try { sessionStorage.setItem(KEY, JSON.stringify(next)); } catch { /* see above */ }
  };
  const q = useQuery({ queryKey: ["set-compare", sel], queryFn: () => load(sel), staleTime: 5 * 60 * 1000, placeholderData: keepPreviousData });
  const counts = q.data?.counts;
  const d = q.data?.data;
  const c = d?.comparison ?? null;
  return (
    <section className="tr-card sbs scroll-mt-24" id="set-by-set" aria-labelledby="sbs-h">
      <div className="sbs-head">
        <div>
          <span className="tr-label">Strength · every set, not just the best</span>
          <h3 id="sbs-h">Set by set</h3>
        </div>
      </div>
      {q.error && !d ? (
        <p className="tr-err" role="alert">
          Couldn&apos;t load set comparison: {String(q.error)}{" "}
          <button className="btn btn-ghost" onClick={() => q.refetch()}>Retry</button>
        </p>
      ) : !d ? (
        <div className="ts-skeleton tr-skel" role="status" aria-label="Loading set comparison" style={{ height: 420 }} />
      ) : (
        <>
          <div className="sbs-pick">
            <label>
              <span className="tr-label">Movement</span>
              <select value={d.movement ?? ""} onChange={(e) => change({ movement: e.target.value, load: null, a: null, b: null })}>
                {d.movements.map((m) => (
                  <option key={m.id} value={m.id}>{m.label} · {m.sessions}</option>
                ))}
              </select>
            </label>
            <label>
              <span className="tr-label">Exact load</span>
              <select value={d.load_key ?? ""} onChange={(e) => change({ movement: d.movement, load: Number(e.target.value), a: null, b: null })}>
                {d.loads.map((l) => (
                  <option key={l.load_key} value={l.load_key}>{l.label} · {l.sessions}</option>
                ))}
              </select>
            </label>
            {(["a", "b"] as const).map((side) => {
              const cur = c?.[side]?.id ?? "";
              return (
                <label key={side}>
                  <span className="tr-label">Session {side.toUpperCase()} · {side === "a" ? "earlier" : "later"}</span>
                  <select
                    value={cur}
                    onChange={(e) => {
                      const other = side === "a" ? c?.b?.id : c?.a?.id;
                      if (other) change({ movement: d.movement, load: d.load_key, a: side === "a" ? e.target.value : other, b: side === "a" ? other : e.target.value });
                    }}
                    disabled={!c}
                  >
                    {!c && <option value="">Not enough sessions</option>}
                    {d.sessions.map((s) => (
                      <option key={s.id} value={s.id}>{fmt(s.date)} · {s.set_count} sets</option>
                    ))}
                  </select>
                </label>
              );
            })}
          </div>
          {sel.a && sel.b && (
            <div className="sbs-run">
              <button className="btn btn-ghost" onClick={() => change({ movement: d.movement, load: d.load_key, a: null, b: null })}>Back to the latest comparable pair</button>
            </div>
          )}
          {q.isFetching && <span className="tr-label" role="status">Updating…</span>}
          {c ? (
            <>
              <div className="sbs-key" aria-hidden="false">
                <span><i className="sbs-a" />A · {fmt(c.a.date)}</span>
                <span><i className="sbs-b" />B · {fmt(c.b.date)}</span>
                <span>{lbs(c.a)} · {c.a.name}</span>
              </div>
              <p className="sbs-sentence">{c.sentence}</p>
              <div className="sbs-stats">
                {([["A", c.a], ["B", c.b]] as const).map(([tag, s]) => (
                  <div className="sbs-stat" key={tag}>
                    <span className="tr-label">{tag} · {s.set_count} sets</span>
                    <b>{s.total_reps} reps</b>
                    <span>final minus first: {sgn(s.final_minus_first)}</span>
                    <span>exercise {s.position ?? "unknown"}{s.of ? ` of ${s.of}` : ""} in the workout · {s.bucket}{s.superset ? " · superset" : ""}</span>
                  </div>
                ))}
              </div>
              <PairedBars a={c.a} b={c.b} table={c.table} />
              <p className="sbs-cap">Bars: reps per set, same set number side by side (A cyan, B pink). Rows under the bars: logged RPE, 1 to 10; “–” means not rated, “no set” means that session has no set there.</p>
              {c.warnings.length > 0 && (
                <div className="sbs-warn" role="note">
                  Read with care
                  <ul>{c.warnings.map((w) => <li key={w}>{w}</li>)}</ul>
                </div>
              )}
              <div className="sbs-scroll">
                <table className="sbs-table">
                  <caption className="tr-label" style={{ textAlign: "left", paddingBottom: 6 }}>Reps and RPE by set position; “–” is a missing value, an empty cell is a set that does not exist</caption>
                  <thead>
                    <tr><th scope="col">Set</th><th scope="col">A reps</th><th scope="col">A RPE</th><th scope="col">B reps</th><th scope="col">B RPE</th><th scope="col">B − A</th></tr>
                  </thead>
                  <tbody>
                    {c.table.map((r) => (
                      <tr key={r.n}>
                        <td>{r.n}</td>
                        <td>{r.a ? r.a.reps : ""}</td>
                        <td>{r.a ? rpe(r.a.rpe) : ""}</td>
                        <td>{r.b ? r.b.reps : ""}</td>
                        <td>{r.b ? rpe(r.b.rpe) : ""}</td>
                        <td>{r.a && r.b ? sgn(r.b.reps - r.a.reps) : ""}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          ) : (
            <>
              <p className="sbs-sentence">{q.data?.reasons[0] ?? "No comparable sessions yet."}</p>
              {d.sessions.length > 0 && (
                <ul className="sbs-hist" aria-label="Single-session history">
                  {d.sessions.slice(0, 6).map((s) => (
                    <li key={s.id}>
                      <span>{fmt(s.date)} · {lbs(s)}</span>
                      <span>{s.sets.map((x) => x.reps).join(" / ")} reps · {s.set_count} sets · exercise {s.position ?? "?"}</span>
                    </li>
                  ))}
                </ul>
              )}
            </>
          )}
          <details>
            <summary>Method and what ingest keeps</summary>
            <p>{d.method}</p>
            <p>{String(d.ingest_audit.set_type)}</p>
            <p>
              Eligible sessions {counts?.eligible} across {counts?.independent_units} workouts in the window. Excluded sets:{" "}
              {Object.entries(counts?.excluded_by_reason ?? {}).map(([k, v]) => `${k.replace(/_/g, " ")} ${v}`).join(", ")}. Sets without an exercise position: {String(d.ingest_audit.eligible_rows_without_exercise_position)}.
            </p>
            <p>Positions: {Object.entries(d.buckets).map(([k, v]) => `${k} = ${v}`).join("; ")}. A and B are always the earlier and later session, and A is always cyan, B pink.</p>
          </details>
        </>
      )}
    </section>
  );
}
