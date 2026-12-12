"use client";

import { useEffect, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  closeRoutine, listRoutines, openRoutine, runRoutine, useOpenRoutine,
  type Open, type RoutineMeta, type RoutinePreview,
} from "./routines-run";

/** True when typing should stay in the control (inputs, textareas, selects, contenteditable). */
export function isEditable(t: EventTarget | null): boolean {
  if (!(t instanceof HTMLElement)) return false;
  return t.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(t.tagName);
}

/** A contextual control for one routine. It calls the same handler as the palette. */
export function RoutineButton({ id, label, params }: { id: string; label?: string; params?: { query?: string; audience?: string } }) {
  return (
    <button type="button" className="st-link-btn" onClick={() => openRoutine(id, params)}>
      {label ?? `Open /${id}`}
    </button>
  );
}

/** Commands button, slash shortcut, filterable list and the shared result dialog. */
export function RoutinesPalette() {
  const [listOpen, setListOpen] = useState(false);
  const [filter, setFilter] = useState("");
  const [active, setActive] = useState(0);
  const btn = useRef<HTMLButtonElement>(null);
  const routines = useQuery({ queryKey: ["stride", "routines"], queryFn: listRoutines, staleTime: Infinity });

  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if (e.key === "/" && !e.metaKey && !e.ctrlKey && !e.altKey && !isEditable(e.target)) {
        e.preventDefault();
        setListOpen(true);
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const rows: RoutineMeta[] = (routines.data ?? []).filter((r) => `${r.command} ${r.label}`.toLowerCase().includes(filter.toLowerCase().replace(/^\//, "")));
  const close = () => { setListOpen(false); setFilter(""); requestAnimationFrame(() => btn.current?.focus()); };
  const choose = (r: RoutineMeta, query?: string) => { setListOpen(false); setFilter(""); openRoutine(r.id, query ? { query } : {}); };

  return (
    <>
      <button ref={btn} type="button" className="st-ghost" aria-haspopup="dialog" aria-keyshortcuts="/" onClick={() => setListOpen(true)}>
        Commands
      </button>
      {listOpen && (
        <div role="dialog" aria-modal="true" aria-label="Commands" className="st-palette" style={{ position: "fixed", inset: "10% 0 auto", margin: "0 auto", width: "min(520px, 94vw)", background: "var(--card)", border: "1px solid var(--hairline-strong)", borderRadius: 14, padding: 12, zIndex: 20 }}>
          <label className="k-eyebrow" htmlFor="st-palette-input">Type to filter</label>
          <input
            id="st-palette-input"
            autoFocus
            role="combobox"
            aria-expanded="true"
            aria-controls="st-palette-list"
            aria-activedescendant={rows[active] ? `st-cmd-${rows[active].id}` : undefined}
            value={filter}
            onChange={(e) => { setFilter(e.target.value); setActive(0); }}
            onKeyDown={(e) => {
              if (e.key === "Escape") { e.preventDefault(); close(); }
              else if (e.key === "ArrowDown") { e.preventDefault(); setActive((a) => Math.min(a + 1, rows.length - 1)); }
              else if (e.key === "ArrowUp") { e.preventDefault(); setActive((a) => Math.max(a - 1, 0)); }
              else if (e.key === "Enter" && rows[active]) {
                e.preventDefault();
                const arg = filter.trim().split(/\s+/).slice(1).join(" ");
                choose(rows[active], arg || undefined);
              }
            }}
            style={{ width: "100%", minHeight: 44 }}
          />
          <ul id="st-palette-list" role="listbox" aria-label="Routines" style={{ listStyle: "none", margin: 0, padding: 0 }}>
            {rows.map((r, i) => (
              <li key={r.id} id={`st-cmd-${r.id}`} role="option" aria-selected={i === active} style={{ minHeight: 44, display: "flex", alignItems: "center", gap: 12, cursor: "pointer", opacity: i === active ? 1 : 0.75 }} onClick={() => choose(r)}>
                <span className="k-eyebrow">{r.command}</span>
                <span>{r.label}</span>
                <span className="k-eyebrow">{r.entry}</span>
              </li>
            ))}
            {routines.isError && <li role="alert">Could not load commands.</li>}
            {routines.data && rows.length === 0 && <li>No matching command.</li>}
          </ul>
          <p className="k-panel-q">Commands run locally. Nothing is sent and no calendar event changes.</p>
        </div>
      )}
      <RoutineDialog />
    </>
  );
}

function RoutineDialog() {
  const open = useOpenRoutine();
  return open ? <RoutineBody key={open.n} open={open} /> : null;
}

function RoutineBody({ open }: { open: Open }) {
  const [pick, setPick] = useState<string | null>(null);
  const key = `${open.n}|${pick ?? ""}`;
  const q = useQuery({
    queryKey: ["stride", "routine", key],
    queryFn: () => runRoutine(open.id, { ...open.params, ...(pick ? { person_id: pick } : {}) }),
    retry: false,
  });
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => { ref.current?.focus(); }, []);
  const p: RoutinePreview | undefined = q.data;
  return (
    <div ref={ref} tabIndex={-1} role="dialog" aria-modal="true" aria-label={p ? `${p.command} ${p.label}` : `/${open.id}`} onKeyDown={(e) => { if (e.key === "Escape") closeRoutine(); }} style={{ position: "fixed", inset: "6% 0 auto", margin: "0 auto", width: "min(640px, 94vw)", maxHeight: "86vh", overflow: "auto", background: "var(--card)", border: "1px solid var(--hairline-strong)", padding: 16, zIndex: 21 }}>
      <h2 className="k-panel-title">{p ? `${p.command} · ${p.label}` : `/${open.id}`}</h2>
      <p className="k-eyebrow">{p?.sample_label ?? "Sample data · fictional · not live"}</p>
      <div aria-live="polite">
        {q.isPending && <p>Loading…</p>}
        {q.isError && (
          <p role="alert">
            Could not run this routine: {q.error.message}{" "}
            <button type="button" className="st-link-btn" onClick={() => void q.refetch()}>Retry</button>
          </p>
        )}
        {p?.status === "needs_selection" && (
          <fieldset>
            <legend>Who do you mean? Choose before any personal context loads.</legend>
            {p.candidates.map((c) => (
              <label key={c.id} style={{ display: "flex", gap: 8, minHeight: 44, alignItems: "center" }}>
                <input type="radio" name="st-person" value={c.id} onChange={() => setPick(c.id)} />
                {c.name} <span className="k-eyebrow">{c.detail}</span>
              </label>
            ))}
          </fieldset>
        )}
        {p?.sections.map((s) => (
          <section key={s.title} aria-label={s.title}>
            <h3 className="k-eyebrow">{s.title}</h3>
            {s.items.length === 0 ? <p className="k-panel-q">None.</p> : (
              <ul>{s.items.map((i, n) => <li key={`${i.ref ?? "x"}-${n}`}>{i.text}</li>)}</ul>
            )}
          </section>
        ))}
        {p && p.gaps.length > 0 && (
          <section aria-label="Coverage and gaps">
            <h3 className="k-eyebrow">Gaps</h3>
            <ul>{p.gaps.map((g) => <li key={g}>{g}</li>)}</ul>
          </section>
        )}
        {p && p.offers.includes("plan_my_day") && (
          <p><a className="st-link-btn" href="/stride/today#plan-my-day" onClick={closeRoutine}>Plan my day</a></p>
        )}
      </div>
      <button type="button" className="st-pill" onClick={closeRoutine}>Close</button>
    </div>
  );
}
