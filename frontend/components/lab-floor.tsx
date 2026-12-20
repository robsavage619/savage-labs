"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { motion } from "framer-motion";
import { api, type LabLane, type FeatureInfo, type NotebookEntry, type ResearchBelief, type ResearchHypothesis } from "@/lib/api";
import { Fill, useWidth } from "@/components/kit";
import { LabChallenges } from "@/components/lab-challenges";
import { toImperial } from "@/lib/imperial";
import { reviewerState } from "@/lib/lab-health";

/**
 * The research floor: the Lab redrawn as a team at work. Forecast desk first
 * (can the team predict you?), then what it believes as probability curves,
 * the questions moving through review, the agents' own back-and-forth, where
 * the forecast is wrong, and what the team can see. Every value renders as
 * the research routes serve it.
 */

const STALE = 5 * 60 * 1000;
const ease = [0.22, 1, 0.36, 1] as const;
const signed = (v: number, d = 1) => `${v > 0 ? "+" : v < 0 ? "−" : ""}${Math.abs(v).toFixed(d)}`;
const MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const short = (iso: string) => `${MON[+iso.slice(5, 7) - 1]} ${+iso.slice(8, 10)}`;
const when = (iso: string) => new Date(iso).toLocaleString("en-US", { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });

const useBeliefs = () => useQuery({ queryKey: ["research-beliefs"], queryFn: api.researchBeliefs, staleTime: STALE });
const useHyps = () => useQuery({ queryKey: ["research-hypotheses"], queryFn: api.researchHypotheses, staleTime: STALE });
const useNotes = () => useQuery({ queryKey: ["research-notebook", 120], queryFn: () => api.researchNotebook(120), staleTime: STALE });

const Skel = ({ h }: { h: number }) => <div className="ts-skeleton" style={{ height: h }} />;

type Failable = { isError: boolean; error: unknown; refetch: () => unknown };
/** The first failed query as a visible, retryable message; null when none failed. A failed read must never sit as a shimmer. */
function failure(what: string, ...qs: Failable[]) {
  const bad = qs.find((q) => q.isError);
  if (!bad) return null;
  return (
    <p className="lf-quiet-outcomes" role="alert">
      <b>{what} failed to load:</b> {String(bad.error)}{" "}
      <button type="button" className="btn btn-ghost" style={{ minHeight: 44 }} onClick={() => void bad.refetch()}>Retry</button>
    </p>
  );
}

// ── Masthead and roster ─────────────────────────────────────────────────────

const ROLES = [
  { key: "specialists", name: "Specialists", does: "Four researchers chasing their own leads", cadence: "One a day", maxAgeH: 36, authors: ["hypertrophy", "recovery", "conditioning", "metabolic", "analyst"] },
  { key: "methodologist", name: "Methodologist", does: "Reviews every proposal and new measure blind", cadence: "After each specialist", maxAgeH: 100, authors: ["methodologist"] },
  { key: "forecaster", name: "Forecaster", does: "Bets on each morning before it happens", cadence: "Nightly 04:50", maxAgeH: 36 },
  { key: "runner", name: "Runner", does: "Re-runs every live question", cadence: "Nightly 04:50", maxAgeH: 36 },
] as const;

/** Outcomes the goals are judged on that have stopped arriving. */
function QuietOutcomes() {
  const q = useQuery({ queryKey: ["research-features"], queryFn: api.researchFeatures, staleTime: STALE });
  const quiet = (q.data ?? []).filter((f) => f.stale && f.last && ["muscle", "body", "cardio"].includes(f.goal ?? "") && !f.name.includes(":") && !f.name.endsWith("_7d"));
  if (quiet.length === 0) return null;
  return (
    <p className="lf-quiet-outcomes" role="status">
      <b>No fresh readings:</b> {quiet.map((f) => `${f.label} (last ${short(f.last!)})`).join(", ")}. {`Questions about ${quiet.length === 1 ? "it" : "them"} can't move until readings resume.`}
    </p>
  );
}

export function Masthead() {
  // Read once on mount: a role is overdue against the clock, and render stays pure.
  const [now] = useState(() => Date.now());
  const notes = useNotes();
  const hyps = useHyps();
  const beliefs = useBeliefs();
  const customs = useQuery({ queryKey: ["research-custom-features"], queryFn: api.researchCustomFeatures, staleTime: STALE });
  // The nightly job writes a note only when it has something to say; its backtest row is written every run.
  const nightly = useQuery({ queryKey: ["research-forecast", HRV], queryFn: () => api.researchForecast(), staleTime: STALE });
  // Until the questions load, a count is unknown, not zero: "0 questions live" read as an empty lab.
  const h = hyps.data;
  const count = (keep: (x: NonNullable<typeof h>[number]) => boolean) => (h ? h.filter(keep).length : "–");
  const stats = [
    { v: beliefs.data?.length ?? "–", l: "beliefs held" },
    { v: count((x) => x.status === "active"), l: "questions live" },
    { v: count((x) => x.status === "proposed"), l: "awaiting review" },
    { v: count((x) => x.result?.verdict === "supported"), l: "supported" },
    { v: count((x) => x.status === "rejected"), l: "rejected blind" },
  ];
  return (
    <header className="lf-mast">
      <div className="lf-mast-l">
        <span className="lf-eyebrow">The Lab · research floor</span>
        <h1>Learning you, one question at a time.</h1>
        <p>A four-agent research team works your data every day: it proposes questions, reviews them blind, runs what survives, and is graded on whether it can predict your next morning.</p>
        <div className="lf-stats">
          {stats.map((s) => (
            <div key={s.l}>
              <b>{s.v}</b>
              <span>{s.l}</span>
            </div>
          ))}
        </div>
        <QuietOutcomes />
      </div>
      <ol className="lf-roster">
        {ROLES.map((r, i) => {
          const byJob = !("authors" in r);
          const at = byJob ? nightly.data?.backtest?.run_at : notes.data?.find((n) => (r.authors as readonly string[]).includes(n.author.toLowerCase()))?.written_at;
          const reviewer =
            r.key === "methodologist" && hyps.data && customs.data
              ? reviewerState(
                  [
                    ...hyps.data.filter((x) => x.status === "proposed").map((x) => x.created_at),
                    ...customs.data.filter((x) => x.status !== "approved" && x.status !== "rejected").map((x) => x.created_at),
                  ],
                  now,
                  r.maxAgeH,
                )
              : null;
          const late = reviewer ? reviewer === "overdue" : at ? now - new Date(at).getTime() > r.maxAgeH * 3600e3 : false;
          return (
            <motion.li key={r.key} initial={{ opacity: 0.001, x: 16 }} animate={{ opacity: 1, x: 0 }} transition={{ delay: 0.08 * i, duration: 0.5, ease }}>
              <span className={`lf-av lf-av-${r.key}`}>{r.name[0]}</span>
              <div>
                <b>{r.name}</b>
                <span>{r.does}</span>
              </div>
              <small>
                <i className={at ? (late ? "late" : "on") : ""} />
                {at ? `last ${when(at)}` : (byJob ? nightly.data : notes.data) ? "not yet run" : "loading"}
                <em className={late ? "late" : ""}>{late ? `Overdue · ${r.cadence}` : reviewer === "idle" ? "Nothing waiting for review" : r.cadence}</em>
              </small>
            </motion.li>
          );
        })}
      </ol>
    </header>
  );
}

const gauss = (x: number, m: number, s: number) => Math.exp(-0.5 * ((x - m) / s) ** 2) / s;

// ── Forecast desk ───────────────────────────────────────────────────────────

export const HRV = "lnhrv_dev_pct";

/** Copy and axis floors per forecast target; the server owns which targets exist. */
const DESK: Record<string, { tab: string; points: string; subject: string; bet: string; tag: string; sub: string; floor: number; ext: number; base: string; foot: string }> = {
  [HRV]: {
    tab: "HRV",
    points: "mornings",
    subject: "your HRV",
    bet: "Tomorrow's bet",
    tag: "tomorrow",
    sub: "HRV against your baseline",
    floor: 25,
    ext: 50,
    base: "baseline",
    foot: "Logged for real at 04:50, before the reading exists, then scored when it lands.",
  },
};
const deskOf = (metric: string, label?: string) => DESK[metric] ?? { ...DESK[HRV], tab: label ?? metric, subject: label ?? metric, sub: label ?? metric, tag: "next" };

function Ribbon({ series, bet, miss, height, floor, tag }: { series: { date: string; actual: number; predicted: number }[]; bet: { date: string; v: number } | null; miss: number; height: number; floor: number; tag: string }) {
  const [ref, W] = useWidth();
  const [hov, setHov] = useState<number | null>(null);
  const pts = series.slice(-90);
  const n = pts.length + (bet ? 2 : 0);
  const P = { l: 44, r: 16, t: 14, b: 26 };
  const lim = Math.min(60, Math.max(floor, ...pts.map((p) => Math.abs(p.actual))));
  const x = (i: number) => P.l + (i / Math.max(1, n - 1)) * (W - P.l - P.r);
  const y = (v: number) => P.t + ((lim - Math.max(-lim, Math.min(lim, v))) / (2 * lim)) * (height - P.t - P.b);
  const line = pts.map((p, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(p.predicted).toFixed(1)}`).join("");
  const band = `${pts.map((p, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(p.predicted + miss).toFixed(1)}`).join("")}${pts
    .map((p, i) => `L${x(pts.length - 1 - i).toFixed(1)},${y(pts[pts.length - 1 - i].predicted - miss).toFixed(1)}`)
    .join("")}Z`;
  const bx = x(n - 1);
  const ticks = [-lim, -lim / 2, 0, lim / 2, lim].map((t) => Math.round(t));
  const hp = hov != null ? pts[hov] : null;
  return (
    <div ref={ref} className="lf-ribbon" style={{ height }} onMouseLeave={() => setHov(null)}>
      <svg width={W} height={height}>
        <defs>
          <linearGradient id="lf-band" x1="0" x2="1">
            <stop offset="0" stopColor="var(--series-3)" stopOpacity="0.02" />
            <stop offset="1" stopColor="var(--series-3)" stopOpacity="0.16" />
          </linearGradient>
        </defs>
        {ticks.map((t) => (
          <g key={t}>
            <line x1={P.l} x2={W - P.r} y1={y(t)} y2={y(t)} className={t === 0 ? "lf-axis0" : "lf-grid"} />
            <text x={P.l - 8} y={y(t) + 4} textAnchor="end" className="lf-tick">
              {t > 0 ? "+" : ""}
              {t}%
            </text>
          </g>
        ))}
        <path d={band} fill="url(#lf-band)" />
        {pts.map((p, i) => (
          <circle key={p.date} cx={x(i)} cy={y(p.actual)} r={hov === i ? 4 : 2.4} className={Math.abs(p.actual - p.predicted) > miss ? "lf-dot out" : "lf-dot"} />
        ))}
        <motion.path d={line} fill="none" stroke="var(--series-1)" strokeWidth={2} initial={{ pathLength: 0 }} animate={{ pathLength: 1 }} transition={{ duration: 1.4, ease }} />
        {bet && (
          <g>
            <line x1={x(pts.length - 1)} x2={bx} y1={y(pts[pts.length - 1]?.predicted ?? 0)} y2={y(bet.v)} stroke="var(--series-1)" strokeDasharray="3 4" strokeWidth={1.5} />
            <line x1={bx} x2={bx} y1={y(bet.v + miss)} y2={y(bet.v - miss)} className="lf-betbar" />
            <motion.circle cx={bx} cy={y(bet.v)} r={6} className="lf-bet" initial={{ scale: 0 }} animate={{ scale: [0, 1.4, 1] }} transition={{ delay: 1.2, duration: 0.6 }} />
            <text x={bx - 10} y={y(bet.v) - 12} textAnchor="end" className="lf-betlabel">
              {tag}
            </text>
          </g>
        )}
        {[0, Math.floor(pts.length / 2), pts.length - 1].filter((i) => pts[i]).map((i) => (
          <text key={i} x={x(i)} y={height - 6} textAnchor="middle" className="lf-tick">
            {short(pts[i].date)}
          </text>
        ))}
        <rect
          x={P.l}
          y={P.t}
          width={Math.max(0, W - P.l - P.r)}
          height={height - P.t - P.b}
          fill="transparent"
          onMouseMove={(e) => {
            const r = (e.currentTarget as SVGRectElement).getBoundingClientRect();
            const i = Math.round(((e.clientX - r.left) / r.width) * (n - 1));
            setHov(i >= 0 && i < pts.length ? i : null);
          }}
        />
      </svg>
      {hp && (
        <div className="lf-tip" style={{ left: Math.min(x(hov!) + 12, W - 170), top: 8 }}>
          <b>{short(hp.date)}</b>
          <span>
            Forecast <em>{signed(hp.predicted)}%</em>
          </span>
          <span>
            Actual <em>{signed(hp.actual)}%</em>
          </span>
        </div>
      )}
    </div>
  );
}

export function ForecastDesk() {
  const [metric, setMetric] = useState(HRV);
  const arg = metric === HRV ? undefined : metric;
  const f = useQuery({ queryKey: ["research-forecast", metric], queryFn: () => api.researchForecast(arg), staleTime: STALE });
  const p = useQuery({ queryKey: ["research-preview", metric], queryFn: () => api.researchPreview(arg), staleTime: STALE });
  const [deskRef, deskW] = useWidth(900);
  const targets = f.data?.targets ?? [];
  const cfg = deskOf(metric, f.data?.target?.label);
  const switcher =
    targets.length > 1 ? (
      <div className="lf-switch" role="tablist" aria-label="Forecast target">
        {targets.map((t) => (
          <button key={t.metric} role="tab" aria-selected={metric === t.metric} title={t.label} className={metric === t.metric ? "on" : ""} onClick={() => setMetric(t.metric)}>
            {deskOf(t.metric, t.label).tab}
          </button>
        ))}
      </div>
    ) : null;
  const fail = failure("The forecast", f, p);
  if (fail) return fail;
  if (!f.data || !p.data) return <Skel h={420} />;
  const bt = f.data.backtest;
  if (!bt || bt.skill == null) {
    return (
      <div className="lf-desk lf-desk-none">
        <div className="lf-desk-chart">
          {switcher}
          <span className="lf-label">No forecast skill to show yet</span>
          <p className="lf-none-why">
            {bt?.reason ?? "The forecaster has not backtested this target yet."}
            {bt ? ` ${bt.n} ${cfg.points} were scorable.` : ""} The lab won&apos;t claim skill it hasn&apos;t earned on {cfg.points} it never saw.
          </p>
        </div>
      </div>
    );
  }
  const miss = bt.rmse_lab ?? cfg.floor;
  // `call` is the server's test of skill against chance; older payloads lack it.
  const call = bt.call ?? (bt.skill > 0 ? "better" : "worse");
  const lead = call === "tie" ? "No better than" : call === "better" ? "Better than" : "Worse than";
  const max = Math.max(1, ...p.data.terms.map((t) => Math.abs(t.contribution)));
  const live = p.data.terms.filter((t) => t.contribution !== 0);
  const quiet = p.data.terms.filter((t) => t.contribution === 0);
  return (
    <div className="lf-desk" ref={deskRef}>
      <div className="lf-desk-chart">
        {switcher}
        <div className="lf-desk-top">
          <div>
            <span className="lf-label">Forecast skill on {cfg.points} it never saw</span>
            <b className={`lf-big ${call === "better" ? "up" : call === "worse" ? "down" : "flat"}`}>{signed(bt.skill * 100, 1)}%</b>
          </div>
          <p>
            {lead} guessing &quot;{cfg.base}&quot; across {bt.n} {cfg.points}{call === "tie" ? ": a gap this small is inside the noise" : ""}. The line is the lab&apos;s forecast, the band its typical miss of ±{miss.toFixed(miss < 10 ? 1 : 0)}%, the dots what {cfg.subject} actually did; pink dots landed outside the band.
          </p>
        </div>
        <Fill min={deskW < 760 ? 240 : 280}>{(h) => <Ribbon series={bt.series} bet={{ date: p.data!.target_date, v: p.data!.predicted }} miss={miss} height={h} floor={cfg.floor} tag={cfg.tag} />}</Fill>
      </div>
      <div className="lf-bet-card">
        <span className="lf-label">
          {cfg.bet} · {short(p.data.target_date)}
        </span>
        <b className="lf-bet-v">{signed(p.data.predicted)}%</b>
        <span className="lf-bet-sub">
          {cfg.sub}, give or take {miss.toFixed(miss < 10 ? 1 : 0)}%
        </span>
        <Fill min={110}>{(h) => <BetCurve v={p.data!.predicted} miss={miss} height={h} ext={cfg.ext} base={cfg.base} />}</Fill>
        <div className="lf-drivers">
          <span className="lf-label">Why</span>
          {live.length === 0 && <p className="lf-quiet">No belief applies to the data so far, so the lab bets on {cfg.base}.</p>}
          {live.map((t) => (
            <div key={t.belief_id} className="lf-drv">
              <span>{t.claim}</span>
              <span className="lf-drv-track">
                <span className="lf-drv-mid" />
                <motion.i
                  initial={{ scaleX: 0 }}
                  animate={{ scaleX: 1 }}
                  transition={{ delay: 0.4, duration: 0.8, ease }}
                  style={t.contribution >= 0 ? { left: "50%", width: `${(t.contribution / max) * 50}%`, transformOrigin: "left" } : { right: "50%", width: `${(-t.contribution / max) * 50}%`, transformOrigin: "right" }}
                />
              </span>
              <b>{signed(t.contribution)}%</b>
            </div>
          ))}
          {quiet.length > 0 && <p className="lf-quiet">Silent today: {quiet.map((t) => t.claim.toLowerCase()).join("; ")}.</p>}
        </div>
        <p className="lf-foot">{cfg.foot}</p>
      </div>
    </div>
  );
}

/** Where tomorrow's reading will probably land: the bet as a distribution, with
 *  the middle half and 80% of outcomes shaded. */
function BetCurve({ v, miss, height, ext, base }: { v: number; miss: number; height: number; ext: number; base: string }) {
  const [ref, W] = useWidth(320);
  const X = (x: number) => ((x + ext) / (2 * ext)) * W;
  const sh = height - 20; // the caption takes the rest
  const H = sh - 16;
  const xs = Array.from({ length: 161 }, (_, i) => -ext + (i / 160) * 2 * ext);
  const pk = gauss(v, v, miss);
  const Y = (x: number) => H - (gauss(x, v, miss) / pk) * (H - 8);
  const area = (lo: number, hi: number) => {
    const seg = xs.filter((x) => x >= lo && x <= hi);
    return `M${X(lo)},${H}${seg.map((x) => `L${X(x).toFixed(1)},${Y(x).toFixed(1)}`).join("")}L${X(hi)},${H}Z`;
  };
  const q50 = 0.674 * miss;
  const q80 = 1.2816 * miss;
  return (
    <div ref={ref} className="lf-betcurve">
      <svg width={W} height={sh}>
        <path d={area(v - q80, v + q80)} className="lf-b80" />
        <path d={area(v - q50, v + q50)} className="lf-b50" />
        <path d={xs.map((x, i) => `${i ? "L" : "M"}${X(x).toFixed(1)},${Y(x).toFixed(1)}`).join("")} className="lf-bline" />
        <line x1={X(0)} x2={X(0)} y1={0} y2={H} className="lf-axis0" />
        <text x={X(0)} y={sh - 3} textAnchor="middle" className="lf-tick">{base}</text>
        <text x={X(-ext) + 2} y={sh - 3} className="lf-tick">−{ext}%</text>
        <text x={X(ext) - 2} y={sh - 3} textAnchor="end" className="lf-tick">+{ext}%</text>
      </svg>
      <span className="lf-betcap">Half of bets like this land in {signed(v - q50, 0)} to {signed(v + q50, 0)}%, eight in ten in {signed(v - q80, 0)} to {signed(v + q80, 0)}%.</span>
    </div>
  );
}

// ── Belief lenses ───────────────────────────────────────────────────────────


function useMorph(target: { m: number; s: number }, from: { m: number; s: number }) {
  const [v, setV] = useState(from);
  const raf = useRef(0);
  useEffect(() => {
    const t0 = performance.now();
    const step = (t: number) => {
      const k = Math.min(1, (t - t0) / 1100);
      const e = 1 - (1 - k) ** 3;
      setV({ m: from.m + (target.m - from.m) * e, s: from.s + (target.s - from.s) * e });
      if (k < 1) raf.current = requestAnimationFrame(step);
    };
    raf.current = requestAnimationFrame(step);
    return () => cancelAnimationFrame(raf.current);
  }, [target.m, target.s, from.m, from.s]);
  return v;
}

/** A value in a belief's own unit: "+3.0%", "+0.40 kg". */
const inUnit = (v: number, unit: string | null, ext: number) => {
  const s = signed(v, ext < 3 ? 2 : 1);
  return unit === "%" ? `${s}%` : unit ? `${s} ${unit}` : s;
};
const tickOf = (v: number, unit: string | null) => `${v > 0 ? "+" : v < 0 ? "−" : ""}${Math.abs(v)}${unit === "%" ? "%" : ""}`;

function Lens({ b, ext }: { b: ResearchBelief; ext: number }) {
  const [ref, W] = useWidth(240);
  const H = 96;
  const post = useMorph({ m: b.post_mean, s: b.post_sd }, { m: b.prior_mean, s: b.prior_sd });
  const xs = Array.from({ length: 121 }, (_, i) => -ext + (i / 120) * 2 * ext);
  const peak = gauss(0, 0, Math.min(b.post_sd, b.prior_sd));
  const X = (v: number) => (v + ext) / (2 * ext) * W;
  const Y = (d: number) => H - 4 - (d / peak) * (H - 12);
  const path = (m: number, s: number) => xs.map((v, i) => `${i ? "L" : "M"}${X(v).toFixed(1)},${Y(gauss(v, m, s)).toFixed(1)}`).join("");
  const lo = b.post_mean - 1.645 * b.post_sd;
  const hi = b.post_mean + 1.645 * b.post_sd;
  const clear = lo > 0 || hi < 0;
  const g = b.forecast_gain;
  const verdict = g == null ? { t: "not in the forecast", c: "" } : g > 0.0005 ? { t: "sharpens the forecast", c: "up" } : g < -0.0005 ? { t: "hurts the forecast · demote?", c: "down" } : { t: "no effect on forecast", c: "" };
  return (
    <motion.article className="lf-lens" whileHover={{ y: -3 }} transition={{ duration: 0.2 }}>
      <header>
        <h3>{b.claim}</h3>
        <span className={`lf-chip ${verdict.c}`}>{verdict.t}</span>
      </header>
      <div ref={ref} className="lf-curve">
        <svg width={W} height={H}>
          <defs>
            <linearGradient id={`lf-g-${b.id}`} x1="0" x2="0" y1="0" y2="1">
              <stop offset="0" stopColor={clear ? (b.post_mean < 0 ? "var(--series-2)" : "var(--series-1)") : "var(--text-dim)"} stopOpacity="0.55" />
              <stop offset="1" stopColor={clear ? (b.post_mean < 0 ? "var(--series-2)" : "var(--series-1)") : "var(--text-dim)"} stopOpacity="0" />
            </linearGradient>
          </defs>
          <line x1={X(0)} x2={X(0)} y1={0} y2={H} className="lf-axis0" />
          <text x={2} y={11} className="lf-tick">{tickOf(-ext, b.unit)}</text>
          <text x={W - 2} y={11} textAnchor="end" className="lf-tick">{tickOf(ext, b.unit)}</text>
          <path d={path(b.prior_mean, b.prior_sd)} fill="none" className="lf-prior" />
          <path d={`${path(post.m, post.s)}L${W},${H}L0,${H}Z`} fill={`url(#lf-g-${b.id})`} />
          <path d={path(post.m, post.s)} fill="none" className={`lf-post${clear ? (b.post_mean < 0 ? " neg" : " pos") : ""}`} />
        </svg>
      </div>
      <footer>
        <div>
          <b>{inUnit(b.post_mean, b.unit, ext)}</b>
          <span>
            90%: {inUnit(lo, b.unit, ext)} to {inUnit(hi, b.unit, ext)}
          </span>
        </div>
      </footer>
      <p className="lf-src" title={b.prior_source}>
        Started from {b.prior_source.split(";")[0].split("(")[0].trim()} · {b.n_results} result{b.n_results === 1 ? "" : "s"}
      </p>
    </motion.article>
  );
}

export function BeliefLenses() {
  const q = useBeliefs();
  const fail = failure("The belief lenses", q);
  if (fail) return fail;
  if (!q.data) return <Skel h={260} />;
  // Most evidence first, then the clearest belief (posterior mean furthest from zero in SDs).
  const clarity = (b: { post_mean: number; post_sd: number }) => (b.post_sd ? Math.abs(b.post_mean) / b.post_sd : 0);
  const rows = q.data.map(toImperial).sort((a, b) => b.n_results - a.n_results || clarity(b) - clarity(a));
  // Beliefs in the same unit share the widest of their scales, so their curves compare at a glance.
  const ext = new Map<string, number>();
  for (const b of rows) ext.set(b.unit ?? "", Math.max(ext.get(b.unit ?? "") ?? 0, b.scale));
  return (
    <>
      <div className="lf-lenses">
        {rows.map((b) => (
          <Lens key={b.id} b={b} ext={ext.get(b.unit ?? "") ?? b.scale} />
        ))}
      </div>
      <p className="lf-foot">
        Each curve is a belief about how much a thing moves its outcome, drawn in that outcome&apos;s own unit on a scale symmetric about zero; beliefs in the same unit share a scale. The dashed curve is where the literature started the team; the filled one is where your data has moved it. Narrow and away from the centre line means the team is sure.
      </p>
    </>
  );
}

// ── Pipeline ────────────────────────────────────────────────────────────────

type Stage = "proposed" | "running" | "answered" | "rejected";
const stageOf = (h: ResearchHypothesis): Stage =>
  h.status === "proposed" ? "proposed" : h.status === "rejected" || h.status === "retired" ? "rejected" : ["supported", "direction", "against", "ruled_out"].includes(h.result?.verdict ?? "") ? "answered" : "running";
const STAGES: { key: Stage; label: string }[] = [
  { key: "proposed", label: "Awaiting review" },
  { key: "running", label: "Running" },
  { key: "answered", label: "Answered" },
  { key: "rejected", label: "Closed" },
];
const VERDICT: Record<string, string> = { supported: "supported", against: "runs the other way", ruled_out: "ruled out", inconclusive: "not clear yet", insufficient: "too few days", direction: "real, smaller than asked", retrospective: "waiting on new days" };

function QuestionCard({ h }: { h: ResearchHypothesis }) {
  const [challenges, setChallenges] = useState(false);
  const st = stageOf(h);
  const r = h.result;
  const need = h.power?.needed_per_arm ?? 0;
  const have = r ? Math.min(r.n_a, r.n_b) : 0;
  const prog = need ? Math.min(1, have / need) : 0;
  const unit = h.spec.unit === "week" ? "weeks" : "days";
  return (
    <motion.article layout className={`lf-q lf-q-${st}`} initial={{ opacity: 0.001, y: 10 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.4, ease }}>
      <div className="lf-q-ring">
        <svg width="46" height="46" viewBox="0 0 46 46">
          <circle cx="23" cy="23" r="19" className="lf-ring-bg" />
          <motion.circle cx="23" cy="23" r="19" className="lf-ring" initial={{ pathLength: 0 }} animate={{ pathLength: st === "rejected" ? 0 : prog }} transition={{ duration: 1, ease }} transform="rotate(-90 23 23)" />
        </svg>
        <span>{st === "rejected" ? "—" : `${Math.round(prog * 100)}%`}</span>
      </div>
      <div className="lf-q-body">
        <h4>{h.question}</h4>
        <p>
          {r?.effect != null && r.ci_low != null && r.ci_high != null && st !== "rejected" ? (
            <>
              <b>{signed(r.effect)}%</b> ({signed(r.ci_low)} to {signed(r.ci_high)}) · {VERDICT[r.verdict] ?? r.verdict} ·{" "}
            </>
          ) : null}
          {st === "rejected" ? `${h.status} · ` : ""}
          {need ? `${have}/${need} ${unit} a side` : "unsized"} · value {h.value_score?.toFixed(2) ?? "–"} · {h.author}
        </p>
        {r && (
          <button type="button" aria-expanded={challenges} onClick={() => setChallenges((v) => !v)}>
            {challenges ? "Hide challenges" : "Challenge this result"}
          </button>
        )}
        {challenges && <LabChallenges slug={h.slug} />}
      </div>
    </motion.article>
  );
}

export function Pipeline() {
  const q = useHyps();
  const [stage, setStage] = useState<Stage | "all">("all");
  const fail = failure("The question pipeline", q);
  if (fail) return fail;
  if (!q.data) return <Skel h={300} />;
  const counts = Object.fromEntries(STAGES.map((s) => [s.key, q.data.filter((h) => stageOf(h) === s.key).length])) as Record<Stage, number>;
  const shown = q.data.filter((h) => (stage === "all" ? stageOf(h) !== "rejected" : stageOf(h) === stage)).sort((a, b) => STAGES.findIndex((s) => s.key === stageOf(a)) - STAGES.findIndex((s) => s.key === stageOf(b)));
  return (
    <div className="lf-pipe">
      <div className="lf-line" role="tablist" aria-label="Filter questions by stage">
        {STAGES.map((s, i) => (
          <button key={s.key} role="tab" aria-selected={stage === s.key} className={`lf-stop lf-stop-${s.key}${stage === s.key ? " on" : ""}`} onClick={() => setStage(stage === s.key ? "all" : s.key)}>
            <span className="lf-node">{counts[s.key]}</span>
            <span>{s.label}</span>
            {i < STAGES.length - 1 && <i className="lf-rail" />}
          </button>
        ))}
      </div>
      <div className="lf-qs">
        {shown.map((h) => (
          <QuestionCard key={h.slug} h={h} />
        ))}
        {shown.length === 0 && <p className="lf-quiet">Nothing here right now.</p>}
      </div>
      <p className="lf-foot">The ring fills toward the days each question needs to see its effect. Click a stage to filter; closed questions (rejected in review, or retired because they could not answer) stay folded until you open that stage.</p>
    </div>
  );
}

// ── Conversation ────────────────────────────────────────────────────────────

const SPECIALISTS = ["hypertrophy", "recovery", "conditioning", "metabolic"] as const;

const roleOf = (author: string) => {
  const a = author.toLowerCase();
  const sp = SPECIALISTS.find((k) => a.includes(k));
  if (sp) return sp;
  if (a.includes("method")) return "methodologist";
  if (a.includes("forecast")) return "forecaster";
  if (a.includes("night") || a.includes("runner")) return "runner";
  return "analyst";
};

/** Consecutive re-runs with the same verdict fold into the latest one. */
const fold = (entries: NotebookEntry[]) => {
  const out: { e: NotebookEntry; n: number; since: string }[] = [];
  for (const e of entries) {
    const prev = out[out.length - 1];
    if (prev && e.kind === "result" && prev.e.kind === "result" && prev.e.title === e.title) out[out.length - 1] = { e, n: prev.n + 1, since: prev.since };
    else out.push({ e, n: 1, since: e.written_at });
  }
  return out;
};
const lastSaid = (entries: NotebookEntry[]) => ([...entries].reverse().find((e) => e.kind !== "result") ?? entries[entries.length - 1]).written_at;

export function Threads() {
  const notes = useNotes();
  const hyps = useHyps();
  const [open, setOpen] = useState<string | null>(null);
  const threads = useMemo(() => {
    if (!notes.data || !hyps.data) return [];
    const byRef = new Map<string, NotebookEntry[]>();
    for (const n of notes.data) if (n.ref) byRef.set(n.ref, [...(byRef.get(n.ref) ?? []), n]);
    return hyps.data
      .filter((h) => byRef.has(h.id) && (byRef.get(h.id)!.length > 1 || h.status !== "active"))
      .map((h) => ({ h, entries: [...byRef.get(h.id)!].reverse() }))
      .sort((a, b) => lastSaid(b.entries).localeCompare(lastSaid(a.entries)))
      .slice(0, 4);
  }, [notes.data, hyps.data]);
  const fail = failure("The threads", notes, hyps);
  if (fail) return fail;
  if (!notes.data || !hyps.data) return <Skel h={320} />;
  return (
    <div className="lf-threads">
      {threads.map(({ h, entries }) => {
        const isOpen = open === h.id;
        return (
          <article key={h.id} className="lf-thread">
            <header>
              <span className={`lf-status lf-q-${stageOf(h)}`}>{STAGES.find((s) => s.key === stageOf(h))?.label}</span>
              <h4>{h.question}</h4>
            </header>
            <ol>
              {fold(entries).map(({ e, n, since }) => (
                <li key={e.id} className={`lf-msg lf-msg-${roleOf(e.author)}`}>
                  <span className={`lf-av lf-av-${roleOf(e.author)}`}>{roleOf(e.author)[0].toUpperCase()}</span>
                  <div>
                    <div className="lf-msg-top">
                      <b>{roleOf(e.author)}</b>
                      <span>{n > 1 ? `${e.kind} · unchanged ×${n} since ${short(since)}` : e.kind}</span>
                      <time>{when(e.written_at)}</time>
                    </div>
                    <p className={isOpen ? "" : "clamp"}>{e.body || e.title}</p>
                  </div>
                </li>
              ))}
            </ol>
            <button className="lf-more no-tactile" onClick={() => setOpen(isOpen ? null : h.id)}>
              {isOpen ? "Show less" : "Read the full exchange"}
            </button>
          </article>
        );
      })}
      {threads.length === 0 && <p className="lf-quiet">No exchanges yet. A specialist runs each day.</p>}
    </div>
  );
}

// ── Where the lab is wrong ──────────────────────────────────────────────────

export function Misses() {
  const q = useQuery({ queryKey: ["research-misses", HRV], queryFn: () => api.researchMisses(), staleTime: STALE });
  const fail = failure("The misses", q);
  if (fail) return fail;
  if (!q.data) return <Skel h={300} />;
  const wd = q.data.by_weekday ?? [];
  const worst = (q.data.worst_mornings ?? []).slice(0, 6);
  const m = Math.max(4, ...wd.map((d) => Math.abs(d.mean_residual)));
  const wm = Math.max(1, ...worst.map((w) => Math.abs(w.residual)));
  const ctx = (w: Record<string, number | string | null>) =>
    [
      w.sleep_hours != null && `${w.sleep_hours}h in bed`,
      w.resp_rate != null && `${w.resp_rate} breaths/min`,
      w.strain == null ? "no strain logged" : `strain ${w.strain}`,
      w.steps != null && `${Math.round(Number(w.steps)).toLocaleString()} steps`,
    ].filter(Boolean) as string[];
  return (
    <div className="lf-misses">
      <div className="lf-week">
        <span className="lf-label">Average miss by morning</span>
        <div className="lf-days">
          {wd.map((d) => {
            const k = Math.min(1, Math.abs(d.mean_residual) / m);
            return (
              <div key={d.day} className="lf-day">
                <b>{signed(d.mean_residual)}%</b>
                <span className="lf-dcol">
                  <span className="lf-dmid" />
                  <motion.i
                    initial={{ scaleY: 0 }}
                    whileInView={{ scaleY: 1 }}
                    viewport={{ once: true }}
                    transition={{ duration: 0.7, ease }}
                    style={
                      d.mean_residual >= 0
                        ? { bottom: "50%", height: `${k * 50}%`, background: "var(--series-1)", transformOrigin: "bottom" }
                        : { top: "50%", height: `${k * 50}%`, background: "var(--series-2)", transformOrigin: "top" }
                    }
                  />
                </span>
                <span>{d.day}</span>
                <small>{d.n} mornings</small>
              </div>
            );
          })}
        </div>
        <p className="lf-foot">
          Positive: your HRV came in higher than the lab expected. The weekend pattern is the open question the analyst keeps circling.
          {q.data.last_30_days_bias != null && ` Over the last 30 days the forecast has run ${Math.abs(q.data.last_30_days_bias).toFixed(1)}% too ${q.data.last_30_days_bias < 0 ? "high" : "low"}.`}
        </p>
      </div>
      <div className="lf-worst">
        <span className="lf-label">The mornings it got most wrong</span>
        {worst.map((w) => (
          <div key={w.date} className="lf-wrow">
            <time>{short(w.date)}</time>
            <span className="lf-wbar">
              <i style={{ width: `${(Math.abs(w.residual) / wm) * 100}%`, background: w.residual < 0 ? "var(--series-2)" : "var(--series-1)" }} />
            </span>
            <b>{signed(w.residual, 0)}%</b>
            <div className="lf-ctx">
              {ctx(w).map((c) => (
                <span key={c}>{c}</span>
              ))}
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}

// ── What the team can see ───────────────────────────────────────────────────

export function Coverage() {
  const q = useQuery({ queryKey: ["research-features"], queryFn: api.researchFeatures, staleTime: STALE });
  const [ref, W] = useWidth(900);
  const fail = failure("The data coverage", q);
  if (fail) return fail;
  if (!q.data) return <Skel h={300} />;
  const rows = q.data.filter((f) => f.first && !f.name.startsWith("journal:") && f.name !== "weekend").sort((a, b) => a.first!.localeCompare(b.first!));
  const t0 = new Date("2014-01-01").getTime();
  // The axis ends at the newest reading, not the wall clock, so render stays pure.
  const end = rows.reduce((m, f) => (f.last! > m ? f.last! : m), "2014-01-02");
  const t1 = new Date(end).getTime();
  const X = (iso: string) => ((new Date(iso).getTime() - t0) / (t1 - t0)) * 100;
  const years = Array.from({ length: +end.slice(0, 4) - 2013 }, (_, i) => 2014 + i).filter((y) => W > 700 || y % 2 === 0);
  const tip = (f: FeatureInfo) => `${f.label}: ${f.days.toLocaleString()} days, ${short(f.first!)} ${f.first!.slice(0, 4)} to ${short(f.last!)} ${f.last!.slice(0, 4)}`;
  return (
    <div className="lf-cov" ref={ref}>
      <div className="lf-years">
        {years.map((y) => (
          <span key={y} style={{ left: `${X(`${y}-01-01`)}%` }}>
            {y}
          </span>
        ))}
      </div>
      {rows.map((f, i) => (
        <div key={f.name} className={`lf-crow${f.stale ? " stale" : ""}`} title={tip(f)}>
          <span className="lf-cname">{f.label}</span>
          <span className="lf-ctrack">
            <motion.i
              initial={{ scaleX: 0 }}
              whileInView={{ scaleX: 1 }}
              viewport={{ once: true }}
              transition={{ delay: 0.02 * i, duration: 0.7, ease }}
              style={{ left: `${X(f.first!)}%`, width: `${X(f.last!) - X(f.first!)}%` }}
            />
          </span>
          <span className="lf-cdays">{f.stale ? `quiet since ${short(f.last!)}` : `${f.days.toLocaleString()} days`}</span>
        </div>
      ))}
      <p className="lf-foot">Every stream the team can study, from the first reading to the latest. Pink streams have gone quiet; questions on them can&apos;t run until they resume.</p>
    </div>
  );
}

// ── Lanes: what is running at each cadence ──────────────────────────────────

const LANE_TITLE = { daily: "Daily", weekly: "Weekly", monthly: "Monthly" } as const;
const STATE_LABEL: Record<string, string> = { running: "Running", queued: "Queued", idle: "Idle", not_started: "Not started", closed: "Window closed" };
const count = (n: number, w: string) => `${n} ${w}${n === 1 ? "" : "s"}`;

function LaneBody({ lane }: { lane: LabLane }) {
  const r = lane.running;
  if (lane.block) {
    const b = lane.block;
    const plan = Object.entries(b.week_plan).filter(([k]) => k === "left" || k === "right");
    return (
      <>
        <p className="lf-lane-h">Biceps volume, left against right</p>
        <p className="lf-lane-p">
          {b.state === "not_started"
            ? `Not started. Begins ${short(b.starts_on)} (${count(b.days_to_start, "day")}).`
            : b.state === "running"
              ? `Running. The single look is ${short(b.look_date)} (${count(b.days_to_look, "day")}).`
              : `Window closed ${short(b.look_date)}.`}
        </p>
        <p className="lf-lane-p">
          Week of {short(b.week_plan.week)}: {b.week_plan.note}.{" "}
          {plan.map(([arm, v]) => `${arm} ${v}`).join(" · ")}
        </p>
        <p className="lf-lane-p lf-lane-dim">
          Verdict: <b>{b.verdict.replace("_", " ")}</b>. {b.reason}.
        </p>
        {b.state !== "not_started" && (
          <table className="lf-lane-tab">
            <thead><tr><th>Week</th><th>Phase</th><th>Left sets</th><th>Right sets</th></tr></thead>
            <tbody>
              {b.weekly.map((w) => (
                <tr key={w.week}><td>{short(w.week)}</td><td>{w.phase}</td><td>{w.left_sets}</td><td>{w.right_sets}</td></tr>
              ))}
            </tbody>
          </table>
        )}
      </>
    );
  }
  return (
    <>
      {r ? (
        <>
          <p className="lf-lane-h">{r.title ?? r.slug}</p>
          <p className="lf-lane-p">{r.hypothesis}</p>
          <p className="lf-lane-p">
            Today: {r.today ? <b>arm {r.today.arm}, {r.today.condition}</b> : "no assignment (its lift is not up today, or none is due)"}
          </p>
          <p className="lf-lane-p">
            Adherence: {r.adherence.followed} followed, {r.adherence.not_followed} not,{" "}
            {r.adherence.unanswered} unanswered, of {count(r.adherence.logged, "day")} logged. Unanswered days are left out of the score.
          </p>
          <p className="lf-lane-p">
            {r.needed_per_arm != null && r.have
              ? `Followed so far: A ${r.have.A}, B ${r.have.B} of ${r.needed_per_arm} needed per arm. `
              : "Not enough history to size this study yet. "}
            {r.days_to_look != null && r.look_date
              ? `Look in about ${count(r.days_to_look, "day")} (${short(r.look_date)}).`
              : r.days_to_look === null && r.needed_per_arm != null
                ? "Look date cannot be estimated: no recent followed days."
                : ""}
          </p>
        </>
      ) : (
        <p className="lf-lane-p lf-lane-dim">
          {lane.state === "queued" ? `Lane free. The next approved study starts on the next boundary (${lane.boundary}).` : "Nothing running and nothing approved."}
        </p>
      )}
      {lane.queue.length > 0 && (
        <div className="lf-lane-q">
          <span className="lf-label">Approved, waiting</span>
          <ol>
            {lane.queue.map((q) => (
              <li key={q.slug}><b>{q.slug}</b> <span>{q.hypothesis}</span></li>
            ))}
          </ol>
        </div>
      )}
    </>
  );
}

/** The three cadences, each with its one running study and the approved queue. */
export function LaneBoard() {
  const q = useQuery({ queryKey: ["lab-lanes"], queryFn: api.labLanes, staleTime: STALE });
  const fail = failure("The lane view", q);
  if (fail) return fail;
  if (!q.data) return <Skel h={220} />;
  return (
    <>
      <div className="lf-lanes">
        {q.data.lanes.map((lane) => {
          const state = lane.block ? lane.block.state : lane.state;
          return (
            <article key={lane.lane} className={`lf-lane lf-lane-${state}`}>
              <header>
                <span className="lf-kicker">{LANE_TITLE[lane.lane]}</span>
                <em>{STATE_LABEL[state] ?? state}</em>
              </header>
              <span className="lf-label">Unit: {lane.unit}</span>
              <LaneBody lane={lane} />
            </article>
          );
        })}
      </div>
      {q.data.notes.map((n) => (
        <p key={n} className="lf-quiet-outcomes" role="status">{n}</p>
      ))}
    </>
  );
}
