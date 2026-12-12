"use client";

import { useSyncExternalStore } from "react";
import { strideWrite } from "@/lib/stride-api";

const BASE = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8000";

export interface RoutineItem { text: string; ref: string | null }
export interface RoutineSection { title: string; items: RoutineItem[] }
export interface RoutineCandidate { id: string; name: string; detail: string }
export interface RoutinePreview {
  routine: string;
  command: string;
  label: string;
  entry: string;
  sample_label: string;
  status: "ok" | "needs_selection" | "no_history";
  sections: RoutineSection[];
  candidates: RoutineCandidate[];
  gaps: string[];
  offers: string[];
  audience: string | null;
}
export interface RoutineMeta { id: string; command: string; label: string; entry: string }
export type RoutineParams = { person_id?: string; query?: string; audience?: string };

async function getJson<T>(path: string): Promise<T> {
  const r = await fetch(`${BASE}/api/stride/${path}`, { cache: "no-store" });
  if (!r.ok) {
    const d = ((await r.json().catch(() => ({}))) as { detail?: string }).detail;
    throw new Error(typeof d === "string" ? d : `The local service answered ${r.status}.`);
  }
  return (await r.json()) as T;
}

/** The one handler. The palette and every contextual button call this, so scope and result match. */
export async function runRoutine(id: string, params: RoutineParams = {}): Promise<RoutinePreview> {
  const q = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v) q.set(k, v);
  const body = await getJson<{ preview: RoutinePreview }>(`routines/${id}?${q.toString()}`);
  return body.preview;
}

export const listRoutines = () => getJson<{ routines: RoutineMeta[] }>("routines").then((b) => b.routines);

export interface Draft {
  audience: string;
  label: string;
  lines: string[];
  text: string;
  sources: string[];
  local_only: boolean;
}
export const getDraft = (audience: string, person?: string) =>
  getJson<{ draft: Draft }>(`audience-drafts/${audience}${person ? `?person=${encodeURIComponent(person)}` : ""}`).then((b) => b.draft);

export const writeJson = <T>(path: string, body: unknown) => strideWrite("POST", path, body) as unknown as Promise<T>;

// Open-routine state is shared so a button anywhere opens the same dialog the palette uses.
export interface Open { n: number; id: string; params: RoutineParams; returnTo: HTMLElement | null }
let open: Open | null = null;
let seq = 0;
const subs = new Set<() => void>();
const emit = () => subs.forEach((f) => f());

export function openRoutine(id: string, params: RoutineParams = {}): void {
  open = { n: ++seq, id, params, returnTo: document.activeElement instanceof HTMLElement ? document.activeElement : null };
  emit();
}
export function closeRoutine(): void {
  const back = open?.returnTo;
  open = null;
  emit();
  requestAnimationFrame(() => back?.focus());
}
export function useOpenRoutine(): Open | null {
  return useSyncExternalStore(
    (f) => { subs.add(f); return () => subs.delete(f); },
    () => open,
    () => null,
  );
}
