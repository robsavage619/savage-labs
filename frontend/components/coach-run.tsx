"use client";

import { useEffect, useRef } from "react";
import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "@/lib/api";

/** Start the host's coach job from the phone and show what it reported. */
export function CoachRun() {
  const qc = useQueryClient();
  const q = useQuery({
    queryKey: ["coach-job"],
    queryFn: api.coachStatus,
    refetchInterval: (query) => (query.state.data?.running ? 5000 : false),
  });
  const start = useMutation({ mutationFn: api.coachRun, onSettled: () => qc.invalidateQueries({ queryKey: ["coach-job"] }) });
  const running = q.data?.running ?? false;
  const was = useRef(false);
  useEffect(() => {
    if (was.current && !running) qc.invalidateQueries();
    was.current = running;
  }, [running, qc]);

  const s = q.data;
  const last = s?.last_run;
  const owed = s && [s.grade_due && "a session grade", s.plan_due && "today's plan"].filter(Boolean).join(" and ");
  return (
    <section className="wk-card">
      <p className="wk-label">Coach job</p>
      <p className="wk-rpe">{!s ? "Checking…" : owed ? `Owes ${owed}.` : `Nothing owed: ${s.plan_hold}.`}</p>
      <div style={{ display: "flex", flexWrap: "wrap", gap: 8, margin: "8px 0" }}>
        <button type="button" className="td-chip clear" disabled={!s?.available || running || start.isPending} onClick={() => start.mutate()}>
          {running ? "Running… a few minutes" : "Run coach now"}
        </button>
        <Link href="/hr-test" className="td-chip">
          Heart-rate test
        </Link>
      </div>
      {s && !s.available && <p className="wk-rpe">The coach only runs on the iMac.</p>}
      {(start.isError || q.isError) && <p className="wk-rpe">{((start.error ?? q.error) as Error).message}</p>}
      {last && !running && (
        <p className="wk-rpe" style={{ whiteSpace: "pre-wrap" }}>
          Last run {last.started}
          {last.exit_code === 0 ? "" : last.exit_code === null ? " · did not finish" : ` · failed (exit ${last.exit_code})`}
          {last.reply ? `\n${last.reply}` : ""}
        </p>
      )}
    </section>
  );
}
