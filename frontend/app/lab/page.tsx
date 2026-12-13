"use client";

import { useSyncExternalStore } from "react";
import { ClinicalResearchPanel } from "@/components/clinical-research-panel";
import { EngineReportCard } from "@/components/engine-report-card";
import { EngineStatusPanel } from "@/components/engine-status-panel";
import { ScreenViews } from "@/components/insight-cards";
import { GuideProvider, Panel, Section } from "@/components/kit";
import { CoachQuestions } from "@/components/coach-questions";
import { BeliefLenses, Coverage, LaneBoard, ForecastDesk, Masthead, Misses, Pipeline, Threads } from "@/components/lab-floor";
import { EffectForest, HrvDrivers, PriorsShelf, ScorecardBullets, TrialProgress } from "@/components/lab-charts";
import { CoverageAudit } from "@/components/lab-coverage";
import { ShadowCompare } from "@/components/lab-shadow";
import { LabScenarios } from "@/components/lab-scenarios";
import { LabTwin } from "@/components/lab-twin";
import { LabDirector } from "@/components/lab-director";
import { LabHistory } from "@/components/lab-history";
import { LabHealthspan } from "@/components/lab-healthspan";
import { LabPickleball } from "@/components/lab-pickleball";
import { LabMeasure } from "@/components/lab-measure";
import { LabGraph } from "@/components/lab-graph";
import { LabConference } from "@/components/lab-conference";
import { LabJournal } from "@/components/lab-journal";
import { LabProfile } from "@/components/lab-profile";
import { LabExperiments } from "@/components/lab-experiments";
import { BehaviorImpactPanel, StressPanel } from "@/components/stress-panel";
import { SubjectDossier } from "@/components/subject-dossier";
import { SurfaceShell } from "@/components/surface-shell";
import { TeamRoom } from "@/components/team-board";
import { BeliefsExplain, CoverageExplain, ExplainButton, ForecastExplain, MissesExplain, NotebookExplain, PipelineExplain, TeamExplain, useExplain } from "@/components/lab-explain";

// Sections that live on the Trials & instruments tab: a deep link to any of
// them (from the command palette) opens that tab.
const INSTRUMENT_IDS = new Set(["instruments", "trial-progress", "effects", "priors", "engine-bullets", "hrv-drivers", "trials", "signals", "autonomic", "engine", "subject", "coverage-audit", "history", "director", "healthspan-review", "pickleball-lab", "measure", "evidence-graph", "conference", "journal"]);

const subscribeHash = (cb: () => void) => {
  window.addEventListener("hashchange", cb);
  return () => window.removeEventListener("hashchange", cb);
};
const readHash = () => window.location.hash.slice(1);

/**
 * LAB: the research team's workspace.
 *
 * The research floor leads: the team's forecast of your next morning, what
 * it believes as probability curves, the questions moving through blind
 * review, the agents' own exchanges, where the forecast is wrong, and what
 * data the team can see. The n-of-1 trials, the standing research program and
 * the engine detail sit on the Trials & instruments tab.
 */
export default function LabPage() {
  const hash = useSyncExternalStore(subscribeHash, readHash, () => "");
  const tab = hash === "profile" ? "profile" : hash === "scenarios" ? "scenarios" : INSTRUMENT_IDS.has(hash) ? "instruments" : "floor";

  return (
    <SurfaceShell>
      <GuideProvider>
        <div className="lf-page">
          <nav className="lf-tabs" aria-label="Lab views">
            <a href="#floor" className={tab === "floor" ? "on" : ""} aria-current={tab === "floor" ? "page" : undefined}>
              Research floor
            </a>
            <a href="#instruments" className={tab === "instruments" ? "on" : ""} aria-current={tab === "instruments" ? "page" : undefined}>
              Trials &amp; instruments
            </a>
            <a href="#profile" className={tab === "profile" ? "on" : ""} aria-current={tab === "profile" ? "page" : undefined}>
              What the lab knows
            </a>
            <a href="#scenarios" className={tab === "scenarios" ? "on" : ""} aria-current={tab === "scenarios" ? "page" : undefined}>
              Scenarios
            </a>
          </nav>
          {tab === "floor" ? (
            <>
              <Masthead />
              <Block id="lanes" n="00" kicker="Studies on you" title="What is running, at every cadence" lede="One live study per lane: a day, a lift session, a month. Approved studies wait for their lane.">
                <LaneBoard />
              </Block>
              <Block id="team" explain={<TeamExplain />} n="01" kicker="The researchers" title="Who is studying you, and what they're chasing" lede="Four specialists with their own interests, each keeping an agenda of open leads it updates every fourth day.">
                <TeamRoom />
              </Block>
              <Block id="forecast" explain={<ForecastExplain />} n="02" kicker="Forecast desk" title="Can the team predict you?">
                <ForecastDesk />
                <ShadowCompare />
              </Block>
              <Block id="beliefs" explain={<BeliefsExplain />} n="03" kicker="Belief ledger" title="What the team believes about you">
                <BeliefLenses />
              </Block>
              <Block id="questions" explain={<PipelineExplain />} n="04" kicker="Pipeline" title="Questions in flight">
                <Pipeline />
                <CoachQuestions />
              </Block>
              <Block id="notebook" explain={<NotebookExplain />} n="05" kicker="Notebook" title="The team's conversation" lede="Proposals, blind reviews, explorations and results, as the agents wrote them.">
                <Threads />
              </Block>
              <Block id="misses" explain={<MissesExplain />} n="06" kicker="Misses" title="Where the lab is still wrong" lede="Patterns in the forecast's errors that no belief explains yet: the specialists' shared agenda.">
                <Misses />
              </Block>
              <Block id="coverage" explain={<CoverageExplain />} n="07" kicker="Data" title="What the team can see">
                <Coverage />
              </Block>
              <Block id="views" n="08" kicker="Use" title="Which screens you open" lede="Opens per surface over the last 30 days. One that never gets opened is a candidate to delete.">
                <ScreenViews />
              </Block>
            </>
          ) : tab === "profile" ? (
            <LabProfile />
          ) : tab === "scenarios" ? (
            <>
              <LabScenarios />
              <div className="mt-4">
                <LabTwin />
              </div>
            </>
          ) : (
            <div className="k-page">
            <Section n="01" title="The trials">
              <Panel
                id="trial-progress"
                span={4}
                title="How close is each trial to a real answer?"
                question="Days in each condition against the days needed to detect the effect it was set up to find."
                guide={{
                  what: "For each running trial, the qualifying days in conditions A and B against a power estimate: how many days it takes to see the hypothesised effect 80% of the time.",
                  read: "Cyan bars have enough days; pink still need more. The estimate uses the outcome's own day-to-day spread and how much one day resembles the next. Observational trials classify days after the fact; randomized ones assign them up front, which is stronger evidence.",
                  why: "A trial scored before it has enough days can only miss. This says which trials can answer, when, and the smallest effect each can see today.",
                  ctx: "Next-morning HRV is noisy, so small HRV effects take many months of days. That's the true cost of the question, not a fault in the trial.",
                }}
              >
                <TrialProgress />
              </Panel>
              <Panel
                id="effects"
                span={4}
                title="What the trials found so far"
                question="Each scored effect with its 95% range."
                guide={{
                  what: "The difference between conditions B and A on each trial's outcome, with its 95% confidence interval.",
                  read: "The diamond is the best estimate; the bar is the 95% range. Grey crosses zero. Pink is a clear effect in the opposite direction to the hypothesis.",
                  why: "An average difference on its own overstates what you know. The range shows how sure to be.",
                  ctx: "Observational findings against the hypothesis usually mean the arrow points the other way (you play more when you already feel good), not that you should do more of the thing.",
                }}
              >
                <EffectForest />
              </Panel>
            </Section>

            <Section n="02" title="What's proven">
              <Panel
                id="priors"
                span={2}
                title="What's been proven and is in use"
                question="Confirmed findings the engine acts on, and the trial closest to joining them."
                guide={{
                  what: "Priors: effects a randomized trial confirmed, which the planner now applies to your prescriptions.",
                  read: "An empty shelf means nothing has confirmed yet, so the engine still runs on population rules here.",
                  why: "This is where the app stops treating you as average.",
                }}
              >
                <PriorsShelf />
              </Panel>
              <Panel
                id="engine-bullets"
                span={2}
                title="Is the engine any good?"
                question="How the planner has performed against what you actually did."
                guide={{
                  what: "Whether you did what it prescribed, whether its loads were right, and whether its calls beat chance.",
                  read: "Longer bars are better on the percentage measures. Green is on track, amber needs review.",
                  why: "Trust the plan only as much as it has earned.",
                }}
              >
                <ScorecardBullets />
              </Panel>
            </Section>

            <Section n="03" title="Habits">
              <Panel
                id="hrv-drivers"
                span={4}
                title="What moves your HRV"
                question="Average HRV on days you answered yes to a WHOOP journal question, minus days you answered no."
                explore="hrv"
                guide={{
                  what: "For each journal question, average HRV on yes days minus no days.",
                  read: "Bars right of centre mean higher HRV on yes days, left mean lower. The thin line is the 95% range; grey means it crosses zero. A question needs 10 yes and 10 no days before it is drawn.",
                  why: "It points at habits worth testing as a trial.",
                  ctx: "These are links, not causes, and the journal stopped on 8 May.",
                }}
              >
                <HrvDrivers />
              </Panel>
            </Section>

            <Section n="04" title="Run the trials">
              <Panel id="trials" span={4} title="Active trials" question="Log today's condition, score a trial, or score them all." bare>
                <LabExperiments />
              </Panel>
            </Section>

            <Section n="05" title="Research and the engine">
              <Panel id="signals" span={4} title="Clinical research signals" question="Published markers computed on your own numbers." bare>
                <ClinicalResearchPanel />
              </Panel>
              <Panel id="autonomic" span={4} title="Autonomic load" question="Stress and what WHOOP links it to." bare>
                <StressPanel />
                <BehaviorImpactPanel />
              </Panel>
              <Panel id="engine" span={4} title="Engine self-assessment" question="What the engine has fitted to you and how accurate it has been." bare>
                <EngineStatusPanel />
                <EngineReportCard />
              </Panel>
              <Panel id="subject" span={4} title="Subject dossier" question="How long the system has watched and how much is tuned to you." bare>
                <SubjectDossier />
              </Panel>
            </Section>

            <Section n="06" title="Data audit">
              <Panel id="coverage-audit" span={4} title="What the data can support" question="Which logged sessions count, which don't, and why." bare>
                <CoverageAudit />
              </Panel>
              <Panel id="history" span={4} title="Biological time travel" question="How does one period compare with another, and where is the data thin?" bare>
                <LabHistory />
              </Panel>
              <Panel id="director" span={4} title="Research Director" question="What could the lab ask next, and what stops it." bare>
                <LabDirector />
              </Panel>
              <Panel id="healthspan-review" span={4} title="Healthspan observatory" question="What is measured, from which source, and what is due for a retest?" bare>
                <LabHealthspan />
              </Panel>
              <Panel id="pickleball-lab" span={4} title="Pickleball lab" question="What does court load look like, and what can the data not yet say?" bare>
                <LabPickleball />
              </Panel>
              <Panel id="measure" span={4} title="Adaptive measurement" question="Is one optional pre-lift question feasible to answer?" bare>
                <LabMeasure />
              </Panel>
              <Panel id="evidence-graph" span={4} title="Evidence graph" question="What does each reviewed finding link, how strong is it, and what challenges it?" bare>
                <LabGraph />
              </Panel>
              <Panel id="conference" span={4} title="Weekly conference" question="What did the lab actually do this week, and where is each statement from?" bare>
                <LabConference />
              </Panel>
              <Panel id="journal" span={4} title="Scientific journal" question="What did the lab learn this quarter, in a form I can print and keep?" bare>
                <LabJournal />
              </Panel>
            </Section>
            </div>
          )}
        </div>
      </GuideProvider>
    </SurfaceShell>
  );
}

function Block({ id, n, kicker, title, lede, explain, children }: { id: string; n: string; kicker: string; title: string; lede?: string; explain?: React.ReactNode; children: React.ReactNode }) {
  const [open, toggle] = useExplain();
  return (
    <section id={id} className="lf-block scroll-mt-24">
      <header className="lf-bhead">
        <span className="lf-n">{n}</span>
        <div>
          <span className="lf-kicker">{kicker}</span>
          <h2>{title}</h2>
          {lede && <p>{lede}</p>}
        </div>
        {explain && <ExplainButton open={open} onClick={toggle} />}
      </header>
      {children}
      {explain && open && explain}
    </section>
  );
}
