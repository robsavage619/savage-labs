"use client";

import { useEffect, useRef, useState, type PointerEvent as ReactPointerEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, type CheckinPayload } from "@/lib/api";
import { Eyebrow } from "@/components/ui/metric";
import { CheckIcon } from "@/components/ui/icons";
import { BodyDiagram, type Soreness } from "@/components/body-diagram";

// Fields an undo can put back. The API treats null as "no change", so a value that
// was never set can't be cleared through it; undo only offers to restore a previous one.
const UNDOABLE = [
  "soreness_overall",
  "sleep_quality_1_10",
  "energy_1_10",
  "stress_1_10",
  "motivation_1_10",
  "propranolol_taken",
  "illness_flag",
  "travel_flag",
  "muscle_soreness",
] as const;

/**
 * Daily check-in card — drives the deterministic auto-regulation gates.
 *
 * Stacked layout with sliders for 1–10 ratings (replaces 10-button rows),
 * pill toggle for propranolol, and inline state pills for sick/travel.
 */
export function CheckinCard() {
  const qc = useQueryClient();
  const today = useQuery({ queryKey: ["checkin-today"], queryFn: api.checkinToday });

  const [propranolol, setPropranolol] = useState<boolean | null>(null);
  const [weightLbs, setWeightLbs] = useState<string>("");
  const [soreness, setSoreness] = useState<number | null>(null);
  const [sleepQ, setSleepQ] = useState<number | null>(null);
  const [energy, setEnergy] = useState<number | null>(null);
  const [stress, setStress] = useState<number | null>(null);
  const [motivation, setMotivation] = useState<number | null>(null);
  const [illness, setIllness] = useState<boolean>(false);
  const [travel, setTravel] = useState<boolean>(false);
  const [notes, setNotes] = useState<string>("");
  const [muscleSoreness, setMuscleSoreness] = useState<Soreness>({});
  const [editing, setEditing] = useState<boolean>(false);
  const [undo, setUndo] = useState<CheckinPayload | null>(null);
  const notesTimer = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    const t = today.data;
    if (!t) return;
    // eslint-disable-next-line react-hooks/set-state-in-effect -- seeds the form from the fetched check-in
    setPropranolol(t.propranolol_taken ?? null);
    setWeightLbs(
      t.body_weight_kg != null ? Math.round(t.body_weight_kg * 2.20462).toString() : "",
    );
    setSoreness(t.soreness_overall ?? null);
    setSleepQ(t.sleep_quality_1_10 ?? null);
    setEnergy(t.energy_1_10 ?? null);
    setStress(t.stress_1_10 ?? null);
    setMotivation(t.motivation_1_10 ?? null);
    setIllness(!!t.illness_flag);
    setTravel(!!t.travel_flag);
    setNotes(t.notes ?? "");
    setMuscleSoreness(t.muscle_soreness ?? {});
  }, [today.data]);

  const submit = useMutation({
    mutationFn: (body: CheckinPayload) => api.checkinSubmit(body),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["checkin-today"] });
      qc.invalidateQueries({ queryKey: ["daily-state"] });
      qc.invalidateQueries({ queryKey: ["readiness-today"] });
    },
  });

  function send(patch: CheckinPayload) {
    const t = today.data;
    const back: Record<string, unknown> = {};
    if (t) for (const k of UNDOABLE) if (k in patch && t[k] != null) back[k] = t[k];
    setUndo(Object.keys(back).length ? (back as CheckinPayload) : null);
    submit.mutate(patch);
  }

  function undoLast() {
    if (!undo) return;
    submit.mutate(undo);
    setUndo(null);
  }

  useEffect(() => {
    if (!undo) return;
    const id = setTimeout(() => setUndo(null), 8000);
    return () => clearTimeout(id);
  }, [undo]);

  function commitWeight() {
    const v = parseFloat(weightLbs);
    if (!Number.isFinite(v) || v <= 0) return;
    send({ body_weight_kg: v / 2.20462 });
  }

  function handleNotesChange(v: string) {
    setNotes(v);
    if (notesTimer.current) clearTimeout(notesTimer.current);
    notesTimer.current = setTimeout(() => send({ notes: v || null }), 800);
  }

  const complete =
    propranolol !== null &&
    weightLbs.trim() !== "" &&
    soreness !== null &&
    sleepQ !== null &&
    energy !== null &&
    stress !== null &&
    motivation !== null;

  if (complete && !editing) {
    return (
      <CheckinLogged
        propranolol={propranolol}
        weightLbs={weightLbs}
        soreness={soreness}
        sleepQ={sleepQ}
        energy={energy}
        stress={stress}
        motivation={motivation}
        illness={illness}
        travel={travel}
        notes={notes}
        onEdit={() => setEditing(true)}
      />
    );
  }

  return (
    <div className="shc-card shc-enter p-4 space-y-4">
      <div className="flex items-baseline justify-between">
        <Eyebrow>Today&apos;s check-in</Eyebrow>
        {submit.isPending ? (
          <span className="text-[10px] text-[var(--text-faint)]">saving…</span>
        ) : submit.isSuccess ? (
          <span className="text-[10px] text-[var(--positive)]">
            saved
            {undo && (
              <button type="button" className="ci-undo" onClick={undoLast}>
                undo
              </button>
            )}
          </span>
        ) : null}
      </div>

      {/* Two columns when there's room: inputs left, the body map right. Stacked
          in one narrow column the card ran 1,100px+ and left half of Today
          empty beside it. */}
      <div className="ci-grid">
      <div className="space-y-4 min-w-0">
      {/* Propranolol — pill toggle */}
      <Field label="Propranolol today">
        <PillToggle
          value={propranolol}
          onChange={(v) => {
            setPropranolol(v);
            send({ propranolol_taken: v });
          }}
        />
      </Field>

      {/* Weight — small inline input */}
      <Field label="Weight" suffix="lbs">
        <input
          type="number"
          step="1"
          inputMode="numeric"
          className="bg-transparent border border-[var(--hairline)] rounded-sm px-2 py-1 w-[64px] text-[12.5px] tabular-nums text-right text-[var(--text-primary)] focus:border-[var(--hairline-strong)] focus:outline-none"
          value={weightLbs}
          onChange={(e) => setWeightLbs(e.target.value)}
          onBlur={commitWeight}
          onKeyDown={(e) => e.key === "Enter" && commitWeight()}
        />
      </Field>

      {/* Soreness slider */}
      <Slider
        label="Soreness"
        value={soreness}
        onChange={(v) => { setSoreness(v); send({ soreness_overall: v }); }}
      />

      {/* Sleep quality slider */}
      <Slider
        label="Sleep quality"
        value={sleepQ}
        onChange={(v) => { setSleepQ(v); send({ sleep_quality_1_10: v }); }}
      />

      {/* Energy / Stress / Motivation */}
      <Slider
        label="Energy"
        value={energy}
        onChange={(v) => { setEnergy(v); send({ energy_1_10: v }); }}
      />
      <Slider
        label="Stress"
        value={stress}
        onChange={(v) => { setStress(v); send({ stress_1_10: v }); }}
        invertColor
      />
      <Slider
        label="Motivation"
        value={motivation}
        onChange={(v) => { setMotivation(v); send({ motivation_1_10: v }); }}
      />

      {/* Sick / Traveling state pills */}
      <div className="flex items-center gap-2 pt-1">
        <StatePill
          label="Sick"
          active={illness}
          tone="warn"
          onClick={() => { const v = !illness; setIllness(v); send({ illness_flag: v }); }}
        />
        <StatePill
          label="Traveling"
          active={travel}
          onClick={() => { const v = !travel; setTravel(v); send({ travel_flag: v }); }}
        />
      </div>

      {/* Notes */}
      <textarea
        placeholder="Any context for today…"
        rows={2}
        value={notes}
        onChange={(e) => handleNotesChange(e.target.value)}
        className="w-full bg-transparent border border-[var(--hairline)] rounded-sm px-2.5 py-1.5 text-[11.5px] text-[var(--text-primary)] placeholder:text-[var(--text-faint)] focus:border-[var(--hairline-strong)] focus:outline-none resize-none"
      />
      </div>

      {/* Body diagram — per-muscle soreness */}
      <div className="min-w-0">
        <BodyDiagram
          value={muscleSoreness}
          onChange={(next) => {
            setMuscleSoreness(next);
            send({ muscle_soreness: next });
          }}
        />
      </div>
      </div>

      {submit.isError ? (
        <p className="text-[10.5px] text-[var(--negative)] mt-1">
          {submit.error instanceof Error ? submit.error.message : "save failed"}
        </p>
      ) : null}
    </div>
  );
}

function CheckinLogged({
  propranolol,
  weightLbs,
  soreness,
  sleepQ,
  energy,
  stress,
  motivation,
  illness,
  travel,
  notes,
  onEdit,
}: {
  propranolol: boolean | null;
  weightLbs: string;
  soreness: number | null;
  sleepQ: number | null;
  energy: number | null;
  stress: number | null;
  motivation: number | null;
  illness: boolean;
  travel: boolean;
  notes: string;
  onEdit: () => void;
}) {
  const stats: { label: string; value: string }[] = [
    { label: "Propranolol", value: propranolol ? "Yes" : "No" },
    { label: "Weight", value: `${weightLbs} lbs` },
    { label: "Soreness", value: `${soreness}/10` },
    { label: "Sleep", value: `${sleepQ}/10` },
    { label: "Energy", value: `${energy}/10` },
    { label: "Stress", value: `${stress}/10` },
    { label: "Motivation", value: `${motivation}/10` },
  ];
  const flags: string[] = [];
  if (illness) flags.push("Sick");
  if (travel) flags.push("Traveling");

  return (
    <div className="shc-card shc-enter p-4 space-y-3">
      <div className="flex items-baseline justify-between">
        <Eyebrow>Today&apos;s check-in</Eyebrow>
        <button
          type="button"
          onClick={onEdit}
          className="text-[10px] text-[var(--text-muted)] hover:text-[var(--text-primary)] transition-colors"
        >
          Edit
        </button>
      </div>

      <div className="flex items-center gap-2">
        <span
          className="inline-flex items-center justify-center w-4 h-4 rounded-full text-[9px] font-bold"
          style={{ background: "var(--positive)", color: "var(--bg)" }}
        >
          <CheckIcon size={9} />
        </span>
        <span className="text-[12.5px] font-medium text-[var(--text-primary)]">
          Check-in logged
        </span>
      </div>

      <div className="grid grid-cols-2 gap-x-3 gap-y-1.5">
        {stats.map((s) => (
          <div key={s.label} className="flex items-baseline justify-between">
            <span className="text-[10.5px] text-[var(--text-muted)]">{s.label}</span>
            <span className="text-[11.5px] tabular-nums text-[var(--text-primary)]">
              {s.value}
            </span>
          </div>
        ))}
      </div>

      {flags.length > 0 && (
        <div className="flex gap-1.5 pt-1">
          {flags.map((f) => (
            <span
              key={f}
              className="text-[10px] px-2 py-0.5 rounded-full border border-[var(--negative)] text-[var(--negative)]"
            >
              {f}
            </span>
          ))}
        </div>
      )}

      {notes && (
        <p className="text-[11px] text-[var(--text-muted)] italic border-t border-[var(--hairline)] pt-2">
          {notes}
        </p>
      )}
    </div>
  );
}

function Field({ label, suffix, children }: { label: string; suffix?: string; children: React.ReactNode }) {
  return (
    <div className="flex items-center justify-between gap-3">
      <span className="text-[11.5px] text-[var(--text-muted)]">
        {label}
        {suffix ? <span className="text-[10px] text-[var(--text-faint)] ml-1">{suffix}</span> : null}
      </span>
      {children}
    </div>
  );
}

function touchValue(e: ReactPointerEvent<HTMLInputElement>): number {
  const r = e.currentTarget.getBoundingClientRect();
  const t = Math.min(1, Math.max(0, (e.clientX - r.left) / r.width));
  return Math.round(1 + t * 9);
}

function Slider({
  label,
  value,
  onChange,
  invertColor = false,
}: {
  label: string;
  value: number | null;
  onChange: (v: number) => void;
  invertColor?: boolean;
}) {
  const display = value ?? 0;
  const pct = value != null ? ((value - 1) / 9) * 100 : 0;
  // For inverted sliders (stress), walk from neutral → red as value rises.
  const fillColor = invertColor && value != null
    ? value <= 4 ? "var(--positive)" : value <= 6 ? "var(--neutral)" : "var(--negative)"
    : "var(--text-primary)";
  return (
    <div className="space-y-1.5">
      <div className="flex items-baseline justify-between">
        <span className="text-[11.5px] text-[var(--text-muted)]">{label}</span>
        <span className="text-[12.5px] tabular-nums font-medium text-[var(--text-primary)]">
          {value != null ? value : "—"}
          <span className="text-[9.5px] text-[var(--text-faint)] ml-0.5">/10</span>
        </span>
      </div>
      <div className="slider-row relative flex items-center">
        <div className="absolute inset-x-0 h-[3px] rounded-full bg-[var(--hairline-strong)]" />
        {value != null && (
          <div
            className="absolute h-[3px] rounded-full"
            style={{ width: `${pct}%`, background: fillColor, transition: "width 140ms ease, background 300ms ease" }}
          />
        )}
        <input
          type="range"
          min={1}
          max={10}
          step={1}
          value={display}
          aria-label={label}
          onChange={(e) => onChange(parseInt(e.target.value, 10))}
          onPointerDown={(e) => {
            // Touch: a native range only moves when the finger lands on the thumb,
            // so a near miss scrolled the page. Grab anywhere on the scale instead.
            if (e.pointerType === "mouse") return;
            onChange(touchValue(e));
            e.currentTarget.setPointerCapture(e.pointerId);
          }}
          onPointerMove={(e) => {
            if (e.pointerType === "mouse" || !e.currentTarget.hasPointerCapture(e.pointerId)) return;
            onChange(touchValue(e));
          }}
          className="relative w-full appearance-none bg-transparent cursor-pointer slider-input"
        />
      </div>
    </div>
  );
}

function PillToggle({
  value,
  onChange,
}: {
  value: boolean | null;
  onChange: (v: boolean | null) => void;
}) {
  return (
    <div className="inline-flex rounded-full border border-[var(--hairline-strong)] overflow-hidden">
      {[
        { v: true, label: "Yes" },
        { v: false, label: "No" },
      ].map((o) => {
        const active = value === o.v;
        return (
          <button
            key={String(o.v)}
            type="button"
            onClick={() => onChange(active ? null : o.v)}
            className="px-2.5 py-0.5 text-[11px] font-medium transition-colors"
            style={{
              background: active ? "var(--text-primary)" : "transparent",
              color: active ? "var(--bg)" : "var(--text-muted)",
            }}
          >
            {o.label}
          </button>
        );
      })}
    </div>
  );
}

function StatePill({
  label,
  active,
  onClick,
  tone,
}: {
  label: string;
  active: boolean;
  onClick: () => void;
  tone?: "warn";
}) {
  const accent = tone === "warn" ? "var(--negative)" : "var(--text-primary)";
  return (
    <button
      type="button"
      onClick={onClick}
      className="px-2.5 py-1 text-[11px] rounded-full border transition-colors"
      style={{
        background: active ? `${accent}` : "transparent",
        color: active ? "var(--bg)" : "var(--text-muted)",
        borderColor: active ? accent : "var(--hairline)",
        opacity: active ? 1 : 0.85,
      }}
    >
      {label}
    </button>
  );
}
