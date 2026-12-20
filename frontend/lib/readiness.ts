import type { DailyState, DailyStateGates, WorkoutPlan } from "@/lib/api";

export type VerdictTone = "positive" | "neutral" | "negative";

export interface ReconciledVerdict {
  /** Display word, e.g. "Push it", "Deload". */
  label: string;
  tone: VerdictTone;
  /** 0 (rest) … 4 (train hard); -1 when readiness is unknown. */
  rank: number;
  /** True when an auto-regulation gate capped the score-based verdict. */
  gated: boolean;
}

const VERDICT_LABELS = ["Rest & restore", "Active recovery", "Moderate", "Push it", "Train hard"];

function scoreRank(score: number | null | undefined): number {
  if (score == null) return -1;
  if (score >= 80) return 4;
  if (score >= 67) return 3;
  if (score >= 50) return 2;
  if (score >= 34) return 1;
  return 0;
}

function gateCeiling(gates: DailyStateGates): number {
  if (gates.deload_required) return 1;
  switch (gates.max_intensity) {
    case "rest":
      return 0;
    case "low":
      return 1;
    case "moderate":
      return 2;
    default:
      return 4;
  }
}

/**
 * Reconcile the readiness score with the auto-regulation gates into a single
 * verdict. A high readiness score never overrides a deload or intensity cap —
 * the gates set the ceiling, so the headline can't say "Push it" on a day the
 * plan prescribes a deload.
 */
export function reconciledVerdict(state: DailyState): ReconciledVerdict {
  const base = scoreRank(state.readiness.score);
  if (base < 0) return { label: "Awaiting data", tone: "neutral", rank: -1, gated: false };
  const rank = Math.min(base, gateCeiling(state.gates));
  const gated = rank < base;
  const label = state.gates.deload_required && rank <= 1 ? "Deload" : VERDICT_LABELS[rank];
  const tone: VerdictTone = rank >= 3 ? "positive" : rank >= 1 ? "neutral" : "negative";
  return { label, tone, rank, gated };
}

const INTENSITY_RANK = { rest: 0, low: 1, moderate: 2, high: 3 } as const;
type Intensity = keyof typeof INTENSITY_RANK;
const INTENSITY_LABEL: Record<Intensity, string> = {
  rest: "Rest & restore",
  low: "Active recovery",
  moderate: "Moderate",
  high: "High intensity",
};

function intensityCeiling(gates: DailyStateGates): number {
  if (gates.deload_required) return INTENSITY_RANK.low;
  return INTENSITY_RANK[gates.max_intensity as Intensity] ?? INTENSITY_RANK.high;
}

export type CallStatus = "plan" | "done" | "revalidate" | "no_plan" | "not_today";

export interface TrainingCall {
  label: string;
  detail: string;
  tone: VerdictTone;
  /** Whether `plan` may be shown as today's session. */
  status: CallStatus;
}

/**
 * One headline for today's training. Readiness (how recovered), the gate
 * ceiling (how hard is allowed) and the validated plan (what is prescribed)
 * stay separate: the plan decides the headline, the gates can only cap it, and
 * a carried, provisional or unvalidated plan never speaks for today.
 */
export function trainingCall(state: DailyState, plan: WorkoutPlan | undefined): TrainingCall {
  const v = reconciledVerdict(state);
  const score = state.readiness.score;
  const tier = state.readiness.tier;
  const readout =
    score == null ? "Readiness not available yet." : `Readiness ${Math.round(score)}${tier ? ` · ${tier[0].toUpperCase()}${tier.slice(1)}` : ""}.`;
  const g = state.gates;

  const notToday =
    plan != null &&
    (plan.historical === true ||
      plan._carried_from != null ||
      plan.provisional === true ||
      plan.validated === false ||
      plan.source === "fallback");
  if (!plan || notToday) {
    return {
      label: v.label,
      tone: v.tone,
      status: plan ? "not_today" : "no_plan",
      detail: `${readout} ${plan ? "The plan on file is not a validated plan for today." : "No validated plan for today yet."}`,
    };
  }
  if (plan.execution?.executed === true) {
    return { label: "Trained", tone: "neutral", status: "done", detail: `${readout} Today's session is logged.` };
  }
  const planned = (plan.recommendation.intensity as Intensity) in INTENSITY_RANK ? (plan.recommendation.intensity as Intensity) : "moderate";
  const ceiling = intensityCeiling(g);
  if (INTENSITY_RANK[planned] > ceiling) {
    return {
      label: "Re-check plan",
      tone: "negative",
      status: "revalidate",
      detail: `${readout} Restrictions changed after this plan was written: ${g.deload_required ? "deload required" : `ceiling is now ${g.max_intensity}`}.`,
    };
  }
  const restricted = g.deload_required || g.max_intensity !== "high";
  const why = restricted ? (g.deload_reason ?? g.reasons[0] ?? "A recovery gate is active.") : "Inside your normal recovery range. No added restriction.";
  return {
    label: INTENSITY_LABEL[planned],
    tone: planned === "rest" ? "negative" : planned === "high" ? "positive" : "neutral",
    status: "plan",
    detail: `${readout} ${why}`,
  };
}
