"use client";

import { useEffect, useRef } from "react";
import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "@/lib/api";

function useGenerate() {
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
  return { q, start, running };
}

/** Have the host write a new plan and daily report. */
export function GenerateButton() {
  const { q, start, running } = useGenerate();
  const err = start.error ?? q.error;
  return (
    <>
      <button type="button" className="td-chip clear" disabled={!q.data?.available || running || start.isPending} onClick={() => start.mutate()}>
        {running ? "Generating… about 10 minutes" : "Generate workout + analysis"}
      </button>
      {q.data && !q.data.available && <span className="wk-rpe">Only works on the iMac.</span>}
      {err && <span className="wk-rpe">{(err as Error).message}</span>}
    </>
  );
}

export function CoachRun() {
  const { q, running } = useGenerate();
  const last = q.data?.last_run;
  return (
    <section className="wk-card">
      <p className="wk-label">Coach</p>
      <div style={{ display: "flex", flexWrap: "wrap", gap: 8, margin: "8px 0" }}>
        <GenerateButton />
        <Link href="/hr-test" className="td-chip">
          Heart-rate test
        </Link>
      </div>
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
