"use client";

import "../today.css";
import { useEffect, useState, useSyncExternalStore } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { SurfaceShell } from "@/components/surface-shell";
import { api } from "@/lib/api";
import { READS, testClock } from "./timer";

const KEY = "hr-test-start";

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
  const [now, setNow] = useState(Date.now);
  const { time, phase, running } = testClock(start, now);
  useEffect(() => {
    if (!running) return;
    const id = setInterval(() => setNow(Date.now()), 250);
    // Keeps the screen on where the browser allows it; the clock is right either way.
    const lock = navigator.wakeLock?.request("screen").catch(() => null);
    return () => {
      clearInterval(id);
      lock?.then((l) => l?.release());
    };
  }, [running]);

  return (
    <section className="wk-card">
      <p style={{ fontSize: 56, fontVariantNumeric: "tabular-nums", lineHeight: 1.1 }}>
        {time}
      </p>
      <p className="wk-label" aria-live="polite">{phase}</p>
      <button
        type="button"
        className="td-chip clear"
        style={{ marginTop: 8 }}
        onClick={() => {
          const timestamp = Date.now();
          setNow(timestamp);
          setStart(start ? 0 : timestamp);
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
      <fieldset
        className="wk-card"
        disabled={save.isPending}
        onChange={() => { if (!save.isIdle) save.reset(); }}
        style={{ display: "grid", gap: 10, minWidth: 0 }}
      >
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
        <button type="button" className="td-chip clear" disabled={!ready || save.isPending || save.isSuccess} onClick={() => save.mutate()}>
          {save.isPending ? "Saving…" : save.isSuccess ? "Saved ✓" : "Save test"}
        </button>
        {save.isError && <p className="wk-rpe">{(save.error as Error).message}</p>}
      </fieldset>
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
