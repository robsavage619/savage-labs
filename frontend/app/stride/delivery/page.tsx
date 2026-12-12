"use client";

import { RoutineButton } from "../_components/routines-palette";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { useStrideDelivery, type Delivery, type DeliveryIssue } from "@/lib/stride-api";
import { useToday } from "../_components/use-today";

const GROUPS: { id: string; title: string; statuses: string[] }[] = [
  { id: "blocked", title: "Blocked", statuses: ["blocked"] },
  { id: "review", title: "Awaiting review", statuses: ["review"] },
  { id: "in_progress", title: "In progress", statuses: ["in_progress"] },
  { id: "todo", title: "Not started or unmapped", statuses: ["todo", "unknown"] },
  { id: "done", title: "Done", statuses: ["done"] },
];
const MEASURES: Record<string, { label: string; status?: string; prs?: "open" | "waiting" }> = {
  tickets_done: { label: "Tickets done", status: "done" },
  tickets_blocked: { label: "Blocked tickets", status: "blocked" },
  prs_in_review: { label: "PRs in review", prs: "open" },
  oldest_review_wait: { label: "Oldest first review wait", prs: "waiting" },
};

function DeliveryBody() {
  const params = useSearchParams();
  const router = useRouter();
  const path = usePathname();
  const { local } = useToday();
  const { data, isError } = useStrideDelivery(local?.revision ?? -1);

  const href = (patch: Record<string, string | null>) => {
    const p = new URLSearchParams(params.toString());
    for (const [k, v] of Object.entries(patch)) {
      if (v === null) p.delete(k);
      else p.set(k, v);
    }
    const s = p.toString();
    return s ? `${path}?${s}` : path;
  };
  const setParam = (k: string, v: string) => router.replace(href({ [k]: v || null }), { scroll: false });

  if (isError) return <p className="st-err" role="alert">Could not load the sample delivery data.</p>;
  if (!data) return <p className="k-panel-q" role="status">Loading sample data…</p>;
  const d: Delivery = data.delivery;
  const measure = MEASURES[params.get("measure") ?? ""];
  const status = params.get("status") ?? measure?.status ?? "";
  const project = params.get("project") ?? "";
  const owner = params.get("owner") ?? "";
  const reviewer = params.get("reviewer") ?? "";
  const prRef = params.get("pr");
  const issueKey = params.get("issue");

  const prByRef = new Map(d.prs.map((p) => [p.ref, p]));
  const prOk = (ref: string) => {
    const p = prByRef.get(ref);
    if (!p) return false;
    if (reviewer && !p.reviewers.includes(reviewer)) return false;
    if (measure?.prs === "open" && p.state !== "open") return false;
    if (measure?.prs === "waiting" && !(p.state === "open" && !p.reviewed)) return false;
    return true;
  };
  const issueOk = (i: DeliveryIssue) =>
    (!status || i.status === status) && (!project || i.project === project) && (!owner || i.owner === owner) &&
    (!reviewer || i.pr_refs.some(prOk)) && (!measure?.prs || i.pr_refs.some(prOk));
  const issues = d.issues.filter(issueOk);
  const prs = d.prs.filter((p) => prOk(p.ref) && (!project || !p.issue_key || p.issue_key.startsWith(`${project}-`)));
  const filtered = !!(status || project || owner || reviewer || measure);
  const sel = (id: string, label: string, value: string, opts: string[]) => (
    <label>
      {label}
      <select id={id} value={value} onChange={(e) => setParam(id, e.target.value)}>
        <option value="">All</option>
        {opts.map((o) => <option key={o} value={o}>{o}</option>)}
      </select>
    </label>
  );

  return (
    <>
      <div className="st-titlerow"><h1 className="k-question">Delivery</h1><RoutineButton id="unblock" label="Needs me" /><RoutineButton id="retro" label="Retrospective" /></div>
      <p className="k-panel-q">
        {d.sprint ? `${d.sprint.name} · Day ${d.sprint.day} of ${d.sprint.total_days}` : "No sprint selected"}
        {d.sprint?.goal ? ` · Goal: ${d.sprint.goal}` : ""}
      </p>
      <p className="k-eyebrow">{d.scope_note}</p>

      <form className="st-filters" aria-label="Delivery filters" onSubmit={(e) => e.preventDefault()}>
        {sel("project", "Project", project, d.projects)}
        {sel("status", "Status", status, ["blocked", "review", "in_progress", "todo", "done"])}
        {sel("owner", "Owner", owner, d.owners)}
        {sel("reviewer", "Reviewer", reviewer, d.reviewers)}
      </form>
      {filtered && (
        <p className="st-row" style={{ marginTop: 8 }}>
          {measure && <span className="st-chip" aria-current="true">From Today: {measure.label}</span>}
          <Link className="st-link st-link-row" scroll={false} href={path}>Clear filters</Link>
          <button type="button" className="st-link-btn" onClick={() => router.back()}>Back</button>
        </p>
      )}
      <p className="k-eyebrow" role="status">{issues.length} of {d.issues.length} tickets · {prs.length} of {d.prs.length} PRs</p>

      {!measure?.prs || issues.length ? GROUPS.map((g) => {
        const rows = issues.filter((i) => g.statuses.includes(i.status));
        if (!rows.length) return null;
        return (
          <section key={g.id} className="st-block" aria-labelledby={`g-${g.id}`}>
            <div className="st-section-head"><h2 id={`g-${g.id}`} className="k-panel-title">{g.title}</h2><span className="k-eyebrow">{rows.length}</span></div>
            <ul className="st-list">
              {rows.map((i) => (
                <li key={i.key} id={i.key} className={i.key === issueKey ? "k-panel hl" : undefined}>
                  <details open={i.key === issueKey}>
                    <summary><span className="k-eyebrow">{i.key}</span> {i.title}<span className="k-panel-q"> · {i.owner ?? "unassigned"}</span></summary>
                    <p className="k-panel-q">
                      Status: {i.status.replace("_", " ")} · Time in state: not tracked in the sample
                      {i.blocked_reason_key ? ` · Blocked on ${i.blocked_reason_key}` : ""}
                    </p>
                    <p className="st-row">
                      {i.pr_refs.length === 0 && <span className="k-panel-q">No linked PR</span>}
                      {i.pr_refs.map((r) => (
                        <Link key={r} scroll={false} className="st-link st-link-row" href={href({ pr: r, issue: null })}>
                          PR #{prByRef.get(r)?.number} · {prByRef.get(r)?.label}
                        </Link>
                      ))}
                    </p>
                  </details>
                </li>
              ))}
            </ul>
          </section>
        );
      }) : null}

      <section className="st-block" aria-labelledby="st-prs">
        <div className="st-section-head"><h2 id="st-prs" className="k-panel-title">Pull requests</h2><span className="k-eyebrow">{prs.length}</span></div>
        {prs.length === 0 && <p className="k-panel-q">None match these filters.</p>}
        <ul className="st-list">
          {prs.map((p) => (
            <li key={p.ref} id={p.ref} className={p.ref === prRef ? "k-panel hl" : undefined}>
              <p><span className="k-eyebrow">#{p.number}</span> {p.title} <span className="k-panel-q">· {p.author ?? "unknown author"}</span></p>
              <p className="k-panel-q">
                {p.label}{p.wait_hours !== null && p.label !== "In review" ? ` · waiting ${p.wait_hours}h` : ""}
                {p.reviewers.length ? ` · reviewer requested: ${p.reviewers.join(", ")}` : " · no reviewer requested"}
                {p.on_today ? " · on Today" : " · not on Today"}
              </p>
              {p.ref === prRef && (
                <p className="st-row">
                  <span className="k-panel-q">{p.reason}</span>
                  {p.issue_key && <Link className="st-link st-link-row" scroll={false} href={href({ issue: p.issue_key, pr: null })}>Back to {p.issue_key}</Link>}
                  <button type="button" className="st-link-btn" onClick={() => router.back()}>Back</button>
                </p>
              )}
              {p.ref !== prRef && p.issue_key && <Link className="st-link st-link-row" scroll={false} href={href({ issue: p.issue_key, pr: null })}>Ticket {p.issue_key}</Link>}
            </li>
          ))}
        </ul>
        {d.unlinked_pr_refs.length === 0 && <p className="k-eyebrow">Unlinked PRs: none</p>}
      </section>
    </>
  );
}

export default function DeliveryPage() {
  return <Suspense fallback={<p className="k-panel-q">Loading…</p>}><DeliveryBody /></Suspense>;
}
