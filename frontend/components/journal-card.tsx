"use client";

import { useState, type ReactNode } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, type CheckinPayload, type JournalMed, type JournalMedException, type JournalQuestion } from "@/lib/api";
import { ENERGY, energyTap } from "@/lib/morning";

const REFRESH = ["journal-today", "checkin-today", "daily-state", "readiness-today", "pain-due"];
const REGIONS = ["knee", "hip", "lower_back", "shoulder", "elbow", "wrist", "neck", "ankle"];
const PAIN = ["", "twinge", "limited a lift", "stopped a lift"];
const SORE = ["", "mild", "moderate", "bad"];
const TONE = ["", "clear", "soft", "hard"];
const name = (key: string) => key.replaceAll("_", " ");

type Send = (job: () => Promise<unknown>) => void;

function Row({ label, hint, children }: { label: string; hint?: string; children: ReactNode }) {
  return (
    <div className="jn-row" role="group" aria-label={label}>
      <span className="td-label">{label}</span>
      <div>{children}</div>
      {hint && <small>{hint}</small>}
    </div>
  );
}

function Btn({ on, busy, onClick, children }: { on?: boolean; busy: boolean; onClick: () => void; children: ReactNode }) {
  return (
    <button type="button" className="ml-btn" aria-pressed={on} disabled={busy} onClick={onClick}>
      {children}
    </button>
  );
}

/** Tap to cycle none, 1, 2, 3 for each key; saving an empty set records "none", not "unasked". */
function Levels({ keys, levels, answer, busy, none, onSave }: {
  keys: string[];
  levels: string[];
  answer: Record<string, number> | null;
  busy: boolean;
  none: string;
  onSave: (v: Record<string, number>) => void;
}) {
  const [draft, setDraft] = useState<Record<string, number> | null>(null);
  const value = draft ?? answer ?? {};
  const tap = (k: string) => {
    const n = ((value[k] ?? 0) + 1) % 4;
    const next = { ...value };
    if (n) next[k] = n;
    else delete next[k];
    setDraft(next);
  };
  const any = Object.keys(value).length > 0;
  return (
    <>
      {keys.map((k) => (
        <button key={k} type="button" className={`td-chip ${TONE[value[k] ?? 0]}`} onClick={() => tap(k)}>
          {name(k)}
          {value[k] ? ` · ${levels[value[k]]}` : ""}
        </button>
      ))}
      <Btn
        busy={busy}
        on={draft == null && answer != null}
        onClick={() => {
          onSave(value);
          setDraft(null);
        }}
      >
        {any ? "Save" : none}
      </Btn>
    </>
  );
}

function Meds({ q, meds, today, busy, send }: {
  q: JournalQuestion;
  meds: JournalMed[];
  today: string;
  busy: boolean;
  send: Send;
}) {
  const [open, setOpen] = useState(false);
  const [draft, setDraft] = useState<JournalMedException[] | null>(null);
  const picked = draft ?? (q.exceptions ?? []).map((e) => ({ name: e.name, kind: e.kind, day: e.about_date }));
  const yesterday = new Date(Date.parse(`${today}T00:00:00Z`) - 86_400_000).toISOString().slice(0, 10);
  // One mark per medication and day.
  const toggle = (e: JournalMedException) => {
    const same = picked.find((p) => p.name === e.name && p.day === e.day);
    const rest = picked.filter((p) => p !== same);
    setDraft(same?.kind === e.kind ? rest : [...rest, e]);
  };
  const save = (list: JournalMedException[]) => {
    send(() => api.journalAnswer({ key: "meds", exceptions: list }));
    setDraft(null);
    setOpen(false);
  };
  return (
    <Row label="Medication different yesterday?" hint="Everything on your list counts as taken unless you mark it.">
      <Btn busy={busy} on={q.answer === 0 && !open} onClick={() => save([])}>
        No change
      </Btn>
      <Btn busy={busy} on={q.answer === 1 || open} onClick={() => setOpen((o) => !o)}>
        {picked.length ? `${picked.length} marked` : "Something differed"}
      </Btn>
      {open && (
        <ul className="jn-meds">
          {meds.map((m) => (
            <li key={m.name}>
              <span>
                {m.name}
                {m.dose ? ` · ${m.dose}` : ""}
              </span>
              {(m.as_needed
                ? [["taken", yesterday, "Took yesterday"], ["taken", today, "Took today"]]
                : [["skipped", yesterday, "Skipped"], ["extra", yesterday, "Extra"]]
              ).map(([kind, day, label]) => (
                <Btn
                  key={label}
                  busy={busy}
                  on={picked.some((p) => p.name === m.name && p.day === day && p.kind === kind)}
                  onClick={() => toggle({ name: m.name, kind: kind as JournalMedException["kind"], day })}
                >
                  {label}
                </Btn>
              ))}
            </li>
          ))}
          <li>
            <Btn busy={busy} onClick={() => save(picked)}>
              Save
            </Btn>
          </li>
        </ul>
      )}
    </Row>
  );
}

function Question({ q, meds, today, busy, send }: {
  q: JournalQuestion;
  meds: JournalMed[];
  today: string;
  busy: boolean;
  send: Send;
}) {
  const checkin = (p: CheckinPayload) => send(() => api.checkinSubmit(p));
  const yesNo = (label: string, answer: unknown, set: (yes: boolean) => void, hint?: string) => (
    <Row label={label} hint={hint}>
      <Btn busy={busy} on={answer === false || answer === 0} onClick={() => set(false)}>
        No
      </Btn>
      <Btn busy={busy} on={answer === true || answer === 1} onClick={() => set(true)}>
        Yes
      </Btn>
    </Row>
  );
  const rotating = (yes: boolean) => send(() => api.journalAnswer({ key: q.key, value: yes ? 1 : 0 }));

  switch (q.key) {
    case "energy": {
      const tap = energyTap(q.answer as number | null);
      return (
        <Row label="Energy">
          {ENERGY.map((e) => (
            <Btn key={e.v} busy={busy} on={tap?.v === e.v} onClick={() => checkin({ energy_1_10: e.v })}>
              {e.label}
            </Btn>
          ))}
        </Row>
      );
    }
    case "sick":
      return yesNo("Sick?", q.answer, (yes) => checkin({ illness_flag: yes }), "Yes makes today a rest day.");
    case "meds":
      return <Meds q={q} meds={meds} today={today} busy={busy} send={send} />;
    case "pain":
      return (
        <Row label="Pain or injury?" hint="Limited or stopped a lift: those lifts come out for 3 days.">
          <Levels keys={REGIONS} levels={PAIN} none="No pain" busy={busy} answer={q.answer as Record<string, number> | null} onSave={(v) => checkin({ date: q.date, joint_pain: v })} />
        </Row>
      );
    case "soreness":
      return (
        <Row label="Sore anywhere you trained?">
          <Levels keys={q.muscles ?? []} levels={SORE} none="Not sore" busy={busy} answer={q.answer as Record<string, number> | null} onSave={(v) => checkin({ muscle_soreness: v })} />
        </Row>
      );
    case "side_effects":
      return yesNo("Any side effects?", q.answer, rotating, `Recently changed: ${(q.about ?? []).join(", ")}`);
    default:
      return yesNo(q.text ?? name(q.key), q.answer, rotating, "Asked for an open lab study.");
  }
}

/** The morning journal: three fixed questions plus whatever today calls for. */
export function JournalCard() {
  const qc = useQueryClient();
  const journal = useQuery({ queryKey: ["journal-today"], queryFn: api.journalToday });
  const [editing, setEditing] = useState(false);
  const [notes, setNotes] = useState<string | null>(null);
  const save = useMutation({
    mutationFn: (job: () => Promise<unknown>) => job(),
    onSuccess: () => Promise.all(REFRESH.map((k) => qc.invalidateQueries({ queryKey: [k] }))),
  });

  if (journal.isError && !journal.data) return <p className="td-err">Unavailable: the journal. Details are in the data status above.</p>;
  const j = journal.data;
  if (!j) return <div className="ts-skeleton td-skel" style={{ height: 160 }} />;

  const open = j.questions.filter((q) => q.answer == null).length;
  const send: Send = (job) => save.mutate(job);
  const done = open === 0 && j.proposals.length === 0 && !editing && !save.isError;
  return (
    <section className={`jn-card scroll-mt-24${done ? " jn-done" : ""}`} id="journal" aria-label="Journal">
      {done ? (
        <>
          <span className="td-label">Journal done</span>
          <button type="button" className="ml-btn" onClick={() => setEditing(true)}>
            Edit
          </button>
        </>
      ) : (
        <>
          {j.questions.map((q) => (
            <Question key={q.key} q={q} meds={j.regimen} today={j.date} busy={save.isPending} send={send} />
          ))}
          {j.proposals.map((p) => (
            <Row key={p.key} label={`The lab wants to ask: ${p.text}`} hint={`${p.purpose} · until ${p.end_date}`}>
              <Btn busy={save.isPending} onClick={() => send(() => api.journalDecide(p.key, true))}>
                Approve
              </Btn>
              <Btn busy={save.isPending} onClick={() => send(() => api.journalDecide(p.key, false))}>
                No
              </Btn>
            </Row>
          ))}
          <Row label="Optional">
            <Btn busy={save.isPending} on={j.travel === true} onClick={() => send(() => api.checkinSubmit({ travel_flag: !j.travel }))}>
              Traveling
            </Btn>
            <input
              className="jn-note"
              aria-label="Note for today"
              placeholder="Any context for today…"
              value={notes ?? j.notes ?? ""}
              onChange={(e) => setNotes(e.target.value)}
              onBlur={() => {
                if (notes != null && notes !== (j.notes ?? "")) send(() => api.checkinSubmit({ notes }));
              }}
            />
            {editing && (
              <Btn busy={false} onClick={() => setEditing(false)}>
                Done
              </Btn>
            )}
          </Row>
          {save.isError && <p className="td-err" role="alert">Not saved: {(save.error as Error).message}</p>}
        </>
      )}
    </section>
  );
}
