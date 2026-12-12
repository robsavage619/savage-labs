"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { strideActions, useStrideLocal } from "./store";
import { useToday } from "./use-today";
import { stamp } from "./format";
import { StateBanners } from "./state-banners";
import { loadStride } from "./store";
import { RoutinesPalette } from "./routines-palette";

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
  const ui = useStrideLocal();
  const ref = useRef<HTMLDialogElement>(null);
  const opener = useRef<HTMLElement | null>(null);
  const [empty, setEmpty] = useState(false);
  const problem = ui.problem?.scope === "capture" ? ui.problem : null;

  useEffect(() => {
    const d = ref.current;
    if (!d) return;
    if (ui.captureOpen && !d.open) {
      const a = document.activeElement;
      opener.current = a instanceof HTMLElement && a !== document.body ? a : null;
      d.showModal();
    }
    if (!ui.captureOpen && d.open) d.close();
  }, [ui.captureOpen]);

  function closed() {
    strideActions.closeCapture();
    const back = opener.current && document.contains(opener.current) ? opener.current : document.getElementById("st-capture-btn");
    back?.focus();
  }

  async function save() {
    if (!ui.captureText.trim()) return setEmpty(true);
    setEmpty(false);
    await strideActions.saveCapture(ui.captureText);
  }

  return (
    <dialog ref={ref} className="st-dialog" aria-labelledby="st-capture-title" onClose={closed}>
      <h2 id="st-capture-title" className="st-h2">Capture</h2>
      <label className="st-sr" htmlFor="st-capture-text">Capture a note or commitment</label>
      <textarea
        id="st-capture-text"
        className="st-input"
        rows={4}
        autoFocus
        value={ui.captureText}
        placeholder="What do you want to remember? Enter saves, Shift+Enter adds a line."
        onChange={(e) => { setEmpty(false); strideActions.setCaptureText(e.target.value); }}
        onKeyDown={(e) => {
          if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
            e.preventDefault();
            void save();
          }
        }}
      />
      {(empty || problem) && (
        <p className="st-warn" role="alert">
          {empty ? "Nothing to save. Type a line first." : `${problem?.message} Your text is still here.`}
        </p>
      )}
      <p className="st-meta" role="status">
        {ui.pending ? "Saving…" : "Saved on this device only. No deadline is guessed."}
      </p>
      <div className="st-row">
        <button type="button" className="st-pill" disabled={ui.pending} onClick={() => void save()}>
          {problem ? "Retry save" : "Save"}
        </button>
        <button type="button" className="st-link-btn" onClick={() => ref.current?.close()}>Cancel (Esc)</button>
      </div>
    </dialog>
  );
}

export function StrideShell({ children }: { children: React.ReactNode }) {
  const path = usePathname();
  const { ui, state, meta, local } = useToday();
  const focus = local?.view.focus ?? false;
  const slot = local?.undo ?? null;
  const problem = ui.problem && ui.problem.scope !== "capture" ? ui.problem : null;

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

  useEffect(() => {
    const refresh = () => { if (document.visibilityState === "visible") void loadStride(true); };
    document.addEventListener("visibilitychange", refresh);
    window.addEventListener("online", refresh);
    const tick = window.setInterval(refresh, 60_000);
    return () => {
      document.removeEventListener("visibilitychange", refresh);
      window.removeEventListener("online", refresh);
      window.clearInterval(tick);
    };
  }, []);

  return (
    <div className={`stride-root${focus ? " st-focus" : ""}`}>
      <a className="st-skip" href="#st-main">Skip to content</a>
      <div className="st-bar">
      <header className="st-header">
        <Link href="/stride/today" className="st-brand" aria-label="STRIDE, Today">
          <Mark />
          <span className="st-word">STRIDE</span>
        </Link>
        <div className="st-header-tools">
          <span className="st-mono st-team">{meta ? `Demo · ${state?.team_name ?? ""}` : "Demo"}</span>
          <RoutinesPalette />
          <button type="button" id="st-focus-btn" className="st-text-btn" aria-pressed={focus} disabled={!local} onClick={() => void strideActions.setFocus(!focus)}>
            {focus ? "Exit focus" : "Focus"}
          </button>
          <button type="button" id="st-capture-btn" className="st-capture" onClick={() => strideActions.openCapture()} aria-keyshortcuts="C">
            + Capture
          </button>
        </div>
      </header>
      </div>
      {!focus && (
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
        {!problem && (ui.notice || slot) && (
          <>
            <span>{ui.notice ?? slot?.label}</span>
            {slot && <button type="button" id="st-undo-btn" className="st-link-btn" disabled={ui.pending} onClick={() => void strideActions.undo()}>Undo</button>}
            {ui.notice && <button type="button" className="st-link-btn" onClick={() => strideActions.dismissNotice()}>Dismiss</button>}
          </>
        )}
      </div>
      {problem && (
        <div className="st-notice st-problem" role="alert">
          <span className="st-warn">{problem.message}</span>{" "}
          {problem.retry && <button type="button" className="st-link-btn" onClick={() => problem.retry?.()}>Retry</button>}
          <button type="button" className="st-link-btn" onClick={() => strideActions.dismissNotice()}>Dismiss</button>
        </div>
      )}
      <StateBanners />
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

