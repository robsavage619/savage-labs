"use client";

import "./gym-view.css";
import { currentLift, loadRead, restHint, ROLE_LABEL, roleOf, type Context, type DecisionLike, type GymLift } from "@/lib/session-labels";

/** Role and context chips for one sheet row. Context reads as a dashed label, never as an arrow. */
export function ExerciseLabels({ name, decision, ctx, prevLbs, nowLbs }: { name: string; decision?: DecisionLike | null; ctx?: Context; prevLbs?: number | null; nowLbs?: number | null }) {
  const role = roleOf(name, decision);
  const read = loadRead(prevLbs, nowLbs, ctx);
  if (!role && read.kind !== "context") return null;
  return (
    <span className="gv-chips">
      {role && <span className={`xl role-${role}`}>{ROLE_LABEL[role]}</span>}
      {read.kind === "context" && <span className="xl ctx" title="The baseline changed, so there is no up or down against the old number.">{read.label}</span>}
    </span>
  );
}

/** Large-number gym view. Read-only: Hevy owns set logging, so `done` is whatever the sync has seen. */
export function GymView({ lifts, done = {}, decision, context = {}, prevLbs = {}, minutes }: {
  lifts: GymLift[];
  done?: Record<string, number>;
  decision?: DecisionLike | null;
  context?: Record<string, Context>;
  prevLbs?: Record<string, number | null>;
  minutes?: number | null;
}) {
  const cur = currentLift(lifts, done);
  if (!cur) return <section className="gv" aria-label="Gym view"><p className="gv-empty">{lifts.length ? "Every prescribed set is logged. Nothing left today." : "No session is planned today."}</p></section>;
  const { lift: l, setNumber, setsLeft, remainingLifts, index } = cur;
  const perHand = /dumbbell/i.test(l.name);
  return (
    <section className="gv" aria-label="Gym view">
      <div className="gv-top">
        <span>Lift {index + 1} of {lifts.length}</span>
        <span>{minutes ? `~${minutes} min session` : "Session"}</span>
      </div>
      <h3 className="gv-name">{l.name}</h3>
      <ExerciseLabels name={l.name} decision={decision} ctx={context[l.name]} prevLbs={prevLbs[l.name]} nowLbs={l.weight_lbs} />
      <p className="gv-big" aria-label={`${l.weight_lbs ? `${l.weight_lbs} pounds` : "work up"}, ${l.reps} reps, RPE ${l.rpe_target}`}>
        {l.weight_lbs ? <><b>{l.weight_lbs}</b><span>{perHand ? "lb / hand" : "lb"}</span></> : <><b>Work up</b></>}
        <i>×</i>
        <b>{l.reps}</b>
        <span className="gv-rpe">@ RPE {l.rpe_target}</span>
      </p>
      <div className="gv-pips" role="img" aria-label={`Set ${setNumber} of ${l.sets}`}>
        {Array.from({ length: l.sets }, (_, i) => <span key={i} className={`gv-pip${i < setNumber - 1 ? " on" : i === setNumber - 1 ? " now" : ""}`} />)}
      </div>
      <div className="gv-facts">
        <div className="gv-fact"><small>Set</small><b>{setNumber} of {l.sets}</b></div>
        <div className="gv-fact"><small>Sets left</small><b>{setsLeft}</b></div>
        <div className="gv-fact"><small>Rest</small><b>{restHint(l.rest_seconds)}</b></div>
        <div className="gv-fact"><small>Lifts after this</small><b>{remainingLifts}</b></div>
      </div>
      <p className="gv-note">Log sets in Hevy. This view reads what has synced, so it can lag a set behind.</p>
    </section>
  );
}
