"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { strideActions, useStrideLocal } from "./store";
import { useToday } from "./use-today";
import { stamp } from "./format";

const NAV = [
  { href: "/stride/today", label: "Today" },
  { href: "/stride/delivery", label: "Delivery" },
  { href: "/stride/inbox", label: "Inbox" },
  { href: "/stride/promises", label: "Promises" },
  { href: "/stride/meetings", label: "Meetings" },
  { href: "/stride/ask", label: "Ask Stride" },
  { href: "/stride/connections", label: "Connections" },
];

function Mark() {
  return (
    <svg className="st-mark" viewBox="0 0 30 16" aria-hidden="true" focusable="false">
      <path d="M7 0h6L6 16H0z M17 0h6l-7 16h-6z M27 0h3L23 16h-6z" fill="currentColor" />
    </svg>
  );
}

function isEditing(el: EventTarget | null): boolean {
  const t = el as HTMLElement | null;
  return !!t && (t.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(t.tagName));
}

function CaptureDialog() {
  const local = useStrideLocal();
  const { state } = useToday();
  const ref = useRef<HTMLDialogElement>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const d = ref.current;
    if (!d) return;
    if (local.captureOpen && !d.open) d.showModal();
    if (!local.captureOpen && d.open) d.close();
  }, [local.captureOpen]);

  function save(text: string) {
    if (!strideActions.saveCapture(text, state?.as_of ?? new Date(0).toISOString())) {
      setError("Nothing to save. Type a line first.");
    } else setError(null);
  }

  return (
    <dialog ref={ref} className="st-dialog" aria-labelledby="st-capture-title" onClose={() => strideActions.closeCapture()}>
      <h2 id="st-capture-title" className="st-h2">Capture</h2>
      <label className="st-sr" htmlFor="st-capture-text">Capture a note or commitment</label>
      <textarea
        id="st-capture-text"
        className="st-input"
        rows={4}
        autoFocus
        value={local.captureDraft}
        placeholder="What do you want to remember? Enter saves, Shift+Enter adds a line."
        onChange={(e) => { setError(null); strideActions.setDraft(e.target.value); }}
        onKeyDown={(e) => {
          if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
            e.preventDefault();
            save(e.currentTarget.value);
          }
        }}
      />
      <p className="st-meta" role="status">{error ?? "Saved on this device only. No deadline is guessed."}</p>
      <div className="st-row">
        <button type="button" className="st-pill" onClick={() => save(local.captureDraft)}>Save</button>
        <button type="button" className="st-link-btn" onClick={() => strideActions.closeCapture()}>Cancel (Esc)</button>
      </div>
    </dialog>
  );
}

export function StrideShell({ children }: { children: React.ReactNode }) {
  const path = usePathname();
  const local = useStrideLocal();
  const { state, meta } = useToday();

  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if (e.key.toLowerCase() === "c" && !e.metaKey && !e.ctrlKey && !e.altKey && !isEditing(e.target)) {
        e.preventDefault();
        strideActions.openCapture();
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  return (
    <div className={`stride-root${local.focus ? " st-focus" : ""}`}>
      <a className="st-skip" href="#st-main">Skip to content</a>
      <div className="st-bar">
      <header className="st-header">
        <Link href="/stride/today" className="st-brand" aria-label="STRIDE, Today">
          <Mark />
          <span className="st-word">STRIDE</span>
        </Link>
        <div className="st-header-tools">
          <span className="st-mono st-team">{meta ? `Demo · ${state?.team_name ?? ""}` : "Demo"}</span>
          <button type="button" className="st-text-btn" aria-pressed={local.focus} onClick={() => strideActions.setFocus(!local.focus)}>
            {local.focus ? "Exit focus" : "Focus"}
          </button>
          <button type="button" className="st-capture" onClick={() => strideActions.openCapture()} aria-keyshortcuts="C">
            + Capture
          </button>
        </div>
      </header>
      </div>
      {!local.focus && (
        <div className="st-bar">
          <nav className="st-nav" aria-label="STRIDE sections">
            {NAV.map((n) => (
              <Link key={n.href} href={n.href} aria-current={path === n.href ? "page" : undefined} className="st-nav-link">
                {n.label}
              </Link>
            ))}
          </nav>
        </div>
      )}
      <div className="st-notice" role="status" aria-live="polite">
        {local.notice && (
          <>
            <span>{local.notice}</span>
            {local.canUndo && <button type="button" className="st-link-btn" onClick={() => strideActions.undo()}>Undo</button>}
            <button type="button" className="st-link-btn" onClick={() => strideActions.dismissNotice()}>Dismiss</button>
          </>
        )}
      </div>
      <main id="st-main" className="st-page" tabIndex={-1}>
        {children}
        {state && (
          <p className="st-meta st-footer-line">
            {meta?.label}
            {" · "}
            {state.sources.line}
            {" · "}
            {stamp(state)}
          </p>
        )}
      </main>
      <CaptureDialog />
    </div>
  );
}
