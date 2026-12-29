/**
 * The one manifest of every addressable section in the app.
 *
 * This exists because the nav and the sections drifted apart: `REVIEW_SECTIONS`
 * listed four cluster ids while the page carried eight different section ids,
 * with zero overlap, so the deep-link expansion could never fire and every nav
 * click scrolled to an inert divider. That was hand-patched once. This is the
 * structural fix — the pages render FROM this list and the command palette
 * reads THE SAME list, so an id that doesn't exist is a type error rather than
 * a dead scroll.
 *
 * Adding a section means adding a row here. There is no second place.
 */

export type SurfaceId = "today" | "training" | "recovery" | "body" | "healthspan" | "lab";

export interface Surface {
  id: SurfaceId;
  route: string;
  label: string;
  /** What this surface is for, in one line. Used by the palette. */
  purpose: string;
}

export const SURFACES: readonly Surface[] = [
  { id: "today", route: "/", label: "Today", purpose: "What to train, and log it" },
  { id: "training", route: "/training", label: "Training", purpose: "Muscle by muscle: sets, lifts, and retention" },
  { id: "recovery", route: "/recovery", label: "Recovery", purpose: "Am I absorbing the work" },
  { id: "body", route: "/body", label: "Body", purpose: "Composition, energy out, slow signals, clinical record" },
  { id: "healthspan", route: "/healthspan", label: "Healthspan", purpose: "Markers, cited targets, next re-test" },
  { id: "lab", route: "/lab", label: "Lab", purpose: "Trials, findings, what the engine has learned" },
] as const;

export interface Section {
  /** Anchor id. Must be unique across the app. */
  id: string;
  label: string;
  surface: SurfaceId;
  /** Extra search terms for the command palette — the words Rob would type. */
  keywords?: string[];
}

/**
 * Column span on the 4-column grid, by information density. A sparkline tile
 * and a 104-week heatmap should not occupy the same footprint; giving every
 * card the full width is what turned "hidden behind accordions" into "a
 * 6,700px single column".
 */
export type Span = 1 | 2 | 3 | 4;

export const SECTIONS: readonly Section[] = [
  // ── Today ────────────────────────────────────────────────────────────────
  { id: "call", label: "Today's call", surface: "today", keywords: ["verdict", "readiness", "gates", "locked", "intensity"] },
  { id: "overnight", label: "Did anything move overnight", surface: "today", keywords: ["noise floor", "swc", "baseline", "hrv", "rhr", "moved"] },
  { id: "readiness", label: "Readiness breakdown", surface: "today", keywords: ["readiness", "score", "components", "weights"] },
  { id: "load-split", label: "Load ratio split", surface: "today", keywords: ["acwr", "lifting", "conditioning", "spike"] },
  { id: "fresh", label: "Muscle freshness", surface: "today", keywords: ["recovered", "days since", "dose", "ready"] },
  { id: "session", label: "The session", surface: "today", keywords: ["workout", "plan", "hevy", "lifts", "sets", "reps", "push"] },
  { id: "midday", label: "Midday session", surface: "today", keywords: ["lunch", "nike", "second"] },
  { id: "report", label: "Daily report", surface: "today", keywords: ["narrative", "claude", "prompt"] },
  { id: "morning", label: "Log the morning", surface: "today", keywords: ["weigh in", "weight", "scale", "energy", "sick", "log"] },
  { id: "checkin", label: "Full check-in", surface: "today", keywords: ["soreness", "sleep quality", "stress", "motivation", "notes", "log"] },

  // ── Training + Recovery (split from Week, 2026-11-09) ────────────────────
  { id: "sleep-need", label: "Sleep need", surface: "recovery", keywords: ["need", "debt", "strain", "how much sleep"] },
  { id: "aerobic-base", label: "Aerobic base", surface: "recovery", keywords: ["zone 2", "z2", "z3", "aerobic", "180"] },
  { id: "plan", label: "The session to do", surface: "training", keywords: ["workout", "plan", "lifts", "today"] },
  { id: "rotation", label: "The rotation", surface: "training", keywords: ["swap", "swapped in", "menu", "held", "plateau", "exercise selection"] },
  { id: "schedule", label: "Schedule inputs", surface: "training", keywords: ["availability", "gym time", "court commitment", "next seven days", "unavailable", "week plan"] },
  { id: "proposed-changes", label: "Proposed schedule changes", surface: "training", keywords: ["proposal", "schedule change", "swap", "changed sessions", "not saved", "preview"] },
  { id: "cut-review", label: "Cut review", surface: "training", keywords: ["performance cut", "retention", "strength held", "weight trend", "waist", "conditioning", "court minutes"] },
  { id: "volume", label: "Sets against target", surface: "training", keywords: ["mev", "mav", "mrv", "sets", "muscle", "landmarks", "volume", "per-muscle", "biceps", "glutes"] },
  { id: "court", label: "Court time and glute training", surface: "training", keywords: ["pickleball", "court", "glutes", "leg gate"] },
  { id: "lifts", label: "Strength", surface: "training", keywords: ["e1rm", "progressing", "stalled", "sliding", "strength", "working weights"] },
  { id: "set-by-set", label: "Set by set", surface: "training", keywords: ["sets", "reps", "rpe", "later sets", "compare sessions", "set order", "fatigue"] },
  { id: "execution-history", label: "Where the plan changes", surface: "training", keywords: ["planned vs performed", "substituted", "omitted", "skipped", "adherence", "position", "swap"] },
  { id: "hrv", label: "HRV vs baseline", surface: "recovery", keywords: ["hrv", "heart rate variability", "band", "nervous system"] },
  { id: "rhr", label: "Resting heart rate", surface: "recovery", keywords: ["rhr", "resting", "heart rate"] },
  { id: "recovery", label: "Recovery score", surface: "recovery", keywords: ["whoop", "green", "red", "score"] },
  { id: "sleep", label: "Sleep architecture", surface: "recovery", keywords: ["deep", "rem", "light", "stages"] },
  { id: "sleep-timing", label: "Sleep timing", surface: "recovery", keywords: ["consistency", "midpoint", "efficiency", "wake"] },
  { id: "momentum", label: "This week vs last", surface: "recovery", keywords: ["changed", "week over week", "delta", "momentum"] },
  { id: "spo2", label: "Overnight oxygen", surface: "recovery", keywords: ["spo2", "oxygen", "airway", "vitals"] },
  { id: "patterns", label: "Best and worst days", surface: "recovery", keywords: ["day of week", "weekday", "patterns"] },
  { id: "recovery-trend", label: "Green, yellow, red", surface: "recovery", keywords: ["distribution", "share", "all time"] },
  { id: "walking-court", label: "Walking after court days", surface: "recovery", keywords: ["gait", "walking speed", "step length", "double support", "asymmetry", "pickleball", "day after"] },
  { id: "walking-hr", label: "Walking heart rate over time", surface: "recovery", keywords: ["walking heart rate", "walking speed", "six minute walk", "hr recovery"] },

  // ── Body ─────────────────────────────────────────────────────────────────
  { id: "ledger", label: "Body readings", surface: "body", keywords: ["stale", "weigh-in", "last reading", "overdue", "food log"] },
  { id: "energy", label: "Energy out", surface: "body", keywords: ["expenditure", "kcal", "calories", "burn", "court", "tdee"] },
  { id: "composition", label: "Body weight", surface: "body", keywords: ["weight", "scale", "lbs", "recomp"] },
  { id: "log", label: "Log weight and tape", surface: "body", keywords: ["waist", "tape", "girth", "inches", "weigh in"] },
  { id: "tape", label: "Tape progress", surface: "body", keywords: ["arms", "biceps", "hips", "waist", "thigh", "legs", "chest", "girth", "measurements", "progress"] },
  { id: "slow-signals", label: "Six months of slow signals", surface: "body", keywords: ["vo2", "steps", "rhr", "resting", "spo2", "oxygen", "breathing", "apnea", "neat"] },
  { id: "movement", label: "Movement outside logged activity", surface: "body", keywords: ["steps", "neat", "everyday movement", "activity minutes", "weekday"] },
  { id: "clinical", label: "Clinical record", surface: "body", keywords: ["labs", "meds", "conditions", "bloodwork", "risk"] },

  // ── Healthspan ───────────────────────────────────────────────────────────
  { id: "markers", label: "Health markers", surface: "healthspan", keywords: ["labs", "apob", "alt", "re-test", "retest", "target", "longevity", "blood pressure", "vo2"] },

  // ── Lab ──────────────────────────────────────────────────────────────────
  { id: "team", label: "The researchers", surface: "lab", keywords: ["team", "specialists", "agenda", "leads", "researchers"] },
  { id: "forecast", label: "Forecast desk", surface: "lab", keywords: ["forecast", "predict", "skill", "tomorrow", "bet"] },
  { id: "beliefs", label: "Belief ledger", surface: "lab", keywords: ["beliefs", "prior", "posterior", "what we know", "research team"] },
  { id: "questions", label: "Questions in flight", surface: "lab", keywords: ["hypotheses", "questions", "pipeline", "review"] },
  { id: "coach-questions", label: "Coach questions", surface: "lab", keywords: ["coach", "question", "specialist", "needs your input", "proposal", "queued", "inconclusive", "ready for review"] },
  { id: "notebook", label: "Team conversation", surface: "lab", keywords: ["notebook", "threads", "agents", "methodologist", "analyst"] },
  { id: "misses", label: "Where the lab is wrong", surface: "lab", keywords: ["misses", "errors", "residuals", "weekday", "sunday"] },
  { id: "coverage", label: "What the team can see", surface: "lab", keywords: ["data", "coverage", "streams", "stale"] },
  { id: "subject", label: "Subject dossier", surface: "lab", keywords: ["personalization", "days observed", "enrolled"] },
  { id: "trial-progress", label: "Trial progress", surface: "lab", keywords: ["arms", "days", "minimum", "n-of-1"] },
  { id: "effects", label: "Trial results", surface: "lab", keywords: ["forest", "confidence interval", "effect size", "p value"] },
  { id: "hrv-drivers", label: "What moves your HRV", surface: "lab", keywords: ["journal", "habits", "what moves hrv", "correlations", "hrv delta"] },
  { id: "engine-bullets", label: "Engine scorecard", surface: "lab", keywords: ["adherence", "load accuracy", "skill"] },
  { id: "priors", label: "Proven priors", surface: "lab", keywords: ["confirmed", "proven", "actuation"] },
  { id: "trials", label: "Trials", surface: "lab", keywords: ["n-of-1", "experiments", "studies", "arms"] },
  { id: "engine", label: "Engine self-assessment", surface: "lab", keywords: ["accuracy", "fitted", "landmarks", "deload trigger"] },
  { id: "signals", label: "Clinical research signals", surface: "lab", keywords: ["sri", "allostatic", "lnrmssd"] },
  { id: "autonomic", label: "Autonomic load", surface: "lab", keywords: ["stress", "behavior impact"] },
  { id: "lanes", label: "Studies running now", surface: "lab", keywords: ["lanes", "cadence", "live study", "approved", "daily", "monthly"] },
  { id: "views", label: "Which screens you open", surface: "lab", keywords: ["opens", "usage", "unused", "delete", "30 days", "surfaces"] },
  { id: "coverage-audit", label: "What the data can support", surface: "lab", keywords: ["sessions count", "excluded", "eligible", "data quality", "audit", "why"] },
  { id: "history", label: "Biological time travel", surface: "lab", keywords: ["compare periods", "time travel", "then and now", "thin data", "history", "period"] },
  { id: "director", label: "Research Director", surface: "lab", keywords: ["next question", "what to ask", "blocked designs", "parked", "draft request", "suggested"] },
  { id: "healthspan-review", label: "Healthspan observatory", surface: "lab", keywords: ["markers", "sources", "retest", "due", "labs", "longevity"] },
  { id: "pickleball-lab", label: "Pickleball lab", surface: "lab", keywords: ["court load", "pickleball", "dupr", "matches", "sessions", "workload"] },
  { id: "measure", label: "Adaptive measurement", surface: "lab", keywords: ["pre-lift question", "leg tiredness", "feasibility", "prompt", "request", "answers"] },
  { id: "evidence-graph", label: "Evidence graph", surface: "lab", keywords: ["reviewed findings", "links", "strength", "challenges", "sources", "claims"] },
  { id: "conference", label: "Weekly conference", surface: "lab", keywords: ["weekly", "what the lab did", "statements", "sources", "monday", "summary"] },
  { id: "journal", label: "Scientific journal", surface: "lab", keywords: ["quarter", "edition", "print", "write-up", "learned", "report"] },
] as const;

export function sectionsFor(surface: SurfaceId): Section[] {
  return SECTIONS.filter((s) => s.surface === surface);
}

export function surfaceFor(sectionId: string): Surface | undefined {
  const sec = SECTIONS.find((s) => s.id === sectionId);
  return sec ? SURFACES.find((v) => v.id === sec.surface) : undefined;
}

/** Deep link to a section, wherever it lives. */
export function hrefFor(sectionId: string): string {
  const surface = surfaceFor(sectionId);
  return surface ? `${surface.route}#${sectionId}` : "/";
}
