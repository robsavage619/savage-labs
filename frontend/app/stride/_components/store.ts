"use client";

import { useSyncExternalStore } from "react";
import { getState, strideWrite, StrideWriteError, type StateResponse, type WriteResponse } from "@/lib/stride-api";

/** A failed write kept on screen with what the user was saving. Never a disappearing toast. */
export interface Problem {
  scope: "capture" | "draft" | "action" | "load";
  message: string;
  code: string;
  attempted: Record<string, unknown> | null;
  retry: (() => void) | null;
}

export interface UiState {
  server: StateResponse | null;
  loadError: boolean;
  captureOpen: boolean;
  captureText: string;
  notice: string | null;
  problem: Problem | null;
  pending: boolean;
}

const TEXT_KEY = "stride-capture-text-v1";
const DEFAULT: UiState = { server: null, loadError: false, captureOpen: false, captureText: "", notice: null, problem: null, pending: false };

let state: UiState = DEFAULT;
let started = false;
let loading: Promise<void> | null = null;
const listeners = new Set<() => void>();

function start(): void {
  started = true;
  try {
    state = { ...state, captureText: window.sessionStorage.getItem(TEXT_KEY) ?? "" };
  } catch {
    // Session storage can be blocked; the text is then kept in memory for this visit.
  }
}

function set(patch: Partial<UiState>): void {
  state = { ...state, ...patch };
  if ("captureText" in patch) {
    try {
      if (state.captureText) window.sessionStorage.setItem(TEXT_KEY, state.captureText);
      else window.sessionStorage.removeItem(TEXT_KEY);
    } catch {
      // See start().
    }
  }
  listeners.forEach((l) => l());
}

function subscribe(cb: () => void): () => void {
  listeners.add(cb);
  return () => listeners.delete(cb);
}

export function useStrideLocal(): UiState {
  return useSyncExternalStore(
    subscribe,
    () => {
      if (!started) start();
      return state;
    },
    () => DEFAULT,
  );
}

/** Fetch the stored page state once; safe to call from every component. */
export function loadStride(force = false): Promise<void> {
  if (loading) return loading;
  if (state.server && !force) return Promise.resolve();
  loading = getState()
    .then((server) => set({ server, loadError: false }))
    .catch(() => set({ loadError: true }))
    .finally(() => { loading = null; });
  return loading;
}

type Scope = Problem["scope"];

/** If the control that had focus left the page (a row moved or closed), land on Undo, else the page. */
function keepFocus(): void {
  requestAnimationFrame(() => {
    requestAnimationFrame(() => {
      if (document.activeElement && document.activeElement !== document.body) return;
      (document.getElementById("st-undo-btn") ?? document.getElementById("st-main"))?.focus();
    });
  });
}

async function write(scope: Scope, method: "POST" | "PATCH" | "PUT", path: string, body: unknown): Promise<WriteResponse | null> {
  set({ pending: true });
  try {
    const res = await strideWrite(method, path, body);
    set({ server: res, loadError: false, pending: false, problem: null, notice: res.notice ?? state.notice });
    keepFocus();
    return res;
  } catch (e) {
    const err = e instanceof StrideWriteError ? e : new StrideWriteError("The local write failed. Nothing was saved.", "failed", 0, null);
    set({
      pending: false,
      problem: { scope, message: err.message, code: err.code, attempted: err.attempted, retry: () => void write(scope, method, path, body) },
    });
    if (err.status === 409) void loadStride(true);
    return null;
  }
}

const rev = (kind: "actions" | "promises" | "drafts", id: string): number => state.server?.local.revisions[kind][id] ?? 0;
let captureKey: { key: string; text: string } | null = null;

function newKey(): string {
  const c = globalThis.crypto;
  return typeof c?.randomUUID === "function" ? c.randomUUID() : `k-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
}

export const strideActions = {
  /** Done: closes the local action only. Sources are never changed. */
  close: (id: string) => write("action", "PATCH", `actions/${id}`, { expected_revision: rev("actions", id), op: "done" }),
  complete: (id: string, completing: boolean) =>
    write("action", "PATCH", `promises/${id}`, { expected_revision: rev("promises", id), op: completing ? "complete" : "reopen" }),
  async defer(id: string, wakeIso: string) {
    const res = await write("action", "PATCH", `actions/${id}`, { expected_revision: rev("actions", id), op: "defer", wake_time: wakeIso });
    const label = res?.state.deferred.find((d) => d.action_id === id)?.wake_label;
    if (label) set({ notice: `Deferred until ${label}` });
    return res;
  },
  async wait(id: string, person: string, checkBackIso: string) {
    const res = await write("action", "PATCH", `actions/${id}`, { expected_revision: rev("actions", id), op: "wait", waiting_on: person, wake_time: checkBackIso });
    const label = res?.state.deferred.find((d) => d.action_id === id)?.wake_label;
    if (label) set({ notice: `Waiting on ${person} · check back ${label}` });
    return res;
  },
  bringBack: (id: string) => write("action", "PATCH", `actions/${id}`, { expected_revision: rev("actions", id), op: "bring_back" }),
  acknowledgeWake: (id: string) => write("action", "PATCH", `actions/${id}`, { expected_revision: rev("actions", id), op: "acknowledge_wake" }),
  confirmPromise: (id: string) => write("action", "PATCH", `promises/${id}`, { expected_revision: rev("promises", id), op: "confirm" }),
  dismissPromise: (id: string, reason: string | null) =>
    write("action", "PATCH", `promises/${id}`, { expected_revision: rev("promises", id), op: "dismiss", reason }),
  select: (id: string | null) => write("action", "PUT", "view", { selected_id: id }),
  setFocus: (on: boolean) => write("action", "PUT", "view", { focus: on }),
  setResume: (text: string) => write("action", "PUT", "view", { resume_note: text }),
  review: () => write("action", "POST", "review", { displayed_revisions: state.server?.state.since.displayed_revisions ?? {} }),
  undo: () => write("action", "POST", "undo", { mutation_id: state.server?.local.undo?.id ?? null }),
  /** Keep a draft on this device. Resolves false (and surfaces the problem) when it was not stored. */
  async saveDraft(id: string, text: string): Promise<boolean> {
    return (await write("draft", "PUT", `drafts/${id}`, { text, expected_revision: rev("drafts", id) })) !== null;
  },
  dismissNotice: () => set({ notice: null, problem: null }),
  openCapture: () => set({ captureOpen: true }),
  closeCapture: () => set({ captureOpen: false }),
  setCaptureText: (text: string) => set({ captureText: text }),
  /** Save a capture. A retry of the same text reuses the same key, so it can never double up. */
  async saveCapture(text: string): Promise<boolean> {
    const clean = text.trim();
    if (!clean) return false;
    if (captureKey?.text !== clean) captureKey = { key: newKey(), text: clean };
    const res = await write("capture", "POST", "captures", { text, key: captureKey.key });
    if (!res) return false;
    captureKey = null;
    set({ captureText: "", captureOpen: false });
    return true;
  },
};

/** Set when the user promotes an item so the new heading takes focus once it renders. */
export const focusRequest = { pending: false };

