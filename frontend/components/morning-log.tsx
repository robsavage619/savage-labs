"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { useWidth } from "@/components/kit";
import { api, type CheckinPayload } from "@/lib/api";
import { ENERGY, energyTap, kgToLbs, lbsToKg, weighDays, type WeighDay } from "@/lib/morning";

const REFRESH = ["checkin-today", "daily-state", "readiness-today", "body-trend", "measurements-due"];

/** Four weeks of weigh-ins: a dot where the scale was used, a bare tick where it wasn't. */
function WeighStrip({ days }: { days: WeighDay[] }) {
  const [ref, W] = useWidth(260);
  const H = 44;
  const vals = days.flatMap((d) => d.lbs ?? []);
  const lo = Math.min(...vals);
  const hi = Math.max(...vals);
  const x = (i: number) => 5 + (i / (days.length - 1)) * (W - 10);
  const y = (v: number) => (hi === lo ? 16 : 5 + ((hi - v) / (hi - lo)) * 24);
  return (
    <div className="ml-strip" ref={ref}>
      <svg width={W} height={H} role="img" aria-label={`${vals.length} weigh-ins in the last ${days.length} days${vals.length ? `, from ${lo.toFixed(1)} to ${hi.toFixed(1)} pounds` : ""}`}>
        {days.map((d, i) => (
          <g key={d.date}>
            <line x1={x(i)} x2={x(i)} y1={H - 6} y2={H} stroke={d.lbs == null ? "var(--chart-grid)" : "var(--series-1)"} strokeWidth={2} />
            {d.lbs != null && (
              <circle cx={x(i)} cy={y(d.lbs)} r={3} fill="var(--series-1)">
                <title>{`${d.date}: ${d.lbs.toFixed(1)} lb`}</title>
              </circle>
            )}
          </g>
        ))}
      </svg>
      <small>
        {vals.length} weigh-ins in 4 weeks{vals.length > 1 ? ` · ${lo.toFixed(1)} to ${hi.toFixed(1)} lb` : ""}
      </small>
    </div>
  );
}

/**
 * The ten-second check-in: step on the scale, tap how you feel. It writes the same
 * row as the full check-in below; everything there is optional detail on top.
 */
export function MorningLog() {
  const qc = useQueryClient();
  const today = useQuery({ queryKey: ["checkin-today"], queryFn: api.checkinToday });
  const trend = useQuery({ queryKey: ["body-trend"], queryFn: api.bodyTrend, staleTime: 5 * 60_000 });
  const due = useQuery({ queryKey: ["measurements-due"], queryFn: api.measurementsDue });
  const [draft, setDraft] = useState<string | null>(null);
  const [editing, setEditing] = useState(false);
  const save = useMutation({
    mutationFn: (p: CheckinPayload) => api.checkinSubmit(p),
    onSuccess: (_, p) => {
      if (p.body_weight_kg != null) setDraft(null);
      // Returned, so the buttons stay locked until the new values are on screen.
      return Promise.all(REFRESH.map((k) => qc.invalidateQueries({ queryKey: [k] })));
    },
  });

  if (today.isError && !today.data) return <p className="td-err">Unavailable: the morning log. Details are in the data status above.</p>;
  const c = today.data;
  if (!c) return <div className="ts-skeleton td-skel" style={{ height: 116 }} />;

  const logged = c.body_weight_kg != null ? kgToLbs(c.body_weight_kg) : null;
  const text = draft ?? logged ?? "";
  const kg = lbsToKg(text);
  const dirty = draft != null && draft.trim() !== "" && draft !== logged;
  const tap = energyTap(c.energy_1_10);
  const sick = c.illness_flag === true;
  const last = trend.data?.filter((p) => p.date < c.date).at(-1);
  const scale = due.data?.items.find((i) => i.key === "scale");
  const typo = save.error instanceof Error && /off your last/.test(save.error.message);
  const saveWeight = (force = false) => {
    if (kg != null) save.mutate({ body_weight_kg: kg, ...(force ? { force_weight: true } : {}) });
  };

  const done = logged != null && tap != null && !editing && !save.isError;
  return (
    <section className={`ml-card scroll-mt-24${done ? " ml-done" : ""}`} id="morning" aria-label="Morning log">
      {done ? (
        <>
          <span className="td-label">Logged this morning</span>
          <b>{logged} lb</b>
          <span>Energy {c.energy_1_10}/10</span>
          {sick && <span className="ml-sick">Sick</span>}
          {scale && <span className="ml-dim">{scale.detail}</span>}
          <button type="button" className="ml-btn" onClick={() => setEditing(true)}>
            Edit
          </button>
        </>
      ) : (
        <>
          <form
            className="ml-weigh"
            onSubmit={(e) => {
              e.preventDefault();
              if (dirty) saveWeight();
            }}
          >
            <label className="td-label" htmlFor="ml-weight">
              Weight this morning
            </label>
            <div>
              <input
                id="ml-weight"
                inputMode="decimal"
                autoComplete="off"
                value={text}
                placeholder={last ? last.lbs.toFixed(1) : "0.0"}
                onChange={(e) => {
                  if (save.isError) save.reset();
                  setDraft(e.target.value);
                }}
              />
              <em>lb</em>
              {dirty && (
                <button type="submit" className="btn btn-primary" disabled={kg == null || save.isPending}>
                  Save
                </button>
              )}
            </div>
            <small>{scale ? scale.detail : due.isError ? "Weigh-in count unavailable" : "Counting weigh-ins"}</small>
          </form>
          {trend.data ? (
            <WeighStrip days={weighDays(trend.data, c.date)} />
          ) : trend.isError ? (
            <small className="ml-dim">Weigh-in history unavailable</small>
          ) : (
            <div className="ml-strip" />
          )}
          <div className="ml-feel">
            <span className="td-label" id="ml-energy">
              Energy
            </span>
            <div role="group" aria-labelledby="ml-energy">
              {ENERGY.map((e) => (
                <button key={e.v} type="button" className="ml-btn" aria-pressed={tap?.v === e.v} disabled={save.isPending} onClick={() => save.mutate({ energy_1_10: e.v })}>
                  {e.label}
                </button>
              ))}
              <button type="button" className="ml-btn ml-warn" aria-pressed={sick} disabled={save.isPending} title="Being sick makes today a rest day" onClick={() => save.mutate({ illness_flag: !sick })}>
                Sick
              </button>
              {editing && (
                <button type="button" className="ml-btn" onClick={() => setEditing(false)}>
                  Done
                </button>
              )}
            </div>
          </div>
          <div role="status" aria-live="polite" className="ml-msg">
            {dirty && kg == null && <p>Enter a weight like 180.4.</p>}
            {save.isError && <p>{typo ? `${text} lb is more than 25% off your last weigh-in, so it was not saved.` : `Not saved: ${save.error.message}`}</p>}
            {typo && (
              <button type="button" className="ml-btn" disabled={save.isPending} onClick={() => saveWeight(true)}>
                It&apos;s right, save it
              </button>
            )}
          </div>
        </>
      )}
    </section>
  );
}
