"use client";

import "../today.css";
import { useEffect, useState, useSyncExternalStore } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { SurfaceShell } from "@/components/surface-shell";
import { api } from "@/lib/api";

const WARMUP = 5 * 60;
const READS = ["5:15", "5:30", "5:45", "6:00"];
const READ_AT = [315, 330, 345, 360].map((s) => WARMUP + s);
const KEY = "hr-test-start";

const clock = (s: number) => `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;

// The start time lives in storage so a locked or reloaded phone keeps the clock.
const subscribe = (cb: () => void) => {
  window.addEventListener(KEY, cb);
  return () => window.removeEventListener(KEY, cb);
};
const readStart = () => Number(localStorage.getItem(KEY)) || 0;
function setStart(v: number) {
  if (v) localStorage.setItem(KEY, String(v));
  else localStorage.removeItem(KEY);
  window.dispatchEvent(new Event(KEY));
}

function Timer() {
  const start = useSyncExternalStore(subscribe, readStart, () => 0);
  const [now, setNow] = useState(0);
  useEffect(() => {
    if (!start) return;
    const id = setInterval(() => setNow(Date.now()), 250);
    // Keeps the screen on where the browser allows it; the clock is right either way.
    const lock = navigator.wakeLock?.request("screen").catch(() => null);
    return () => {
      clearInterval(id);
      lock?.then((l) => l?.release());
    };
  }, [start]);

  const t = start ? Math.max(0, Math.floor((now - start) / 1000)) : 0;
  const next = READ_AT.findIndex((at) => at >= t);
  const phase = !start
    ? "5 min warm-up, then 6 min at one fixed load."
    : t < WARMUP
      ? `Warm up. Set the test load in ${clock(WARMUP - t)}.`
      : next < 0
        ? "Done. Cool down and save."
        : t < READ_AT[0]
          ? `Hold the load. First reading at 5:15, in ${clock(READ_AT[0] - t)}.`
          : `Read your heart rate at ${READS[next]}, in ${clock(READ_AT[next] - t)}.`;
  return (
    <section className="wk-card">
      <p style={{ fontSize: 56, fontVariantNumeric: "tabular-nums", lineHeight: 1.1 }}>
        {clock(t < WARMUP ? t : t - WARMUP)}
      </p>
      <p className="wk-label" aria-live="polite">{phase}</p>
      <button
        type="button"
        className="td-chip clear"
        style={{ marginTop: 8 }}
        onClick={() => {
          setNow(Date.now());
          setStart(start ? 0 : Date.now());
        }}
      >
        {start ? "Reset" : "Start"}
      </button>
    </section>
  );
}

const field = { width: "100%", padding: 10, fontSize: 16, borderRadius: 8, border: "1px solid var(--hairline)", background: "transparent" };

function Entry() {
  const qc = useQueryClient();
  const history = useQuery({ queryKey: ["hr-test"], queryFn: api.hrTests });
  const prev = history.data?.[0];
  // null = untouched, so the machine and load carry over from the last test.
  const [machine, setMachine] = useState<string | null>(null);
  const [load, setLoad] = useState<string | null>(null);
  const [reads, setReads] = useState(["", "", "", ""]);
  const [note, setNote] = useState("");
  const m = (machine ?? prev?.machine ?? "").trim();
  const l = (load ?? prev?.load ?? "").trim();
  const save = useMutation({
    mutationFn: () => api.hrTestSave({ machine: m, load: l, readings: reads.map(Number), note: note.trim() || undefined }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["hr-test"] }),
  });
  const ready = m && l && reads.every((r) => Number.isInteger(Number(r)) && Number(r) >= 60 && Number(r) <= 220);
  return (
    <>
      <section className="wk-card" style={{ display: "grid", gap: 10 }}>
        <label className="wk-label">
          Machine
          <input style={field} value={machine ?? prev?.machine ?? ""} onChange={(e) => setMachine(e.target.value)} placeholder="Stationary bike" />
        </label>
        <label className="wk-label">
          Load (keep it the same every week)
          <input style={field} value={load ?? prev?.load ?? ""} onChange={(e) => setLoad(e.target.value)} placeholder="100 W, or 3.0 mph at 8%" />
        </label>
        <div style={{ display: "grid", gridTemplateColumns: "repeat(4, 1fr)", gap: 8 }}>
          {READS.map((at, i) => (
            <label key={at} className="wk-label">
              {at}
              <input style={field} inputMode="numeric" value={reads[i]} onChange={(e) => setReads(reads.map((r, j) => (j === i ? e.target.value : r)))} placeholder="bpm" />
            </label>
          ))}
        </div>
        <label className="wk-label">
          Anything unusual (sleep, illness, caffeine)
          <input style={field} value={note} onChange={(e) => setNote(e.target.value)} />
        </label>
        <button type="button" className="td-chip clear" disabled={!ready || save.isPending} onClick={() => save.mutate()}>
          {save.isSuccess ? "Saved ✓" : "Save test"}
        </button>
        {save.isError && <p className="wk-rpe">{(save.error as Error).message}</p>}
      </section>
      <section className="wk-card">
        <p className="wk-label">Past tests</p>
        {history.isError && <p className="wk-rpe">{(history.error as Error).message}</p>}
        {history.data?.length === 0 && <p className="wk-rpe">None yet.</p>}
        {history.data?.map((r) => (
          <p key={r.date} className="wk-rpe">
            {r.date} · {r.mean_bpm.toFixed(1)} bpm · {r.machine}, {r.load}
            {r.note ? ` · ${r.note}` : ""}
          </p>
        ))}
      </section>
    </>
  );
}

/** The weekly fixed-load heart-rate test, run and recorded on the phone. */
export default function HrTestPage() {
  return (
    <SurfaceShell>
      <div style={{ display: "grid", gap: 14, maxWidth: 520 }}>
        <p className="wk-label">Tuesdays before lifting. Same machine, load and caffeine. Skip a week if anything else could shift your heart rate.</p>
        <Timer />
        <Entry />
      </div>
    </SurfaceShell>
  );
}
