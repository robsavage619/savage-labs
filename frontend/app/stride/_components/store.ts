"use client";

import { useSyncExternalStore } from "react";
import type { StrideOverrides } from "@/lib/stride-api";

export interface Capture { id: string; text: string; at: string }
interface Undo { inverse: () => Partial<LocalState> }

export interface LocalState extends StrideOverrides {
  focus: boolean;
  captures: Capture[];
  captureDraft: string;
  captureOpen: boolean;
  notice: string | null;
  canUndo: boolean;
}

const KEY = "stride-demo-local-v1";
const DEFAULT: LocalState = {
  closed: [], completed: [], deferred: {}, selected: null, focus: false,
  captures: [], captureDraft: "", captureOpen: false, notice: null, canUndo: false,
};

let state: LocalState = DEFAULT;
let loaded = false;
let undo: Undo | null = null;
const listeners = new Set<() => void>();

function load(): void {
  loaded = true;
  try {
    const raw = window.sessionStorage.getItem(KEY);
    if (raw) state = { ...DEFAULT, ...(JSON.parse(raw) as Partial<LocalState>), captureOpen: false, notice: null, canUndo: false };
  } catch {
    state = DEFAULT;
  }
}

function set(patch: Partial<LocalState>): void {
  state = { ...state, ...patch, canUndo: undo !== null };
  try {
    const keep = {
      closed: state.closed, completed: state.completed, deferred: state.deferred, selected: state.selected,
      focus: state.focus, captures: state.captures, captureDraft: state.captureDraft,
    };
    window.sessionStorage.setItem(KEY, JSON.stringify(keep));
  } catch {
    // Storage can be full or blocked; the in-memory state still works for this visit.
  }
  listeners.forEach((l) => l());
}

function subscribe(cb: () => void): () => void {
  listeners.add(cb);
  return () => listeners.delete(cb);
}

export function useStrideLocal(): LocalState {
  return useSyncExternalStore(
    subscribe,
    () => {
      if (!loaded) load();
      return state;
    },
    () => DEFAULT,
  );
}

const without = (list: string[], id: string) => list.filter((x) => x !== id);

/** Register the inverse first so ``set`` can publish ``canUndo`` in the same update. */
function act(patch: Partial<LocalState>, inverse: (() => Partial<LocalState>) | null): void {
  undo = inverse ? { inverse } : null;
  set(patch);
}

export const strideActions = {
  /** Close an action locally. Sources are never changed. */
  close(id: string): void {
    act(
      { closed: [...without(state.closed, id), id], selected: state.selected === id ? null : state.selected, notice: "Closed locally · Sources unchanged" },
      () => ({ closed: without(state.closed, id), notice: "Restored" }),
    );
  },
  /** Toggle a promise between open and done. */
  toggleComplete(id: string): void {
    const was = state.completed.includes(id);
    act(
      {
        completed: was ? without(state.completed, id) : [...state.completed, id],
        selected: state.selected === id && !was ? null : state.selected,
        notice: was ? "Reopened locally · Sources unchanged" : "Marked done locally · Sources unchanged",
      },
      () => ({ completed: was ? [...without(state.completed, id), id] : without(state.completed, id), notice: "Restored" }),
    );
  },
  defer(id: string, wakeIso: string, label: string): void {
    act(
      { deferred: { ...state.deferred, [id]: wakeIso }, selected: state.selected === id ? null : state.selected, notice: `Deferred until ${label}` },
      () => {
        const d = { ...state.deferred };
        delete d[id];
        return { deferred: d, notice: "Restored" };
      },
    );
  },
  bringBack(id: string): void {
    const d = { ...state.deferred };
    delete d[id];
    act({ deferred: d, notice: "Brought back" }, null);
  },
  select(id: string | null): void {
    set({ selected: id });
  },
  undo(): void {
    const u = undo;
    if (!u) return;
    undo = null;
    set(u.inverse());
  },
  dismissNotice(): void {
    set({ notice: null });
  },
  setFocus(on: boolean): void {
    set({ focus: on });
  },
  openCapture(): void {
    set({ captureOpen: true });
  },
  closeCapture(): void {
    set({ captureOpen: false });
  },
  setDraft(text: string): void {
    set({ captureDraft: text });
  },
  /** Save a capture locally. Returns false (and keeps the text) when it is empty. */
  saveCapture(text: string, at: string): boolean {
    const t = text.trim();
    if (!t) return false;
    act(
      {
        captures: [...state.captures, { id: `cap-${state.captures.length + 1}`, text: t, at }],
        captureDraft: "",
        captureOpen: false,
        notice: "Captured locally · no deadline guessed",
      },
      null,
    );
    return true;
  },
};

export function overridesOf(s: LocalState): StrideOverrides {
  return { closed: s.closed, completed: s.completed, deferred: s.deferred, selected: s.selected };
}

/** Set when the user promotes an item so the new heading takes focus once it renders. */
export const focusRequest = { pending: false };
