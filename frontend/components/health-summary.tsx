"use client";

import { useMemo, useSyncExternalStore } from "react";
import { useQuery, useQueryClient, type Query, type QueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";

/**
 * What the shell can honestly say about its data.
 *
 * Three separate facts, never merged into one green light:
 *  - connection: did requests reach the API at all (network failure vs an HTTP status),
 *  - critical reads: today's state, workout and prescription,
 *  - per-source freshness: every feed judged on its own cadence, so one recent sync
 *    cannot hide another source that is overdue or failing.
 */

/** Reads that decide whether today's workout can be trusted. */
export const CRITICAL: Record<string, string> = {
  "daily-state": "today's state",
  "workout-next": "today's workout",
  prescription: "this week's prescription",
};

// Read-only re-fetchers for the critical keys. regen=false is a plain read; generation,
// sync, send and delete are never reachable from Retry.
const READS: Record<string, () => Promise<unknown>> = {
  "daily-state": () => api.dailyState(),
  "workout-next": () => api.workoutNext(false),
  prescription: () => api.prescription(),
};

/** Plain names for query keys, so the summary never shows raw cache keys. */
const PLAIN: Record<string, string> = {
  "noise-floor": "personal noise floor",
  "hrv-trend": "HRV trend",
  "recovery-trend": "recovery trend",
  "sleep-trend": "sleep trend",
  "load-curve": "training load curve",
  "daily-report": "morning report",
  "measurements-due": "measurements due",
  "pain-due": "pain check",
  "checkin-today": "today's check-in",
  "journal-today": "today's journal",
  "midday-session": "midday session",
  "coach-job": "coach run status",
  progression: "lift progression",
  "oauth-status": "sync status",
  freshness: "source freshness",
};
export const plainName = (k: string): string => CRITICAL[k] ?? PLAIN[k] ?? (k.startsWith("research-") ? `Lab ${k.slice(9).replace(/-/g, " ")}` : k.replace(/-/g, " "));

export interface ErrorGroup {
  path: string;
  count: number;
  statuses: string[];
  critical: boolean;
  keys: string[];
}

export type Level = "checking" | "unknown" | "live" | "stale" | "degraded" | "offline";

export interface SourceRow {
  key: string;
  label: string;
  state: "fresh" | "overdue" | "failing" | "unknown";
  detail: string;
}

export interface Health {
  level: Level;
  label: string;
  detail: string;
  sources: SourceRow[];
  groups: ErrorGroup[];
  criticalFailed: boolean;
  optionalFailed: boolean;
  lastGoodAt: number | null;
}

const HTTP = /^(\d{3}) (\/[^\s?]*)/;
const isErr = (q: Query) => q.state.status === "error";
const key0 = (q: Query) => String(q.queryKey[0]);

function parse(q: Query): { path: string; status: string } {
  const msg = q.state.error instanceof Error ? q.state.error.message : "";
  const m = HTTP.exec(msg);
  // No HTTP status means the request never completed: a network failure, not a server answer.
  return m ? { path: m[2], status: m[1] } : { path: `query:${key0(q)}`, status: "network" };
}

/** Failed queries folded to one row per endpoint, so ten 502s from one route read as one problem. */
export function groupErrors(queries: Query[]): ErrorGroup[] {
  const by = new Map<string, ErrorGroup>();
  for (const q of queries.filter(isErr)) {
    const { path, status } = parse(q);
    const g = by.get(path) ?? { path, count: 0, statuses: [], critical: false, keys: [] };
    g.count += 1;
    if (!g.statuses.includes(status)) g.statuses.push(status);
    g.critical ||= key0(q) in CRITICAL;
    if (!g.keys.includes(key0(q))) g.keys.push(key0(q));
    by.set(path, g);
  }
  return [...by.values()].sort((a, b) => Number(b.critical) - Number(a.critical) || b.count - a.count || a.path.localeCompare(b.path));
}

const hours = (h: number) => (h < 48 ? `${Math.round(h)}h` : `${Math.round(h / 24)}d`);

function useFailureKey(qc: QueryClient): string {
  const cache = qc.getQueryCache();
  return useSyncExternalStore(
    (notify) => cache.subscribe(notify),
    () => cache.findAll({ predicate: isErr }).map((q) => `${q.queryHash}:${q.state.errorUpdatedAt}`).sort().join("|"),
    () => "",
  );
}

/** Truth about connection, critical reads and each source. Reads only; nothing here fetches new data except the two status endpoints. */
export function useHealth(): Health {
  const qc = useQueryClient();
  const failureKey = useFailureKey(qc);
  const oauth = useQuery({ queryKey: ["oauth-status"], queryFn: api.oauthStatus, refetchInterval: 60_000 });
  const fresh = useQuery({ queryKey: ["freshness"], queryFn: api.freshness, refetchInterval: 5 * 60_000 });

  return useMemo(() => {
    const cache = qc.getQueryCache();
    const failed = cache.findAll({ predicate: isErr });
    const groups = groupErrors(failed);
    const criticalFailed = groups.some((g) => g.critical);
    const optionalFailed = groups.some((g) => !g.critical);
    const offline = groups.some((g) => g.statuses.includes("network"));
    const lastGoodAt = Math.max(0, ...Object.keys(CRITICAL).map((k) => cache.find({ queryKey: [k] })?.state.dataUpdatedAt ?? 0)) || null;

    const sources = new Map<string, SourceRow>();
    for (const f of fresh.data ?? []) {
      const state =
        f.state === "ok" ? "fresh" : f.state === "stale" ? "overdue" : f.state === "paused" || f.state === "failing" ? "failing" : "unknown";
      const detail =
        state === "fresh"
          ? "on time"
          : f.reason ?? (f.age_h != null ? `nothing for ${hours(f.age_h)}, expected every ${hours(f.stale_after_h)}` : "no sync recorded");
      sources.set(f.key, { key: f.key, label: f.label, state, detail });
    }
    for (const o of oauth.data ?? []) {
      const row = sources.get(o.source);
      const bad = o.needs_reauth || o.last_error;
      if (bad) {
        sources.set(o.source, {
          key: o.source,
          label: row?.label ?? o.source.toUpperCase(),
          state: "failing",
          detail: o.needs_reauth ? "sign-in needed" : "recent syncs are failing",
        });
      } else if (!row) {
        const t = Date.parse(o.last_sync_at);
        sources.set(o.source, {
          key: o.source,
          label: o.source.toUpperCase(),
          state: Number.isNaN(t) ? "unknown" : "fresh",
          detail: Number.isNaN(t) ? "no valid sync time" : "synced",
        });
      }
    }
    const rows = [...sources.values()].sort((a, b) => a.key.localeCompare(b.key));
    const worst = rows.filter((r) => r.state === "failing" || r.state === "overdue");
    const hasValidTime = (fresh.data ?? []).some((f) => f.last_at && !Number.isNaN(Date.parse(f.last_at))) || (oauth.data ?? []).some((o) => !Number.isNaN(Date.parse(o.last_sync_at)));
    const checking = (oauth.isPending && !oauth.data) || (fresh.isPending && !fresh.data);

    let level: Level;
    let label: string;
    let detail: string;
    if (offline) {
      [level, label, detail] = ["offline", "offline", "The API did not answer."];
    } else if (criticalFailed) {
      [level, label, detail] = ["degraded", "can't verify", "Today's workout could not be verified."];
    } else if (checking) {
      [level, label, detail] = ["checking", "checking", "Waiting for sync times."];
    } else if (!hasValidTime) {
      [level, label, detail] = ["unknown", "freshness unknown", "No valid sync time came back."];
    } else if (worst.length) {
      [level, label, detail] = ["stale", "stale", worst.map((r) => `${r.label}: ${r.detail}`).join("; ")];
    } else if (oauth.isError || fresh.isError) {
      [level, label, detail] = ["unknown", "freshness unknown", "A sync status request failed."];
    } else {
      [level, label, detail] = ["live", "live", "Every source is on time."];
    }
    return { level, label, detail, sources: rows, groups, criticalFailed, optionalFailed, lastGoodAt, };
    // failureKey changes whenever a query fails or recovers, which is when this must recompute.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [qc, failureKey, oauth.data, oauth.isError, oauth.isPending, fresh.data, fresh.isError, fresh.isPending]);
}

/** Retry failed reads only. Critical keys use fixed read-only fetchers; nothing mutates or generates. */
export function retryReads(qc: QueryClient, scope: "critical" | "optional"): Promise<unknown> {
  const failed = qc.getQueryCache().findAll({ predicate: (q) => isErr(q) && (key0(q) in CRITICAL) === (scope === "critical") });
  return Promise.allSettled(
    failed.map((q) =>
      READS[key0(q)]
        ? qc.fetchQuery({ queryKey: q.queryKey, queryFn: READS[key0(q)], staleTime: 0 })
        : qc.refetchQueries({ queryKey: q.queryKey, exact: true }),
    ),
  );
}

const box = {
  border: "1px solid var(--hairline-strong)",
  borderRadius: 6,
  background: "var(--card)",
  padding: "12px 16px",
  marginBottom: 16,
} as const;

function Diagnostics({ groups }: { groups: ErrorGroup[] }) {
  const n = groups.reduce((t, g) => t + g.count, 0);
  return (
    <details style={{ marginTop: 8 }}>
      <summary style={{ cursor: "pointer", minHeight: 44, display: "flex", alignItems: "center", color: "var(--text-dim)", fontSize: 12 }}>
        Diagnostics ({n} failed {n === 1 ? "read" : "reads"})
      </summary>
      <table style={{ fontFamily: "var(--font-data)", fontSize: 12, borderCollapse: "collapse", color: "var(--text-dim)" }}>
        <thead>
          <tr>
            <th scope="col" style={{ textAlign: "left", fontWeight: 500, paddingRight: 16 }}>Endpoint</th>
            <th scope="col" style={{ textAlign: "left", fontWeight: 500, paddingRight: 16 }}>Status</th>
            <th scope="col" style={{ textAlign: "left", fontWeight: 500 }}>Reads</th>
          </tr>
        </thead>
        <tbody>
          {groups.map((g) => (
            <tr key={g.path}>
              <th scope="row" style={{ textAlign: "left", fontWeight: 400, paddingRight: 16, wordBreak: "break-all" }}>{g.path}</th>
              <td style={{ paddingRight: 16 }}>{g.statuses.join(", ")}</td>
              <td>{g.count}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </details>
  );
}

const btn = { minHeight: 44, padding: "0 16px", border: "1px solid var(--hairline-strong)", borderRadius: 999, background: "transparent", color: "var(--text-primary)", font: "inherit", fontSize: 12 } as const;

/**
 * One grouped summary for Today. A critical failure says the workout cannot be verified;
 * an optional (Lab) failure leaves the workout usable and is retried on its own.
 */
export function HealthSummary() {
  const qc = useQueryClient();
  const h = useHealth();
  const crit = h.groups.filter((g) => g.critical);
  const opt = h.groups.filter((g) => !g.critical);
  if (!crit.length && !opt.length) return null;
  const last = h.lastGoodAt ? new Date(h.lastGoodAt).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" }) : null;
  const names = [...new Set(opt.flatMap((g) => g.keys.map(plainName)))];
  return (
    <section aria-label="Data status" style={box}>
      {/* Same ring the global button style draws; links and the summary toggle have none of their own. */}
      <style>{`[aria-label="Data status"] a:focus-visible,[aria-label="Data status"] summary:focus-visible{outline:none;box-shadow:0 0 0 2px var(--bg),0 0 0 3px var(--sl-accent);border-radius:999px}`}</style>
      <div role="status" aria-live="polite">
        {crit.length > 0 && (
          <>
            <b style={{ color: "var(--negative)" }}>Can&apos;t verify today&apos;s workout</b>
            <p style={{ margin: "4px 0", color: "var(--text-dim)", fontSize: 13 }}>
              {last ? `Last successful read ${last}.` : "No successful read yet."} Anything shown below is the prior plan, for history only, and not a go-ahead.
            </p>
          </>
        )}
        {opt.length > 0 && (
          <p style={{ margin: "4px 0", color: "var(--text-dim)", fontSize: 13 }}>
            {crit.length === 0 ? <b style={{ color: "var(--neutral)" }}>Some evidence is unavailable. </b> : null}
            The workout does not depend on {names.length > 4 ? `${names.length} optional panels` : names.join(", ")}; {names.length === 1 ? "it is" : "each is"} marked unavailable where it appears.
          </p>
        )}
      </div>
      <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
        {crit.length > 0 && (
          <>
            <button type="button" style={btn} onClick={() => void retryReads(qc, "critical")}>Retry failed reads</button>
            <a href="#session" style={{ ...btn, display: "inline-flex", alignItems: "center" }}>View prior plan (history only)</a>
          </>
        )}
        {opt.length > 0 && (
          <button type="button" style={btn} onClick={() => void retryReads(qc, "optional")}>Retry Lab reads</button>
        )}
      </div>
      <Diagnostics groups={h.groups} />
    </section>
  );
}
