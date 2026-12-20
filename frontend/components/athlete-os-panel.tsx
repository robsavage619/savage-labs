import type { DailyState, WorkoutPlan } from "@/lib/api";
import { trainingCall, type TrainingCall } from "@/lib/readiness";

// The AthleteOSPanel that lived here was rendered nowhere and was removed; only this
// helper is used (by today-brief).
export function readinessCommand(state: DailyState | undefined, plan: WorkoutPlan | undefined): TrainingCall {
  if (!state) {
    return {
      label: "Awaiting signal lock",
      detail: "Consumer sensors are still resolving today's read.",
      tone: "neutral",
      status: "no_plan",
    };
  }
  const call = trainingCall(state, plan);
  return { ...call, detail: shorten(call.detail, 150) };
}

function shorten(text: string, max: number): string {
  return text.length > max ? `${text.slice(0, max - 1).trim()}…` : text;
}
