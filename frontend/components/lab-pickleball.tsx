"use client";

import { useQuery } from "@tanstack/react-query";
import { useState } from "react";

import { api, type PickleballLab } from "@/lib/api";
import { Eyebrow } from "@/components/ui/metric";

const TABS = ["workload", "competition", "video"] as const;
type Tab = (typeof TABS)[number];
const th = "text-left font-normal pr-4 opacity-70";
const td = "pr-4 py-0.5 tabular-nums";

const pct = (r: number | null) => (r === null ? "n/a" : `${Math.round(r * 100)}%`);
const val = (v: number | null) => (v === null ? "none" : String(v));

export function LabPickleball() {
  const [tab, setTab] = useState<Tab>("workload");
  const q = useQuery({ queryKey: ["pickleball-lab"], queryFn: () => api.pickleballLab(365) });

  return (
    <div className="shc-card shc-enter p-6">
      <Eyebrow>Pickleball lab</Eyebrow>
      <p className="text-[10.5px] text-[var(--text-dim)] mt-0.5">
        Descriptive only. A day with no recorded court time is not a rest day: the feed&apos;s coverage is unknown.
      </p>
      <div role="tablist" aria-label="Pickleball lab sections" className="flex gap-2 mt-3 text-[12px]">
        {TABS.map((t) => (
          <button
            key={t}
            type="button"
            role="tab"
            id={`pb-tab-${t}`}
            aria-selected={tab === t}
            aria-controls="pb-panel"
            tabIndex={tab === t ? 0 : -1}
            onClick={() => setTab(t)}
            onKeyDown={(e) => {
              const i = TABS.indexOf(tab);
              if (e.key === "ArrowRight") setTab(TABS[(i + 1) % TABS.length]);
              if (e.key === "ArrowLeft") setTab(TABS[(i + TABS.length - 1) % TABS.length]);
            }}
            style={{ opacity: tab === t ? 1 : 0.6 }}
          >
            {t}
          </button>
        ))}
      </div>
      <div id="pb-panel" role="tabpanel" aria-labelledby={`pb-tab-${tab}`} aria-live="polite" className="mt-4 text-[12px]">
        {q.isPending && <p className="text-[var(--text-dim)]">Loading court data…</p>}
        {q.isError && (
          <div role="alert">
            <p>Could not load: {q.error.message}</p>
            <button type="button" className="mt-2" onClick={() => q.refetch()}>Retry</button>
          </div>
        )}
        {q.data && tab === "workload" && <Workload d={q.data} />}
        {q.data && tab === "competition" && <Competition d={q.data} />}
        {q.data && tab === "video" && <p>Blocked. {q.data.data.video.reason}</p>}
      </div>
    </div>
  );
}

function Workload({ d }: { d: PickleballLab }) {
  const w = d.data.workload;
  if (d.status === "insufficient") return <p>No valid recorded pickleball sessions in this window.</p>;
  const groups = [
    ["Court recorded", w.court_days_group],
    ["None recorded", w.no_recorded_group],
  ] as const;
  const f = w.forecast_comparison;
  return (
    <div className="space-y-4">
      <p>
        {w.court_days} court days, {w.sessions} sessions, {w.total_minutes} minutes. Next-day values use the
        following calendar date only; if it is missing it stays missing.
      </p>
      <div className="overflow-x-auto">
        <table aria-label="Court days against no recorded court days" className="border-collapse">
          <thead>
            <tr>
              <th scope="col" className={th}>Group</th>
              <th scope="col" className={th}>Days</th>
              <th scope="col" className={th}>Lifted day before</th>
              <th scope="col" className={th}>HRV median (n, missing)</th>
              <th scope="col" className={th}>RHR median (n, missing)</th>
              <th scope="col" className={th}>Weekday mix</th>
            </tr>
          </thead>
          <tbody>
            {groups.map(([name, g]) => (
              <tr key={name}>
                <th scope="row" className="text-left font-normal pr-4">{name}</th>
                <td className={td}>{g.days}</td>
                <td className={td}>{g.prior_day_lifted}</td>
                <td className={td}>
                  {val(g.hrv_ms.median)} ({g.hrv_ms.n}, {pct(g.hrv_ms.missing_rate)})
                </td>
                <td className={td}>
                  {val(g.rhr_bpm.median)} ({g.rhr_bpm.n}, {pct(g.rhr_bpm.missing_rate)})
                </td>
                <td className={td}>
                  {Object.entries(g.weekday_mix).map(([k, v]) => `${k} ${v}`).join(", ") || "none"}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="text-[var(--text-dim)]">
        Of the days with none recorded, {w.no_recorded_split.other_cardio_recorded} had other cardio logged and{" "}
        {w.no_recorded_split.no_feed_record_unknown} had no feed record at all (unknown).
      </p>
      <section aria-label="Dose curve">
        <h3 className="mb-1">Dose by recorded minutes</h3>
        {w.dose_curve.status === "suppressed" ? (
          <>
            <p>Suppressed: {w.dose_curve.reason}.</p>
            <ul>
              {Object.entries(w.dose_curve.unmet).map(([b, u]) => (
                <li key={b}>
                  Bin {b} min: {u.have.days} days over {u.have.weeks} weeks.
                </li>
              ))}
            </ul>
          </>
        ) : (
          <ul>
            {Object.entries(w.dose_curve.curve ?? {}).map(([b, c]) => (
              <li key={b}>
                Bin {b} min: HRV median {val(c.hrv_ms ?? null)}, RHR median {val(c.rhr_bpm ?? null)}.
              </li>
            ))}
          </ul>
        )}
      </section>
      <section aria-label="Forecast comparison">
        <h3 className="mb-1">Does court time help the forecast?</h3>
        {f.status === "blocked" ? (
          <p>Blocked: {f.reason}.</p>
        ) : (
          <p>
            Court arm against the compact arm over {f.window} days: {f.court_vs_compact?.paired_dates ?? 0} paired
            dates, review verdict {f.verdict}. {f.note}
          </p>
        )}
      </section>
    </div>
  );
}

function Competition({ d }: { d: PickleballLab }) {
  const c = d.data.competition;
  if (c.status === "blocked") return <p>Blocked: {c.reason}.</p>;
  return (
    <div className="space-y-4">
      <p>
        {c.unique_matches} matches on {c.independent_event_dates} independent event dates. {c.unit_note}.{" "}
        {c.rating_note}.
      </p>
      {c.events && c.events.length > 0 && (
        <div className="overflow-x-auto">
          <table aria-label="Matches by event date" className="border-collapse">
            <thead>
              <tr>
                {["Event date", "Matches", "W", "L", "Unknown", "Game 2 missing", "Game 3 missing", "Next-day HRV"].map((h) => (
                  <th key={h} scope="col" className={th}>{h}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {c.events.map((e) => (
                <tr key={e.event_date}>
                  <th scope="row" className="text-left font-normal pr-4">{e.event_date}</th>
                  <td className={td}>{e.matches}</td>
                  <td className={td}>{e.wins}</td>
                  <td className={td}>{e.losses}</td>
                  <td className={td}>{e.result_unknown}</td>
                  <td className={td}>{e.game2_missing}</td>
                  <td className={td}>{e.game3_missing}</td>
                  <td className={td}>{val(e.next_day_hrv_ms)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <section aria-label="Gated analyses">
        <h3 className="mb-1">Blocked analyses</h3>
        <ul>
          <li>
            Matchup model and opponent-adjusted badge: blocked. Need {c.matchup_model.need.event_dates} event dates
            and {pct(c.matchup_model.need.complete_context)} complete pre-match context; have {c.matchup_model.have.event_dates}{" "}
            and {pct(c.matchup_model.have.complete_context)}. {c.matchup_model.reason}
          </li>
          <li>Fatigue: blocked. {c.fatigue.reason}.</li>
        </ul>
      </section>
    </div>
  );
}
