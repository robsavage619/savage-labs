"use client";

import { SCENARIOS } from "@/lib/stride-api";
import { loadStride, strideActions, useStrideLocal } from "./store";

/** Degraded states in plain words: failed load, saved-copy mode, failing sources, AI fallback. */
export function StateBanners() {
  const ui = useStrideLocal();
  const rec = ui.server?.recovery;
  const when = ui.offline?.since ? new Date(ui.offline.since).toLocaleString("en-US", { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" }) : null;

  return (
    <div className="st-banners">
      {ui.loadError && !ui.server && (
        <div className="st-banner" role="alert">
          <p className="st-warn">STRIDE could not open: {ui.loadReason ?? "the local service did not answer."} Nothing was changed.</p>
          <button type="button" className="st-ghost" onClick={() => void loadStride(true)}>Retry</button>
        </div>
      )}
      {ui.offline && (
        <div className="st-banner" role="status">
          <p className="st-warn">
            Offline: showing the last saved view{when ? ` from ${when}` : ""}. {ui.offline.reason} Changes cannot be saved until the local service answers.
          </p>
          <button type="button" className="st-ghost" onClick={() => void loadStride(true)}>Retry</button>
        </div>
      )}
      {rec?.scenario && (
        <div className="st-banner" role="status">
          <p className="k-eyebrow">Sample condition: {rec.scenario_label ?? SCENARIOS[rec.scenario]}. This is a synthetic failure, not a real one.</p>
          <button type="button" className="st-link-btn" onClick={() => void strideActions.setScenario(null)}>Clear</button>
        </div>
      )}
      {rec && rec.banners.length > 0 && (() => {
        const list = (
          <ul className="st-banner-list" aria-label="Source and coverage warnings">
            {rec.banners.map((b, i) => (
              <li key={`${b.kind}-${b.source ?? i}`} className="st-banner">
                <p className="st-warn">{b.text}</p>
                {b.action && (
                  <span className="st-banner-act">
                    <button type="button" className="st-ghost" disabled aria-describedby={`st-why-${i}`}>{b.action.label}</button>
                    <span id={`st-why-${i}`} className="k-eyebrow">{b.action.why}</span>
                  </span>
                )}
              </li>
            ))}
          </ul>
        );
        return rec.banners.length < 3 ? list : (
          <details className="st-ai st-banner-group">
            <summary className="st-warn">{rec.banners.length} warnings: {rec.banners.filter((b) => b.kind === "source").length} sources need attention</summary>
            {list}
          </details>
        );
      })()}
      {rec && (
        <details className="st-ai">
          <summary className="k-eyebrow">AI summaries: unavailable</summary>
          <p className="k-panel-q">{rec.ai.label}</p>
        </details>
      )}
    </div>
  );
}
