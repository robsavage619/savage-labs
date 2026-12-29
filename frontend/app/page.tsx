"use client";

import "./today.css";
import { CheckinCard } from "@/components/checkin-card";
import { HealthSummary } from "@/components/health-summary";
import { CoachRun } from "@/components/coach-run";
import { MiddaySessionCard } from "@/components/midday-session-card";
import { WeeklyReview } from "@/components/weekly-review";
import { SurfaceShell } from "@/components/surface-shell";
import { Block, BodyCheck, SessionSheet, Tape, TheCall, WriteUp } from "@/components/today-brief";
import { MorningLog } from "@/components/morning-log";
import { MeasurementsDue, PainTap } from "@/components/today-nudges";

/**
 * TODAY: should I push, what do I do, and why.
 *
 * A morning brief, read top to bottom once: weigh in and tap, then the call with
 * the evidence beside it, the session as a working sheet, four weeks of mornings on one tape, then
 * how you feel and whether the load can take it. The written report sits last.
 */
export default function TodayPage() {
  return (
    <SurfaceShell>
      <div className="td-page">
        <HealthSummary />
        <MorningLog />
        <TheCall />
        <PainTap />
        <MeasurementsDue />
        <Block id="session" n="02" title="The session" sub="Every lift with where today's load sits on its own history. Click a lift for its full progression.">
          <CoachRun />
          <SessionSheet />
        </Block>
        <Block n="03" title="Four weeks of mornings" sub="Each night's HRV against your normal band, resting HR, WHOOP recovery, sleep, and the training that came before it. Hover or drag across a day to read it.">
          <Tape />
        </Block>
        <Block n="04" title="How you feel, and what the load says" sub="Optional detail on top of the morning log, for the things the wearables can't see. The load ratios are what the gates lock on.">
          <div className="td-lower">
            <div className="td-lower-l">
              <div id="checkin" className="scroll-mt-24">
                <CheckinCard />
              </div>
              <div id="midday" className="scroll-mt-24">
                <MiddaySessionCard />
              </div>
            </div>
            <BodyCheck />
          </div>
        </Block>
        <Block id="review" n="05" title="The week in review" sub="Performance, body composition and conditioning as three separate readings, with at most one proposed change.">
          <WeeklyReview />
        </Block>
        <Block id="report" n="06" title="The write-up" sub="The written read of the morning, when one has been generated.">
          <WriteUp />
        </Block>
      </div>
    </SurfaceShell>
  );
}
