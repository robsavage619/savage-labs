export type TapeField = "waist_in" | "hip_in" | "arm_in" | "thigh_in" | "chest_in" | "arm_left_in" | "arm_right_in";

export interface AccuracyBaseline {
  logged: number;
  shuffled: number;
  always_hold: number;
  n: number;
  /** Scoring rule version and text: the bar differs by action, so always-hold is not a fair rival. */
  scoring_version?: number;
  scoring?: string;
  by_action?: Record<string, { n: number; correct: number }>;
  edge_vs_shuffled?: number;
  /** Approximate (treats weeks as independent): whether logged calls beat shuffled ones beyond chance. */
  distinguishable_from_shuffled?: boolean;
}

const BASE = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8000";
const SHC_KEY = process.env.NEXT_PUBLIC_SHC_KEY ?? "";

/** An API URL for a plain link (a redirect, not a fetch): same origin on the host, the tunnel on the laptop. */
export const apiUrl = (path: string) => `${BASE}${path}`;

// Returns headers including the admin key for mutating endpoints.
function mutHeaders(extra?: Record<string, string>): Record<string, string> {
  const h: Record<string, string> = { ...(extra ?? {}) };
  if (SHC_KEY) h["X-SHC-Key"] = SHC_KEY;
  return h;
}

export interface StressDay {
  date: string;
  stress: { m: number; v: number }[];
  workouts: { from: number; to: number; kind: string | null }[];
  stays: { from: number; to: number; place: number; name: string | null }[];
}

export interface StressRhythm {
  days: number;
  cells: { dow: number; hour: number; mean: number; n: number }[];
}

export interface PlaceEffect {
  n_visits: number;
  effect: number;
  ci_low: number | null;
  ci_high: number | null;
}

export interface PlaceMorning {
  verdict: string;
  effect: number | null;
  ci_low: number | null;
  ci_high: number | null;
  n_a: number;
  n_b: number;
  summary: string;
}

export interface Place {
  id: number;
  name: string | null;
  lat: number;
  lon: number;
  visits: number;
  hours: number;
  first: string;
  last: string;
  usual_days: string[];
  usual_arrival_hour: number;
  status: "ready" | "collecting";
  stress: PlaceEffect | null;
  morning: PlaceMorning | null;
}

export interface PlacesSummary {
  places: Place[];
  stays: number;
  last_point_at: string | null;
  tracked_days: number;
  stress_days: number;
  min_visits: number;
  min_span_days: number;
}

async function get<T>(path: string): Promise<T> {
  const res = await fetch(`${BASE}${path}`, { cache: "no-store" });
  if (!res.ok) throw new Error(`${res.status} ${path}`);
  return res.json();
}

async function post(path: string, body?: unknown): Promise<void> {
  const r = await fetch(`${BASE}${path}`, {
    method: "POST",
    headers: mutHeaders({ "Content-Type": "application/json" }),
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!r.ok) {
    const err = await r.json().catch(() => ({}));
    throw new Error(typeof err.detail === "string" ? err.detail : `${r.status} ${path}`);
  }
}

export interface RecoveryToday {
  date: string;
  score: number;
  hrv: number;
  rhr: number;
  skin_temp: number | null;
  skin_temp_baseline_28d?: number | null;
  skin_temp_delta?: number | null; // °F (already converted from WHOOP's Celsius)
}

export interface RecoveryPoint {
  date: string;
  score: number;
  hrv: number;
  rhr: number;
}

export interface HRVPoint {
  date: string;
  hrv: number;
  avg: number;
  sd: number;
  hrv_7d_avg?: number | null;
  hrv_7d_sd?: number | null;
}

export interface SleepEntry {
  date: string;
  stages: string | null;
  spo2: number | null;
  rhr: number | null;
  hours: number | null;
}

export interface SleepTrendPoint {
  date: string;
  stages: string | null;
  hours: number | null;
}

export interface ReadinessToday {
  date: string;
  recovery_score: number;
  hrv: number;
  rhr: number;
  sleep_hours: number;
  energy: number | null;
  stress: number | null;
}

export interface OAuthStatus {
  source: string;
  last_sync_at: string;
  needs_reauth: boolean;
  last_error: string | null;
}

export interface StatsSummary {
  acwr: { acute: number | null; chronic: number | null; ratio: number | null };
  hrv: { today: number | null; baseline_28d: number | null; deviation_sigma: number | null };
  rhr: { baseline_28d: number | null; last_7_avg: number | null; elevated_pct: number | null };
  sleep: {
    consistency_stdev: number | null;
    avg_7d: number | null;
    debt_7d_hours: number | null;
  };
  recovery_trend_slope_7d: number;
  streaks: { recovery_above_60: number; sleep_above_7h: number };
  personal_bests: {
    best_hrv: { date: string; hrv: number } | null;
    lowest_rhr: { date: string; rhr: number } | null;
  };
}

export interface Insight {
  headline: string;
  body: string;
  polarity: "positive" | "neutral" | "negative";
}

export interface WeekDay {
  label: string;
  date: string;
  is_today: boolean;
  is_future: boolean;
  recovery: number | null;
  sleep_hours: number | null;
}

export interface PersonalBests {
  top_hrv: { date: string; value: number }[];
  lowest_rhr: { date: string; value: number }[];
  longest_sleep: { date: string; value: number }[];
}

export interface MomentumWeek {
  recovery_avg: number | null;
  sleep_avg_h: number | null;
  sessions: number;
}

export interface MomentumData {
  this_week: MomentumWeek;
  last_week: MomentumWeek;
}

export interface HeatmapDay {
  date: string;
  intensity: number;
  sets: number;
  volume_kg: number;
}

export interface WeeklyVolume {
  week: string;
  sets: number;
  volume_kg: number;
  sessions: number;
}

export interface PR {
  exercise: string;
  pr_lbs: number;
  pr_kg: number;
  pr_reps: number;
  pr_date: string;
  est_1rm_lbs: number;
  est_1rm_kg: number;
  last_performed: string;
}

export interface CardioSession {
  id: string;
  date: string;
  started_at: string | null;
  kind: string;
  strain: number | null;
  avg_hr: number | null;
  max_hr: number | null;
  kcal: number | null;
  duration_min: number | null;
  source: string;
  rpe?: number | null;
}

export interface CardioRecent {
  days: number;
  sessions: CardioSession[];
  summary_28d: {
    kind: string;
    sessions: number;
    minutes: number;
    kcal: number;
    strain: number;
  }[];
}

export interface ExerciseLast {
  found: boolean;
  exercise: string;
  date?: string;
  weight_lbs?: number;
  weight_kg?: number;
  reps?: number;
  rpe?: number | null;
}

export interface Correlation {
  question: string;
  sample_days: number;
  avg_recovery_yes: number | null;
  avg_recovery_no: number | null;
  avg_hrv_yes: number | null;
  avg_hrv_no: number | null;
  /** Null until both sides have the server's minimum days (10). */
  hrv_delta: number | null;
  n_yes: number;
  n_no: number;
  hrv_ci_low: number | null;
  hrv_ci_high: number | null;
}

export interface LabPoint {
  value: number;
  unit: string | null;
  ref_low: number | null;
  ref_high: number | null;
  collected_at: string | null;
  flag: "L" | "H" | null;
}

export interface ClinicalOverview {
  conditions: { name: string; onset: string | null; status: string; icd10: string | null }[];
  medications: {
    name: string;
    dose: string | null;
    frequency: string | null;
    started: string | null;
    stopped: string | null;
  }[];
  key_labs: (LabPoint & { name: string; loinc: string | null })[];
  lab_history: Record<string, LabPoint[]>;
  panels: LabPanel[];
  vitals: { metric: string; value: number; unit: string | null; ts: string | null }[];
}

export interface LabPanelResult {
  name: string;
  value: number | null;
  value_text: string | null;
  display: string;
  unit: string | null;
  ref_low: number | null;
  ref_high: number | null;
  ref_text: string | null;
  is_abnormal: boolean;
  loinc: string | null;
}

export interface LabPanel {
  panel: string;
  collected_at: string | null;
  results: LabPanelResult[];
}

export type RiskZone =
  | "normal" | "optimal" | "near_optimal"
  | "elevated" | "borderline" | "overweight" | "prediabetic"
  | "stage1" | "high"
  | "stage2" | "very_high" | "obese" | "diabetic"
  | "underweight";

export interface ClinicalRisk {
  cardiometabolic: {
    key: "bp" | "bmi" | "ldl" | "a1c";
    label: string;
    value: string;
    unit: string;
    ts: string;
    zone: RiskZone;
  }[];
  overdue_labs: {
    name: string;
    last_value: number;
    last_date: string;
    days_overdue: number;
    interval_months: number;
    months_since: number;
  }[];
  med_advisories: {
    med: string;
    severity: "warning" | "info";
    text: string;
  }[];
  onset_windows: {
    med: string;
    days_since_start: number;
    full_effect_days: number;
    phase: "onset" | "active" | "established";
  }[];
  hepatic: {
    fib4: {
      latest: Fib4Draw | null;
      history: Fib4Draw[];
      caveat: string;
      cutoffs: { rule_out: number; rule_in: number };
      formula: string;
    };
  };
  /** Exact arithmetic on ONE draw — null when total cholesterol or HDL is absent. */
  lipids: LipidPanel | null;
}

/** Atherogenic lipid measures that do not depend on a VLDL assumption. */
export interface LipidPanel {
  collected_at: string | null;
  /** False when the inputs came from different draws — then the values mean nothing. */
  single_draw: boolean;
  non_hdl_c: {
    value: number;
    target: number;
    above_target_by: number;
    at_target: boolean;
    formula: string;
    why: string;
  };
  remnant_c: {
    value: number;
    normal_max: number;
    elevated_at: number;
    elevated: boolean;
    formula: string;
    ref: string;
  } | null;
  ratios: { tc_hdl: number | null; tg_hdl: number | null };
  ldl_estimate: {
    value: number | null;
    method: string | null;
    triglycerides: number | null;
    /** False above 150 mg/dL TG, where Friedewald tends to understate LDL-C. */
    reliable: boolean | null;
    valid: boolean | null;
    caveat: string | null;
  };
}

/** One blood draw scored for FIB-4. `value` is null when the draw is missing
 *  any of AST / ALT / Platelet Count — inputs are never borrowed across draws. */
export interface Fib4Draw {
  collected_at: string;
  value: number | null;
  band: "rule_out" | "indeterminate" | "rule_in" | null;
  band_label: string | null;
  missing_inputs: string[];
  age_at_draw?: number;
  inputs?: { ast: number; alt: number; platelets: number };
}

export interface TopExercise {
  exercise: string;
  total_sets: number;
  total_volume_kg: number;
  pr_lbs: number;
  training_days: number;
  last_performed: string;
}

export interface OverloadSignal {
  overload_pct: number | null;
  prior_avg_kg: number;
  recent_avg_kg: number;
  /** Weeks per side of the comparison, and how many of them had no training at
   *  all. A blank week counts as zero volume — it used to vanish from the
   *  GROUP BY, which quietly raised whichever average contained it. */
  weeks_compared?: number;
  blank_weeks_recent?: number;
  blank_weeks_prior?: number;
  trend: "progressing" | "maintaining" | "deloading" | "insufficient_data";
  recent_sessions_per_week: number | null;
}

export interface LastSession {
  date: string;
  days_ago: number;
  sets: number;
  exercises: number;
  volume_kg: number;
  exercise_list: string[];
  week_sets: number;
  week_volume_kg: number;
}

export interface WeightPoint {
  date: string;
  kg: number;
  lbs: number;
  source: "apple_health" | "checkin";
}

export interface VO2Point { date: string; vo2max: number; source: "apple_watch" | "whoop" | "estimated" }
export interface StepPoint { date: string; steps: number }
export interface ExpenditureTrend {
  measure: string;
  as_of?: string;
  points: { date: string; kcal: number; court: number }[];
  shift: { window_days: number; lag_days: number; now: number | null; prior: number | null; court_now: number | null; court_prior: number | null } | null;
}
export interface RHRPoint { date: string; apple: number | null; whoop: number | null }

export interface Briefing {
  briefing_date: string;
  generated_at: string;
  training_call: "Push" | "Train" | "Maintain" | "Easy" | "Rest";
  training_rationale: string;
  readiness_headline: string;
  coaching_note: string;
  flags: string[];
  priority_metric: string;
  tokens: { input: number; output: number; cache_read: number };
  cost_usd: number;
}

// ── DailyState — single source of truth from /api/state/today ────────────────

export interface DailyStateRecovery {
  score: number | null;
  score_date: string | null;
  hrv_ms: number | null;
  hrv_baseline_28d: number | null;
  hrv_sd_28d: number | null;
  hrv_sigma: number | null;
  rhr: number | null;
  rhr_7d_avg: number | null;
  rhr_baseline_28d: number | null;
  rhr_elevated_pct: number | null;
  skin_temp: number | null;
  skin_temp_baseline_28d: number | null;
  skin_temp_delta: number | null;
  spo2_pct: number | null;
  user_calibrating: boolean | null;
  respiratory_rate_baseline_28d: number | null;
  respiratory_rate_delta: number | null;
}

export interface DailyStateSleep {
  last_hours: number | null;
  avg_7d: number | null;
  consistency_stdev_7d: number | null;
  debt_7d_h: number | null;
  deep_pct_last: number | null;
  deep_min_last: number | null;
  rem_min_last: number | null;
  light_min_last: number | null;
  awake_min_last: number | null;
  rem_pct_last: number | null;
  efficiency_pct_last: number | null;
  consistency_pct_last: number | null;
  performance_pct_last: number | null;
  disturbance_count_last: number | null;
  sleep_cycle_count_last: number | null;
  in_bed_min_last: number | null;
  no_data_min_last: number | null;
  sleep_needed_min_last: number | null;
  sleep_need_baseline_min_last: number | null;
  sleep_need_debt_min_last: number | null;
  sleep_need_strain_min_last: number | null;
  sleep_need_nap_min_last: number | null;
  respiratory_rate_last: number | null;
  midpoint_local_h_last: number | null;
  midpoint_stdev_h_7d: number | null;
  spo2_avg_last: number | null;
  score: number | null;
  /** WHOOP's own recommended sleep window — a vendor recommendation, not an SHC
   *  derivation, and served only intermittently. Always age it against
   *  `optimal_window_as_of` before rendering. */
  optimal_bedtime_start: string | null;
  optimal_bedtime_end: string | null;
  recommended_tib_min: number | null;
  /** Date the window above was served for. `_private_daily` falls back to the
   *  newest prior row with no upper bound, so this is the only staleness signal. */
  optimal_window_as_of: string | null;
  /** Hours your actual sleep midpoint sat from the middle of that window;
   *  negative = earlier. */
  midpoint_vs_optimal_h: number | null;
}

export interface DailyStateLoad {
  acute_load_7d: number | null;
  chronic_load_21d: number | null;
  acwr: number | null;
  last_session_date: string | null;
  days_since_last: number | null;
  days_since_legs: number;
  days_since_push: number;
  days_since_pull: number;
  days_since_pickleball?: number | null;
  push_pull_ratio_28d: number | null;
  push_sets_28d: number;
  pull_sets_28d: number;
  legs_sets_28d: number;
  cardio_min_28d: number;
  cardio_z2_min_7d: number;
  cardio_zone_min_7d: Record<string, number>;
  max_hr_measured: number | null;
  // Real WHOOP zone boundaries {ZONE_0..ZONE_5: [min_bpm, max_bpm]}; empty
  // until `shc whoop-private sync-metrics` has run.
  hr_zone_bounds?: Record<string, [number, number]>;
  cardio_aerobic_base_min_7d?: number;
  max_hr_tanaka: number | null;
  pickleball_min_7d: number;
  pickleball_min_28d: number;
  cardio_modality_min_7d: Record<string, number>;
  /** Load ratio split by modality; the blended `acwr` hides which one spiked. */
  resistance_acwr?: number | null;
  conditioning_acwr?: number | null;
  /** Per-muscle dose history; only muscles with a recorded dose appear. */
  muscle_recovery?: Record<string, { days_since_dose: number | null; days_since_any_primary_set: number | null; dose_threshold_sets: number; last_rpe: number | null; last_dose_sets: number | null }>;
}

export interface DailyStateCheckin {
  date: string | null;
  propranolol_taken: boolean | null;
  body_weight_kg: number | null;
  body_weight_trend_4wk: number | null;
  soreness_overall: number | null;
  sleep_quality: number | null;
  energy: number | null;
  stress: number | null;
  motivation: number | null;
  illness_flag: boolean;
  travel_flag: boolean;
  muscle_soreness?: Record<string, number>;
}

export interface DailyStateReadiness {
  score: number | null;
  tier: "green" | "yellow" | "red" | null;
  weights: { hrv: number; sleep: number; rhr: number; subj: number };
  components: {
    hrv: number | null;
    sleep: number | null;
    rhr: number | null;
    subj: number | null;
  };
  beta_blocker_adjusted: boolean;
}

export interface DailyStateGates {
  max_intensity: "high" | "moderate" | "low" | "rest";
  forbid_muscle_groups: string[];
  // Fine-grained rest gate (2026-07-23): a muscle individually rest-gated,
  // independent of whether its whole push/pull/legs group is locked.
  forbid_muscles: string[];
  deload_required: boolean;
  deload_reason: string | null;
  hr_zone_shift_bpm: number;
  kcal_multiplier: number;
  e1rm_regression_4wk_pct: number | null;
  reasons: string[];
}

export interface DailyStateFreshness {
  whoop_age_days: number | null;
  sleep_age_days: number | null;
  hevy_age_days: number | null;
  cardio_age_days: number | null;
  gaps: string[];
}

export interface NoiseFloorSignal {
  unit: string;
  n: number;
  value: number | null;
  baseline: number | null;
  delta: number | null;
  /** Smallest worthwhile change: 0.5 x SD of the subject's own baseline window. */
  swc: number | null;
  /** 95% range for one new reading; what `within_noise` is judged against. */
  band: number | null;
  within_noise: boolean | null;
  direction: "up" | "down" | "flat" | null;
}

export interface NoiseFloor {
  as_of: string;
  window_days: number;
  signals: Record<string, NoiseFloorSignal>;
  moved: string[];
  method: string;
}

export interface DailyState {
  as_of: string;
  recovery: DailyStateRecovery;
  sleep: DailyStateSleep;
  training_load: DailyStateLoad;
  checkin: DailyStateCheckin;
  readiness: DailyStateReadiness;
  gates: DailyStateGates;
  freshness: DailyStateFreshness;
}

export interface CheckinPayload {
  propranolol_taken?: boolean | null;
  body_weight_kg?: number | null;
  force_weight?: boolean;
  soreness_overall?: number | null;
  sleep_quality_1_10?: number | null;
  energy_1_10?: number | null;
  stress_1_10?: number | null;
  motivation_1_10?: number | null;
  illness_flag?: boolean | null;
  travel_flag?: boolean | null;
  notes?: string | null;
  muscle_soreness?: Record<string, number> | null;
  joint_pain?: Record<string, number> | null;
  date?: string;
}

export interface CheckinToday extends CheckinPayload {
  date: string;
}

export interface JournalMed {
  name: string;
  dose: string | null;
  frequency: string | null;
  started: string | null;
  as_needed: boolean;
}

export interface JournalMedException {
  name: string;
  kind: "skipped" | "extra" | "taken";
  day: string;
}

export interface JournalQuestion {
  key: string;
  /** null until answered, which is not the same as "no". */
  answer: number | boolean | Record<string, number> | null;
  text?: string;
  date?: string;
  muscles?: string[];
  about?: string[];
  exceptions?: { name: string; kind: JournalMedException["kind"]; about_date: string }[];
}

export interface JournalToday {
  date: string;
  questions: JournalQuestion[];
  regimen: JournalMed[];
  proposals: { key: string; text: string; purpose: string; end_date: string }[];
  travel: boolean | null;
  notes: string | null;
}

export interface WarmupItem {
  name: string;
  sets?: number;
  reps?: number;
  duration_sec?: number;
  notes?: string;
}

export interface WorkoutExercise {
  name: string;
  sets: number;
  reps: string;
  weight_kg?: number;
  weight_lbs?: number;
  rpe_target: number;
  rest_seconds?: number;
  notes?: string;
}

export interface MenuPick {
  exercise: string;
  region: string | null;
  trend: string;
  tenure: number;
  last_done: string | null;
  status: string;
}

/** /api/training/brief: weekly credited sets per muscle beside court days, and each recent lift's working e1RM. */
export interface TrainingBrief {
  as_of: string;
  weeks: { week_start: string; sets: Record<string, number>; court_days: number; court_min: number }[];
  lifts: {
    exercise: string;
    muscle: string | null;
    /** WORKING WEIGHTS e1RM: best over 90 days, per hand for paired implements. */
    e1rm_lbs: number;
    unit: string;
    last_done: string;
    sessions_90d: number;
    trend: string | null;
    perf_score: number | null;
    recommendation: string;
    series: { week_start: string; e1rm_lbs: number }[];
  }[];
}

export interface WorkoutBlock {
  label: string;
  exercises: WorkoutExercise[];
}

export interface MiddayActivity {
  name: string;
  duration_min: number;
  notes: string;
}

export interface MiddaySession {
  session_type: "workout" | "recovery" | "mixed";
  title: string;
  duration_min: number;
  intensity: "high" | "moderate" | "low" | "passive";
  activities: MiddayActivity[];
  rationale: string;
  performance_goal: string;
}

/** Live plan→session linking. Nightly adherence runs too late for the card. */
export interface PlanExecution {
  plan_date: string;
  plan_created_at: string | null;
  executed: boolean;
  workout_id: string | null;
  started_at: string | null;
  ended_at: string | null;
  sets_done: number;
  prescribed_sets: number;
  completion_pct: number | null;
  avg_rpe: number | null;
  exercises: string[];
  /** Present only when the stored plan matched a logged session; a planned movement not yet logged reads 0. */
  sets_by_exercise?: Record<string, number>;
  /** A key is omitted when nothing is verifiable. */
  context_by_exercise?: Record<string, { machine_changed?: boolean; moved_earlier?: boolean }>;
}

export interface WorkoutPlan {
  generated_at: string;
  execution?: PlanExecution;
  source: "claude" | "claude_code" | "fallback" | string;
  readiness_tier: "green" | "yellow" | "red" | "unavailable";
  /** Fallback plans only: not validated, never delivered to Hevy. */
  validated?: boolean;
  provisional?: boolean;
  /** A plan carried forward from an earlier date, not written for today. */
  historical?: boolean;
  _carried_from?: string;
  gate_caps?: string[];
  /** Set by the POST handler from `gates.deload_required` — the structured
   *  "a deload actually fired today" signal, not narrative text. */
  deload_prescribed?: boolean;
  /** Optional in practice: the planner omits these on some plans, and the
   *  validator does not require them. Typed as non-null they rendered as
   *  "~ min" and an empty "WHY" block. */
  readiness_summary: string | null;
  recommendation: {
    intensity: "high" | "moderate" | "low" | "rest";
    focus: string;
    /** One plain-English sentence for the dashboard. Absent on plans written
     *  before the field existed — callers must fall back, never render
     *  `rationale` (the technical audit trail) in its place. */
    summary?: string | null;
    rationale: string | null;
    estimated_duration_min: number | null;
    target_rpe: number | null;
  };
  warmup: WarmupItem[];
  blocks: WorkoutBlock[];
  cooldown: string;
  clinical_notes: string[];
  vault_insights: string[];
}

export interface LabLaneStudy {
  slug: string;
  title: string | null;
  hypothesis: string;
  outcome_metric: string;
  started_on: string;
  today: { arm: string; condition: string } | null;
  adherence: { logged: number; followed: number; not_followed: number; unanswered: number };
  needed_per_arm: number | null;
  have: { A: number; B: number } | null;
  days_to_look: number | null;
  look_date: string | null;
}

export interface LabLaneBlock {
  state: "not_started" | "running" | "closed";
  slug: string;
  starts_on: string;
  look_date: string;
  days_to_look: number;
  days_to_start: number;
  verdict: string;
  reason: string;
  week_plan: { week: string; phase: string; note: string } & Record<string, string>;
  weekly: { week: string; phase: string; left_sets: number; right_sets: number; sessions_with_both_arms: number }[];
  delivery: { high_arm: string };
}

export interface LabLane {
  lane: "daily" | "weekly" | "monthly";
  unit: string;
  state: "running" | "queued" | "idle" | "monthly";
  boundary?: string;
  running?: LabLaneStudy | null;
  block?: LabLaneBlock;
  queue: { slug: string; hypothesis: string; outcome_metric: string }[];
}

export interface LabLanes {
  today: string;
  lanes: LabLane[];
  notes: string[];
}

export interface ExperimentArm {
  days: number;
  adhered: number;
  measured: number;
}

export interface Experiment {
  id: string;
  slug: string;
  /** 'randomized_alternating' (arm assigned up front) or 'observational' (arm
   *  classified from ingested data). Different evidential strength — the UI
   *  must not render the two identically. */
  design?: string;
  /** Display name; null falls back to the slug. */
  title?: string | null;
  hypothesis: string;
  manipulated: string;
  condition_a: string;
  condition_b: string;
  outcome_metric: string;
  outcome_direction: string;
  min_per_arm: number;
  min_effect: number;
  started_on: string;
  status: string;
  arms: Record<string, ExperimentArm>;
  /** Randomized studies only: today's assigned arm, carried in the workout plan. */
  today?: { arm: string; condition: string } | null;
  /** A-priori sizing from the outcome's own spread and day-to-day carryover; null when history is too thin. */
  power?: {
    outcome_sd: number;
    design_effect: number;
    needed_per_arm: number;
    have: { A: number; B: number };
    detectable_now: number | null;
    days_to_answer: number | null;
  } | null;
  result: {
    verdict: "CONFIRMED" | "REFUTED" | "INCONCLUSIVE" | "INSUFFICIENT_N";
    n_a: number;
    n_b: number;
    mean_a: number | null;
    mean_b: number | null;
    effect: number | null;
    effect_ci_low: number | null;
    effect_ci_high: number | null;
    p_value: number | null;
    summary: string | null;
    scored_at: string | null;
  } | null;
  prior: { key: string; effect: number; ci_low: number | null; ci_high: number | null } | null;
}

export interface SubjectProfile {
  subject_id: string;
  name: string;
  enrolled_on: string | null;
  days_observed: number | null;
  data_sources: { source: string; last_sync_at: string; streaming: boolean }[];
  personalization: {
    fitted_params: number;
    total_params: number;
    families: {
      volume_landmarks: { fitted: number; total: number };
      acwr_bands: boolean;
      sleep_bands: boolean;
      deload_trigger: boolean;
    };
  };
  phenotype: string[];
  experiments: { registered: number; confirmed: number; active_priors: number };
  engine_accuracy: {
    baseline: AccuracyBaseline | null;
    current: number | null;
    n_scored: number | null;
    trend: number | null;
    degrading: boolean;
    history: { week_start: string; overall: number | null; n_scored: number }[];
  };
  muscle_coverage: { personalized: number; total: number };
}

/** One day in the −7 … +3 window around a tournament. `offset` 0 is the event day. */
export interface PickleballEventDay {
  date: string;
  offset: number;
  recovery: number | null;
  hrv: number | null;
  rhr: number | null;
  sleep_h: number | null;
  lifts: number;
  court_min: number;
}

export interface PickleballEvent {
  event_date: string;
  event_name: string;
  venue: string | null;
  wins: number;
  losses: number;
  dupr_delta: number | null;
  dupr_pre: number | null;
  dupr_post: number | null;
  recovery_on_day: number | null;
  court_min_on_day: number;
  lifts_prior_3d: number;
  court_min_prior_3d: number;
  days: PickleballEventDay[];
}

export interface PickleballEvents {
  events: PickleballEvent[];
  sample_warning: string | null;
}


/** One night of airway data: overnight oxygen saturation and respiratory rate. */
export interface AirwayNight {
  date: string;
  spo2: number | null;
  spo2_7d: number | null;
  resp: number | null;
  resp_7d: number | null;
}

export interface AirwayTrend {
  window_days: number;
  nights: AirwayNight[];
  spo2: {
    n: number;
    mean: number | null;
    min: number | null;
    last: number | null;
    below_95: number;
    below_94: number;
    below_92: number;
    normal_pct: number;
    screen_pct: number;
    gate_pct: number;
  };
  resp: {
    n: number;
    baseline_28d: number | null;
    last: number | null;
    last_7d_mean: number | null;
    delta: number | null;
    nights_above_clinical: number;
    watch_delta: number;
    gate_delta: number;
    clinical_bpm: number;
  };
}

export interface ModelParameter {
  key: string;
  label: string;
  unit: string | null;
  literature: { mean: number | null; sd: number | null; source: string };
  rob: { mean: number | null; sd: number | null };
  how_sure: "prior only" | "learning" | "established";
  evidence: { kind: string; n: number };
  changes: string | null;
  updated_at: string | null;
}
export type ModelDomain = ModelParameter[];
export interface RobModel {
  count: number;
  domains: Record<string, ModelDomain>;
}

export interface ResearchBelief {
  id: string;
  claim: string;
  outcome: string;
  prior_mean: number;
  prior_sd: number;
  prior_source: string;
  post_mean: number;
  post_sd: number;
  n_results: number;
  decision: string | null;
  updated_at: string | null;
  /** 1 − (post_sd / prior_sd)²: how much of the prior's uncertainty the data has removed. */
  learned: number | null;
  /** Backtest forecast skill with this belief minus without it; ≤ 0 marks it for demotion. */
  forecast_gain: number | null;
  /** Unit of the effect (from the outcome feature unless set on the belief). */
  unit: string | null;
  /** Symmetric half-range, in `unit`, that holds prior and posterior to ±2 SD. */
  scale: number;
  /** Goal the outcome serves: muscle, body, cardio, recovery or other. */
  goal: string;
}

export interface ForecastTargetInfo {
  metric: string;
  label: string;
}

export interface ResearchForecast {
  backtest: {
    run_at: string;
    metric: string;
    skill: number | null;
    /** Whether that skill beats the baseline guess beyond chance. */
    call?: "better" | "tie" | "worse" | null;
    n: number;
    rmse_lab: number | null;
    rmse_base: number | null;
    gains: Record<string, number | null>;
    series: { date: string; actual: number; predicted: number }[];
    /** Why skill is withheld (no beliefs predict the target, or too little history). */
    reason?: string | null;
  } | null;
  live: { date: string; predicted: number; actual: number | null; made_at: string }[];
  live_skill: number | null;
  /** Better, worse or tie against the zero baseline; null under 10 scored bets. */
  live_call?: "better" | "worse" | "tie" | null;
  /** True when no live bet ever left the baseline, so there is no model to grade. */
  baseline_only?: boolean;
  live_n: number;
  target?: ForecastTargetInfo & { horizon_days: number; unit: string | null };
  targets?: ForecastTargetInfo[];
}

export interface ResearchHypothesis {
  id: string;
  slug: string;
  question: string;
  spec: { unit?: string; min_effect: number; expected_sign: "+" | "-"; adjust?: string[] };
  belief_id: string | null;
  author: string;
  status: "proposed" | "active" | "rejected" | "retired";
  /** Server-computed value of information: uncertainty × decision × feasibility × novelty. */
  value_score: number | null;
  /** The value score's inputs as computed at registration (null for questions registered before it was stored). */
  value_parts: { value: number; uncertainty: number; decision: number; feasibility: number; novelty: number; goal?: string; goal_weight?: number } | null;
  power: { needed_per_arm: number; days_to_answer: number | null; days_to_confirm?: number | null; outcome_sd: number } | null;
  created_at: string;
  result: {
    verdict: "supported" | "direction" | "retrospective" | "against" | "ruled_out" | "inconclusive" | "insufficient" | "error";
    /** Raw (unadjusted) outcome mean in each arm. */
    mean_a?: number | null;
    mean_b?: number | null;
    effect: number | null;
    ci_low: number | null;
    ci_high: number | null;
    p: number | null;
    n_a: number;
    n_b: number;
    design_effect: number | null;
    summary: string;
    run_at: string | null;
  } | null;
}

export interface NotebookEntry {
  id: string;
  written_at: string;
  author: string;
  kind: string;
  ref: string | null;
  title: string;
  body: string | null;
}

export interface ForecastPreview {
  metric?: string;
  target_date: string;
  predicted: number;
  typical_miss: number | null;
  terms: {
    claim: string;
    belief_id: string;
    contribution: number;
    feature?: string;
    /** The exposure value that sets today's term (null when it hasn't been measured). */
    exposure?: number | null;
    arm_a?: { min?: number; max?: number };
    arm_b?: { min?: number; max?: number };
    effect?: number;
    share_b?: number;
  }[];
}

export interface ForecastMisses {
  note?: string;
  by_weekday?: { day: string; mean_residual: number; n: number }[];
  last_30_days_bias?: number | null;
  worst_mornings?: ({ date: string; residual: number } & Record<string, number | string | null>)[];
}

export interface CoverageSource {
  key: string;
  first_date: string | null;
  last_date: string | null;
  valid_dates: number;
  unit: string;
  definition_version: number;
}

export interface PeriodWeek {
  start: string;
  end: string;
  value: number | null;
  n: number;
  qualified: boolean;
  state: string;
  era: string | null;
}

export interface PeriodWindow {
  start: string;
  end: string;
  value: number | null;
  weeks: PeriodWeek[];
  raw: { qualified_weeks: number; weeks: number; observations: number; total: number | null };
  coverage_pct: number;
  eras: string[];
  rankable: boolean;
}

export interface PeriodsReport {
  as_of: string;
  generated_at: string;
  status: "ready" | "descriptive" | "insufficient" | "stale" | "blocked";
  reasons: string[];
  sources: CoverageSource[];
  counts: {
    raw: number;
    eligible: number;
    excluded_by_reason: Record<string, number>;
    missing: Record<string, number>;
    independent_units: number;
  };
  data: {
    metric: string;
    label: string;
    unit: string;
    exercise: string | null;
    weeks: number;
    a: PeriodWindow;
    b: PeriodWindow;
    delta: {
      absolute: number | null;
      relative_pct: number | null;
      reason: string | null;
      noise: { band: number | null; within_noise?: boolean; basis?: string; reason?: string } | null;
    };
    stale_rollup: { last_usable_date: string; note: string } | null;
    best_period: {
      label: string;
      direction: string;
      window_weeks: number;
      windows_searched: number;
      eligible: number;
      skipped: { incompatible_era: number; insufficient_coverage: number };
      top: { start: string; end: string; value: number; qualified_weeks: number; era: string }[];
      reason: string | null;
    };
    drift_watch: {
      metric: string;
      recent_scored_weeks: number;
      prior_scored_weeks: number;
      recent_mae: number | null;
      prior_mae: number | null;
      change: number | null;
      source_eras: string[];
      source_changed: boolean;
      note: string;
      reason?: string;
    };
  };
}

export type DirectorScore = { value: number; uncertainty: number; decision: number; feasibility: number; novelty: number; goal: string; goal_weight: number };
export type DirectorEffort = { frequency_per_week: number | null; projected_minutes: number | null; expected_date: string | null; applicable_basis: string };
export type DirectorItem = {
  slug: string;
  kind: "hypothesis" | "lead" | "study";
  score: DirectorScore | null;
  effort?: DirectorEffort | null;
  blocker?: string | null;
  what_would_change?: string;
  evidence_needed?: string;
  draft_request?: string;
  lifecycle_ids: string[];
  advisory_gate?: string;
  queue_position?: number;
  lane?: { promotable_now: boolean; why: string };
};
export interface DirectorReport {
  as_of: string;
  generated_at: string;
  status: "ready" | "descriptive" | "insufficient" | "stale" | "blocked";
  reasons: string[];
  counts: { raw: number; eligible: number; excluded_by_reason: Record<string, number>; independent_units: number };
  data: {
    top: DirectorItem[];
    parked: DirectorItem[];
    needs_design: DirectorItem[];
    waiting_studies: DirectorItem[];
    running: { lane: string; slug: string; started_on: string }[];
    monthly_block: { state: string; slug: string };
    repeats: { slug: string; repeats: string; reason: string }[];
    history: { slug: string; status: string; reason: string }[];
    week_key: string;
  };
}

export interface ReviewMarker extends HealthMarker {
  method: string;
  collection_dates: number;
  first_date: string | null;
  last_date: string | null;
  source_trend: {
    segments: { source: string; first_date: string; last_date: string; n: number }[];
    source_switches: number;
    trend: { n: number; slope_per_30d: number | null; range_per_30d?: number[]; note?: string } | null;
  };
  unit_conflict_dates: string[];
  next_retest: { due_on: string | null; overdue_days: number | null; note: string };
  target_provenance: string;
  periods_link: { metric: string } | null;
}

export interface HealthspanReview {
  as_of: string;
  generated_at: string;
  status: "ready" | "descriptive" | "insufficient" | "stale" | "blocked";
  reasons: string[];
  sources: CoverageSource[];
  counts: {
    raw: number;
    eligible: number;
    excluded_by_reason: Record<string, number>;
    missing: Record<string, number>;
    independent_units: number;
  };
  data: {
    markers: ReviewMarker[];
    categories: Record<
      string,
      {
        measured: boolean;
        note: string | null;
        markers: { key: string; label: string; value: number; unit: string; date: string; status: string }[];
        tests: { key: string; label: string; protocol: string; tests: number; last_date: string | null; measured: boolean }[];
      }
    >;
    goals: {
      id: string;
      label: string;
      horizon_year: number;
      marker: string | null;
      desired_value: number | null;
      unit: string | null;
      current_value: number | null;
      current_date: string | null;
      kind: string;
    }[];
    note: string;
  };
}

interface PbOutcome { n: number; median: number | null; missing: number; missing_rate: number | null }
interface PbGroup {
  days: number;
  weekday_mix: Record<string, number>;
  prior_day_lifted: number;
  hrv_ms: PbOutcome;
  rhr_bpm: PbOutcome;
}
export interface PickleballLab {
  as_of: string;
  generated_at: string;
  status: "ready" | "descriptive" | "insufficient" | "stale" | "blocked";
  reasons: string[];
  sources: { key: string; first_date: string | null; last_date: string | null; valid_dates: number; unit: string; definition_version: string }[];
  counts: Record<string, unknown>;
  data: {
    window_days: number;
    window_start: string;
    workload: {
      court_days: number;
      sessions: number;
      total_minutes: number;
      court_days_group: PbGroup;
      no_recorded_group: PbGroup;
      no_recorded_split: { other_cardio_recorded: number; no_feed_record_unknown: number };
      dose_curve: {
        status: "suppressed" | "descriptive";
        reason?: string;
        unmet: Record<string, { have: { days: number; weeks: number } }>;
        curve?: Record<string, Record<string, number | null>>;
      };
      forecast_comparison: {
        status: string;
        reason?: string;
        window?: number;
        verdict?: string;
        note?: string;
        court_vs_compact?: { paired_dates: number };
      };
    };
    competition: {
      status: string;
      reason?: string;
      unique_matches: number;
      independent_event_dates: number;
      unit_note: string;
      rating_note: string;
      events?: {
        event_date: string; matches: number; wins: number; losses: number; result_unknown: number;
        with_game1: number; game2_missing: number; game3_missing: number; next_day_hrv_ms: number | null;
      }[];
      matchup_model: {
        status: string;
        need: { event_dates: number; complete_context: number };
        have: { event_dates: number; complete_context: number };
        reason: string | null;
      };
      fatigue: { status: string; reason: string };
    };
    video: { status: string; reason: string };
  };
}

export interface MeasurementDay {
  date: string;
  status: string;
  reason: string | null;
  value?: number | null;
}

export interface MeasurementRequest {
  id: string;
  opportunity_id: string;
  metric: string;
  unit: string;
  prompt: string;
  eligibility: string;
  starts_on: string | null;
  ends_on: string | null;
  state: "draft" | "accepted" | "declined" | "stopped" | "expired";
  decided_at: string | null;
  version: number;
  days: MeasurementDay[];
  feasibility: {
    call: string;
    eligible_opportunities: number;
    valid_answers: number;
    rate: number | null;
    performance_claim: null;
    forecast_input: boolean;
  };
}

export interface MeasurementsReport {
  as_of: string;
  generated_at: string;
  status: "ready" | "descriptive" | "insufficient" | "stale" | "blocked";
  reasons: string[];
  sources: CoverageSource[];
  counts: {
    raw: number;
    eligible: number;
    excluded_by_reason: Record<string, number>;
    missing: Record<string, number>;
    independent_units: number;
  };
  data: {
    requests: MeasurementRequest[];
    active_id: string | null;
    prompt: { request_id: string; prompt: string; unit: string; min: number; max: number; ends_on: string } | null;
    suggestions: { slug: string; opportunity_id: string | null; draft_request: string; can_draft: boolean }[];
  };
}

export interface GraphEdge {
  key: string;
  exposure: string;
  outcome: string;
  lag: number;
  temporal: string;
  design: string;
  evidence_type: "external_prior" | "observational" | "randomized" | "fixed_block";
  spec_version: string;
  status: "pending" | "supported" | "contradicted" | "inconclusive" | "withdrawn";
  last_status_before_withdrawal: string | null;
  question: string | null;
  expected_sign: string | null;
  effect: number | null;
  unit: string | null;
  interval: [number, number] | null;
  independent_n: number | null;
  design_effect: number | null;
  date_span: { start: string | null; end: string | null };
  confounders: string[];
  prior: { mean: number; sd: number; citation: string | null; source: string } | null;
  challenge: { status: string; objections: { check: string; status: string; reason: string | null }[] };
  source_ids: { type: string; id: string; slug?: string }[];
  history: { result_ids: string[]; runs: number; first_run: string; last_run: string; verdict: string; effect: number | null; interval: [number | null, number | null] }[];
  decisions: { at: string; kind: string; title: string | null }[];
  withdrawal: { date: string; reason: string; replacement: string | null } | null;
  review_on: string | null;
  protocol: { slug: string; design: string } | null;
  missing: Record<string, string>;
  opposed_by: string[];
}
export interface PhysiologyGraph {
  as_of: string;
  generated_at: string;
  status: "ready" | "descriptive" | "insufficient" | "stale" | "blocked";
  reasons: string[];
  sources: { key: string; first_date: string | null; last_date: string | null; valid_dates: number; unit: string; definition_version: string }[];
  counts: Record<string, unknown>;
  data: {
    domain: string;
    selected_outcome: string | null;
    outcomes: { id: string; label: string; edges: number }[];
    nodes: { id: string; kind: "feature" | "intervention"; label: string }[];
    edges: GraphEdge[];
    unlinked: { type: string; id: string; text: string | null; reason: string }[];
    notes: string[];
  };
}

export interface CoverageReport {
  as_of: string;
  generated_at: string;
  status: "ready" | "descriptive" | "insufficient" | "stale" | "blocked";
  reasons: string[];
  sources: CoverageSource[];
  counts: {
    raw: number;
    eligible: number;
    excluded_by_reason: Record<string, number>;
    missing: Record<string, number>;
    independent_units: number;
  };
  data: {
    window_days: number;
    window_start: string;
    reconciliation: { adherence_rows: number; eligible: number; excluded: number };
    completion_verified_in_window: number;
    dictionary: { version: number; terms: Record<string, string> };
    sleep_night_date: { rows_with_wake_time: number; night_date_differs_from_wake_date: number; basis: string };
    court: { recorded_dates: number; first_date: string | null; last_date: string | null; feed_coverage: string; model: string };
    weekly_e1rm: {
      rollup_through_week: string | null;
      rollup_computed_at: string | null;
      latest_lift_date: string | null;
      weeks_behind: number;
      stale: boolean;
      first_excluded_week: string | null;
      writer: string;
    };
  };
}

export type ScheduleKind = "lift" | "court" | "cardio" | "sleep_opportunity" | "mobility";

export interface SchedulePreviewRequest {
  week_start: string;
  available_minutes: number[];
  locked_minutes: number[];
  optional_slots: { id: string; day: number; kind: ScheduleKind; minutes: number; template_id?: string }[];
  objectives: string[];
  one_more_hour?: { day: number; candidate_slot_ids: string[] };
  obligations_unrepresentable?: boolean;
}

export interface ScheduleOption {
  slot_ids: string[];
  axes: Record<string, number>;
  adjacent_court_lift_pairs: number;
}
export interface ScheduleFrontierRow {
  objectives: Record<string, number>;
  option_count: number;
  options: ScheduleOption[];
  text: string;
}
export interface SchedulePreview {
  as_of: string;
  generated_at: string;
  status: "ready" | "descriptive" | "insufficient" | "stale" | "blocked";
  reasons: string[];
  sources: { key: string; first_date: string | null; last_date: string | null; valid_dates: number; unit: string; definition_version: string }[];
  counts: Record<string, unknown>;
  data: {
    week_start: string;
    provisional: boolean;
    protocol_compatibility: "unknown" | "time_budget_only";
    suggestion_enabled: boolean;
    objectives: string[];
    days: { day: number; available: number; locked: number; residual: number }[];
    subsets_enumerated: number;
    subsets_feasible: number;
    subsets_dominated: number;
    frontier: ScheduleFrontierRow[];
    binding: { slot_id: string; day: number; minutes: number; residual: number; deficit: number }[];
    one_more_hour: {
      day: number;
      added_minutes: number;
      newly_feasible_count: number;
      newly_feasible: { slot_ids: string[]; axes: Record<string, number> }[];
      frontier: ScheduleFrontierRow[];
      text: string;
    } | null;
    claims: string;
  };
}

export interface ShadowArm {
  coverage: { scored: number; issued: number };
  paired: { n: number; mae: number | null; rmse: number | null; bias: number | null };
}

export interface ShadowReport {
  as_of: string;
  status: "ready" | "descriptive" | "insufficient" | "stale" | "blocked";
  reasons: string[];
  counts: { raw: number; eligible: number; excluded_by_reason: Record<string, number>; independent_units: number };
  data: {
    target: string;
    window: number;
    arms: Record<string, ShadowArm>;
    contrasts: Record<string, { paired_dates: number; skill?: number | null; mean_abs_error_diff?: number | null; interval95?: [number, number] | null }>;
    outcome_revisions: number;
    review: { first_valid_issue: string | null; review_on: string | null; verdict: string; gates_unmet: Record<string, { have: number; need: number }>; note: string };
  };
}

export interface FeatureInfo {
  name: string;
  label: string;
  unit: string;
  timing: string;
  source: string;
  first: string | null;
  last: string | null;
  days: number;
  coverage_90d_pct: number | null;
  stale: boolean;
  /** The goal this feature serves as an outcome: muscle, body, cardio, recovery or other. */
  goal?: string;
}

export interface CoachStatus {
  available: boolean;
  running: boolean;
  last_run: { started: string; exit_code: number | null; reply: string } | null;
}

export interface HrTestRow {
  date: string;
  machine: string;
  load: string;
  mean_bpm: number;
  note: string | null;
}

export const api = {
  coachStatus: () => get<CoachStatus>("/api/jobs/coach"),
  coachRun: () => post("/api/jobs/coach"),
  hrTests: () => get<HrTestRow[]>("/api/hr-test"),
  hrTestSave: (body: { machine: string; load: string; readings: number[]; note?: string }) => post("/api/hr-test", body),
  recoveryToday: () => get<RecoveryToday>("/api/recovery/today"),
  recoveryTrend: (days = 14) => get<RecoveryPoint[]>(`/api/recovery/trend?days=${days}`),
  hrvTrend: (days = 28) => get<HRVPoint[]>(`/api/hrv/trend?days=${days}`),
  sleepRecent: (days = 7) => get<SleepEntry[]>(`/api/sleep/recent?days=${days}`),
  sleepTrend: (days = 30) => get<SleepTrendPoint[]>(`/api/sleep/trend?days=${days}`),
  sleepAirway: (days = 180) => get<AirwayTrend>(`/api/sleep/airway?days=${days}`),
  readinessToday: () => get<ReadinessToday>("/api/readiness/today"),
  oauthStatus: () => get<OAuthStatus[]>("/api/oauth/status"),
  statsSummary: () => get<StatsSummary>("/api/stats/summary"),
  insights: () => get<Insight[]>("/api/insights"),
  weekSummary: () => get<WeekDay[]>("/api/week/summary"),
  personalBests: () => get<PersonalBests>("/api/personal-bests"),
  momentum: () => get<MomentumData>("/api/momentum"),
  trainingLastSession: () => get<LastSession>("/api/training/last-session"),
  trainingTopExercises: (n = 10) => get<TopExercise[]>(`/api/training/top-exercises?n=${n}`),
  trainingOverloadSignal: () => get<OverloadSignal>("/api/training/overload-signal"),
  trainingHeatmap: (weeks = 52) => get<HeatmapDay[]>(`/api/training/heatmap?weeks=${weeks}`),
  trainingWeekly: (weeks = 16) => get<WeeklyVolume[]>(`/api/training/weekly?weeks=${weeks}`),
  trainingPRs: (n = 15) => get<PR[]>(`/api/training/prs?n=${n}`),
  insightsCorrelations: () => get<Correlation[]>("/api/insights/correlations"),
  whoopStress: (days = 7) => get<WhoopStress>(`/api/whoop/stress?days=${days}`),
  whoopBehaviorImpact: () => get<WhoopBehaviorImpact>("/api/whoop/behavior-impact"),
  clinicalOverview: () => get<ClinicalOverview>("/api/clinical/overview"),
  clinicalRisk: () => get<ClinicalRisk>("/api/clinical/risk"),
  bodyTrend: () => get<WeightPoint[]>("/api/body/trend"),
  trainingPhase: () => get<{ phase: "build" | "cut" }>("/api/training/phase"),
  bodyVO2Max: () => get<VO2Point[]>("/api/body/vo2max"),
  bodySteps: (days = 90) => get<StepPoint[]>(`/api/body/steps?days=${days}`),
  bodyRHRTrend: (days = 90) => get<RHRPoint[]>(`/api/body/rhr-trend?days=${days}`),
  bodyExpenditure: (days = 400) => get<ExpenditureTrend>(`/api/body/expenditure?days=${days}`),
  briefing: () => get<Briefing | Record<string, never>>("/api/briefing"),
  workoutNext: (regen = false) =>
    get<WorkoutPlan>(`/api/workout/next${regen ? "?regen=true" : ""}`),
  workoutContext: () => get<{ context: string }>("/api/workout/context"),
  workoutSubmit: async (plan: object) => {
    const r = await fetch(`${BASE}/api/workout/plan`, {
      method: "POST",
      headers: mutHeaders({ "Content-Type": "application/json" }),
      body: JSON.stringify({ plan, source: "claude", push_to_hevy: false }),
    });
    if (!r.ok) {
      const err = await r.json().catch(() => ({}));
      throw new Error(err.detail || `workoutSubmit ${r.status}`);
    }
    return r.json();
  },
  tape: () =>
    get<Partial<Record<TapeField, { date: string; inches: number; readings: number }>>>(
      "/api/body/tape",
    ),
  tapeHistory: () => get<Partial<Record<TapeField, { date: string; inches: number }[]>>>("/api/body/tape/history"),
  saveTape: async (values: Partial<Record<TapeField, number>>) => {
    const r = await fetch(`${BASE}/api/body/tape`, {
      method: "POST",
      headers: { "Content-Type": "application/json", ...mutHeaders() },
      body: JSON.stringify(values),
    });
    if (!r.ok) throw new Error(`saveTape ${r.status}`);
  },
  places: () => get<PlacesSummary>("/api/places"),
  duprRequestCode: async () => {
    const r = await fetch(`${BASE}/api/pickleball/dupr/code`, { method: "POST", headers: mutHeaders() });
    if (!r.ok) {
      const err = await r.json().catch(() => ({}));
      throw new Error(err.detail || `duprRequestCode ${r.status}`);
    }
    return r.json() as Promise<{ status: string }>;
  },
  duprVerify: async (code: string) => {
    const r = await fetch(`${BASE}/api/pickleball/dupr/verify`, {
      method: "POST",
      headers: { "Content-Type": "application/json", ...mutHeaders() },
      body: JSON.stringify({ code }),
    });
    if (!r.ok) {
      const err = await r.json().catch(() => ({}));
      throw new Error(err.detail || `duprVerify ${r.status}`);
    }
    return r.json() as Promise<{ doubles: number | null }>;
  },
  freshness: () =>
    get<{ key: string; label: string; last_at: string | null; age_h: number | null; stale_after_h: number; state: "ok" | "stale" | "never" | "missing" | "paused" | "failing"; reason?: string }[]>(
      "/api/freshness",
    ),
  recordView: (path: string) =>
    fetch(`${BASE}/api/views`, {
      method: "POST",
      headers: { "Content-Type": "application/json", ...mutHeaders() },
      body: JSON.stringify({ path }),
    }).catch(() => undefined),
  views: () =>
    get<{
      days: number;
      counting_since: string | null;
      surfaces: { path: string; opens: number; days_opened: number; last: string }[];
    }>("/api/views"),
  events: () => get<{ id: number; day: string; label: string }[]>("/api/events"),
  addEvent: async (day: string, label: string) => {
    const r = await fetch(`${BASE}/api/events`, {
      method: "POST",
      headers: { "Content-Type": "application/json", ...mutHeaders() },
      body: JSON.stringify({ day, label }),
    });
    if (!r.ok) throw new Error(`addEvent ${r.status}`);
  },
  deleteEvent: async (id: number) => {
    const r = await fetch(`${BASE}/api/events/${id}`, { method: "DELETE", headers: mutHeaders() });
    if (!r.ok) throw new Error(`deleteEvent ${r.status}`);
  },
  mergePlace: async (id: number, into: number) => {
    const r = await fetch(`${BASE}/api/places/${id}/merge`, {
      method: "POST",
      headers: { "Content-Type": "application/json", ...mutHeaders() },
      body: JSON.stringify({ into }),
    });
    if (!r.ok) throw new Error(`mergePlace ${r.status}`);
  },
  hidePlace: async (id: number) => {
    const r = await fetch(`${BASE}/api/places/${id}/hide`, {
      method: "POST",
      headers: { "Content-Type": "application/json", ...mutHeaders() },
      body: JSON.stringify({ hidden: true }),
    });
    if (!r.ok) throw new Error(`hidePlace ${r.status}`);
  },
  stressDay: (day?: string) => get<StressDay>(`/api/stress/day${day ? `?day=${day}` : ""}`),
  stressRhythm: (days = 28) => get<StressRhythm>(`/api/stress/rhythm?days=${days}`),
  namePlace: async (id: number, name: string | null) => {
    const r = await fetch(`${BASE}/api/places/${id}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json", ...mutHeaders() },
      body: JSON.stringify({ name }),
    });
    if (!r.ok) throw new Error(`namePlace ${r.status}`);
  },
  workoutDelete: async () => {
    const r = await fetch(`${BASE}/api/workout/plan`, { method: "DELETE", headers: mutHeaders() });
    if (!r.ok) throw new Error(`workoutDelete ${r.status}`);
    return r.json() as Promise<{ status: string; date: string }>;
  },
  middaySessionToday: () =>
    get<{ session: MiddaySession | null }>("/api/midday/session/today"),
  middayContext: () =>
    get<{ prompt: string; date: string }>("/api/midday/context"),
  syncAll: async () => {
    const r = await fetch(`${BASE}/api/sync/all`, { method: "POST", headers: mutHeaders() });
    if (!r.ok) throw new Error(`syncAll ${r.status}`);
    return r.json() as Promise<{ results: Record<string, { ok: boolean; error?: string }> }>;
  },
  hevyPushRoutine: async (regen = false) => {
    const r = await fetch(
      `${BASE}/api/hevy/push-routine${regen ? "?regen=true" : ""}`,
      { method: "POST", headers: mutHeaders() },
    );
    if (!r.ok) throw new Error(`hevyPushRoutine ${r.status}`);
    return r.json() as Promise<{
      ok: boolean;
      routine_id: string;
      plan_readiness_tier: string;
      plan_focus: string;
    }>;
  },
  trainingMuscleBalance: (weeks = 4) =>
    get<{
      weeks: number;
      total_sets: number;
      direct_back_weekly_sets: number;
      groups: {
        group: string;
        sets: number;
        volume_kg: number;
        share_pct: number;
        weekly_sets: number;
      }[];
    }>(`/api/training/muscle-balance?weeks=${weeks}`),
  dailyState: () => get<DailyState>("/api/state/today"),
  noiseFloor: (days = 28) => get<NoiseFloor>(`/api/signals/noise-floor?days=${days}`),
  trainingMonotony: (weeks = 12) =>
    get<{
      weeks: { week_start: string; load: number; monotony: number | null; strain: number | null; training_days: number; above_heuristic: boolean }[];
      heuristic_reference: number;
      weeks_above_heuristic: number;
      verdict: string;
      attribution: string;
    }>(`/api/training/monotony?weeks=${weeks}`),
  checkinToday: () => get<CheckinToday>("/api/checkin/today"),
  journalToday: () => get<JournalToday>("/api/journal/today"),
  journalAnswer: async (body: { key: string; value?: number; exceptions?: JournalMedException[] }) => {
    const r = await fetch(`${BASE}/api/journal/answer`, {
      method: "POST",
      headers: mutHeaders({ "Content-Type": "application/json" }),
      body: JSON.stringify(body),
    });
    if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || `journalAnswer ${r.status}`);
    return r.json();
  },
  journalDecide: async (key: string, approve: boolean) => {
    const r = await fetch(`${BASE}/api/journal/questions/${key}/decision`, {
      method: "POST",
      headers: mutHeaders({ "Content-Type": "application/json" }),
      body: JSON.stringify({ approve }),
    });
    if (!r.ok) throw new Error(`journalDecide ${r.status}`);
    return r.json();
  },
  painDue: () => get<{ due: boolean; date: string | null }>("/api/checkin/pain-due"),
  pickleballHrCost: () =>
    get<
      {
        quarter: string;
        sessions: number;
        avg_hr: number;
        peak_hr: number | null;
        minutes: number | null;
        kcal_per_min: number | null;
      }[]
    >("/api/pickleball/hr-cost"),
  measurementsDue: () =>
    get<{
      review_on: string;
      days_to_review: number;
      items: { key: string; label: string; due: boolean; detail: string }[];
    }>("/api/body/measurements-due"),
  checkinSubmit: async (body: CheckinPayload) => {
    const r = await fetch(`${BASE}/api/checkin`, {
      method: "POST",
      headers: mutHeaders({ "Content-Type": "application/json" }),
      body: JSON.stringify(body),
    });
    if (!r.ok) {
      const err = await r.json().catch(() => ({}));
      throw new Error(err.detail || `checkinSubmit ${r.status}`);
    }
    return r.json() as Promise<{ status: string; date: string }>;
  },
  adherenceRecompute: async () => {
    const r = await fetch(`${BASE}/api/training/adherence/recompute`, { method: "POST", headers: mutHeaders() });
    if (!r.ok) throw new Error(`adherenceRecompute ${r.status}`);
    return r.json();
  },
  cardioRecent: (days = 60) => get<CardioRecent>(`/api/cardio/recent?days=${days}`),
  cardioLog: async (body: {
    date?: string;
    modality: string;
    duration_min: number;
    avg_hr?: number | null;
    rpe?: number | null;
    notes?: string | null;
  }) => {
    const r = await fetch(`${BASE}/api/cardio/log`, {
      method: "POST",
      headers: mutHeaders({ "Content-Type": "application/json" }),
      body: JSON.stringify(body),
    });
    if (!r.ok) throw new Error(`cardioLog ${r.status}`);
    return r.json() as Promise<{ status: string; id: string; date: string }>;
  },
  cardioDelete: async (id: string) => {
    const r = await fetch(`${BASE}/api/cardio/log/${id}`, { method: "DELETE", headers: mutHeaders() });
    if (!r.ok) throw new Error(`cardioDelete ${r.status}`);
    return r.json();
  },
  trainingExerciseLast: (exercise: string) =>
    get<ExerciseLast>(
      `/api/training/exercise-last?exercise=${encodeURIComponent(exercise)}`,
    ),
  trainingProgression: (exercise: string, sessions = 20) =>
    get<{
      exercise: string;
      history: {
        date: string;
        exercise: string;
        work_sets: number;
        max_lbs: number;
        max_kg: number;
        total_reps: number;
        volume_kg: number;
        avg_rpe: number | null;
      }[];
    }>(
      `/api/training/progression?exercise=${encodeURIComponent(
        exercise,
      )}&sessions=${sessions}`,
    ),
  whoopPatterns: () =>
    get<{
      by_day_of_week: { day: string; avg_recovery: number; n: number }[];
      distribution: { bucket: string; n: number }[];
      sleep_vs_recovery: {
        date: string;
        recovery: number;
        hrv: number | null;
        rhr: number | null;
        sleep_h: number | null;
      }[];
      trend_90d: { date: string; recovery: number; hrv: number | null; rhr: number | null }[];
    }>("/api/whoop/patterns"),
  mesocycle: () =>
    get<{
      id: string;
      started_on: string;
      planned_weeks: number;
      status: string;
      week_number: number;
      weeks_remaining: number;
      is_deload_week: boolean;
      deload_trigger: string | null;
      notes: string | null;
      volume_targets: Record<string, { mev: number; mav: number; mrv: number }>;
    }>("/api/training/mesocycle"),
  engineScorecard: () =>
    get<{
      as_of: string;
      first_review: string;
      metrics: { key: string; label: string; value: number | null; unit: string; status: string }[];
    }>("/api/engine/scorecard"),
  weekCard: () =>
    get<{
      as_of: string;
      domains: {
        key: string;
        label: string;
        status: "better" | "worse" | "steady" | "moved" | "unknown";
        value: number | null;
        baseline: number | null;
        delta: number | null;
        days: number;
      }[];
      rpe_gap: {
        sets: number;
        missing: number;
        pct_missing: number | null;
        sessions: { date: string; sets: number; missing: number }[];
      };
    }>("/api/scorecard/week"),
  engineReportCard: (days = 365) =>
    get<{
      as_of: string;
      window_days: number;
      calibration: {
        n_prescribed: number;
        n_matched: number;
        bias_rpe?: number;
        bias_ci95?: [number, number];
        sd_rpe?: number;
        within_target_pct?: number;
        echo_pct?: number;
        non_echo_within_target_pct?: number | null;
        harder_than_programmed_pct?: number;
        easier_than_programmed_pct?: number;
        verdict: "calibrated" | "biased" | "insufficient";
        on_target_window_rpe?: number;
        worst_misses?: { date: string; exercise: string; target: number; actual: number; error: number }[];
      };
      predictive_validity: {
        n: number;
        verdict: string;
        informative?: boolean;
        caveat?: string;
        correlations: Record<string, { r: number | null; n: number; ci95: [number | null, number | null]; excludes_zero: boolean }>;
      };
      component_validity: {
        n: number;
        verdict?: string;
        components: Record<string, { weight: number; source: string; predicts_anything: boolean; vs: Record<string, { r: number | null; ci95: [number | null, number | null]; excludes_zero: boolean }> }>;
        components_carrying_signal?: string[];
        /** Share of the readiness composite resting on inputs with no detectable signal. */
        weight_on_silent_components?: number;
        note?: string;
      };
      summary: string;
    }>(`/api/engine/report-card?days=${days}`),
  clinicalResearch: () =>
    get<{
      as_of: string;
      sleep_regularity_index: {
        value: number | null;
        n_nights: number;
        interpretation: string | null;
        ref: string;
        peer_reviewed: boolean;
      };
      ln_rmssd: {
        today: number | null;
        baseline_7d: number | null;
        delta: number | null;
        /** Smallest worthwhile change from Rob's own baseline SD, not a population constant. */
        swc: number | null;
        /** 95% range for one new reading; what `within_noise` is judged against. */
        band: number | null;
        within_noise: boolean | null;
        cv_pct_7d: number | null;
        n_days: number;
        ref: string;
        peer_reviewed: boolean;
      };
      recovery_deficit_streak: {
        consecutive_red_days: number;
        alarm: boolean;
        ref: string;
        peer_reviewed: boolean;
      };
      allostatic_load: {
        score_0_10: number | null;
        components: Record<string, number>;
        n_markers: number;
        missing: string[];
        axes_covered: string[];
        /** Per-marker draw date — this score blends panels years apart. */
        input_dates: Record<string, string | null>;
        interpretation: string | null;
        scope: string;
        ref: string;
        peer_reviewed: boolean;
      };
    }>("/api/clinical-research/insights"),
  experiments: () => get<Experiment[]>("/api/experiments"),
  robModel: () => get<RobModel>("/api/model"),
  labLanes: () => get<LabLanes>("/api/lab/lanes"),
  researchBeliefs: () => get<ResearchBelief[]>("/api/research/beliefs"),
  researchHypotheses: () => get<ResearchHypothesis[]>("/api/research/hypotheses"),
  researchForecast: (metric?: string) =>
    get<ResearchForecast>(`/api/research/forecast${metric ? `?metric=${encodeURIComponent(metric)}` : ""}`),
  researchPreview: (metric?: string) =>
    get<ForecastPreview>(`/api/research/forecast/preview${metric ? `?metric=${encodeURIComponent(metric)}` : ""}`),
  researchMisses: (metric?: string) => get<ForecastMisses>(`/api/research/misses${metric ? `?metric=${encodeURIComponent(metric)}` : ""}`),
  researchFeatures: () => get<FeatureInfo[]>("/api/research/features"),
  researchCustomFeatures: () =>
    get<{ name: string; status: string; created_at: string }[]>("/api/research/custom-features"),
  twinPreview: async (body: TwinRequest): Promise<TwinPreview> => {
    const r = await fetch(`${BASE}/api/research/scenarios/preview`, {
      method: "POST",
      headers: mutHeaders({ "Content-Type": "application/json" }),
      body: JSON.stringify(body),
    });
    if (!r.ok) {
      const err = await r.json().catch(() => ({}));
      throw new Error(typeof err.detail === "string" ? err.detail : `twinPreview ${r.status}`);
    }
    return r.json();
  },
  schedulePreview: async (body: SchedulePreviewRequest): Promise<SchedulePreview> => {
    const r = await fetch(`${BASE}/api/research/schedules/preview`, {
      method: "POST",
      headers: mutHeaders({ "Content-Type": "application/json" }),
      body: JSON.stringify(body),
    });
    if (!r.ok) {
      const err = await r.json().catch(() => ({}));
      throw new Error(typeof err.detail === "string" ? err.detail : `schedulePreview ${r.status}`);
    }
    return r.json();
  },
  researchShadow: (target: string, window: number) =>
    get<ShadowReport>(`/api/research/shadow?target=${encodeURIComponent(target)}&window=${window}`),
  researchPeriods: (p: { metric: string; weeks: number; a: string; b: string; exercise: string; direction: string }) => {
    const q = new URLSearchParams({ metric: p.metric, weeks: String(p.weeks), direction: p.direction });
    if (p.a && p.b) {
      q.set("a", p.a);
      q.set("b", p.b);
    }
    if (p.metric === "weekly_e1rm" && p.exercise.trim()) q.set("exercise", p.exercise.trim());
    return get<PeriodsReport>(`/api/research/periods?${q}`);
  },
  researchDirector: () => get<DirectorReport>("/api/research/director"),
  pickleballLab: (days = 365) => get<PickleballLab>(`/api/research/court?days=${days}`),
  researchMeasurements: () => get<MeasurementsReport>("/api/research/measurements"),
  draftMeasurement: (opportunityId: string) =>
    post("/api/research/measurements", { opportunity_id: opportunityId, metric: "leg_tiredness_pre_lift" }),
  decideMeasurement: (id: string, decision: string) =>
    post(`/api/research/measurements/${encodeURIComponent(id)}/decision`, { decision }),
  answerMeasurement: (id: string, value: number | null) =>
    post(`/api/research/measurements/${encodeURIComponent(id)}/responses`, {
      local_date: new Date().toLocaleDateString("en-CA", { timeZone: "America/Los_Angeles" }),
      value,
      skip: value === null,
    }),
  graph: (domain = "all", includeWithdrawn = false) =>
    get<PhysiologyGraph>(`/api/research/graph?domain=${encodeURIComponent(domain)}&include_withdrawn=${includeWithdrawn}`),
  researchCoverage: (days = 90) => get<CoverageReport>(`/api/research/coverage?days=${days}`),
  researchNotebook: (limit = 40) => get<NotebookEntry[]>(`/api/research/notebook?limit=${limit}&exclude=job-runner`),
  /** Confirmed personal priors the engine may act on; empty until a study confirms. */
  experimentPriors: () =>
    get<{ experiment_id: string; prior_key: string; effect: number; effect_ci_low: number | null; effect_ci_high: number | null; outcome_metric: string }[]>(
      "/api/experiments/priors",
    ),
  experimentLog: async (
    slug: string,
    body: { day?: string; adhered?: boolean; note?: string },
  ) => {
    const r = await fetch(`${BASE}/api/experiments/${slug}/log`, {
      method: "POST",
      headers: mutHeaders({ "Content-Type": "application/json" }),
      body: JSON.stringify(body),
    });
    if (!r.ok) throw new Error(`experimentLog ${r.status}`);
    return r.json() as Promise<{ slug: string; day: string; assigned_arm: string; adhered: boolean }>;
  },
  experimentScore: async (slug: string) => {
    const r = await fetch(`${BASE}/api/experiments/${slug}/score`, {
      method: "POST",
      headers: mutHeaders(),
    });
    if (!r.ok) throw new Error(`experimentScore ${r.status}`);
    return r.json();
  },
  /** Refresh and score every active trial together, with Benjamini–Hochberg
   *  correction across the batch. The per-trial route skips that correction. */
  experimentScoreAll: async () => {
    const r = await fetch(`${BASE}/api/experiments/score-all`, { method: "POST", headers: mutHeaders() });
    if (!r.ok) throw new Error(`experimentScoreAll ${r.status}`);
    return r.json() as Promise<{ slug?: string; verdict?: string; error?: string }[]>;
  },
  afterAction: () =>
    get<{
      as_of: string;
      session_date: string | null;
      days_ago?: number;
      has_plan: boolean;
      exercises: {
        exercise: string;
        block: string | null;
        sets: number;
        avg_reps: number | null;
        min_reps: number | null;
        target_reps: number | null;
        actual_weight_lbs: number | null;
        target_weight_lbs: number | null;
        avg_rpe: number | null;
        target_rpe: number | null;
        delta_pct: number;
        next_session_lbs: number | null;
        verdict: "drop" | "progress" | "repeat" | "no_plan_target";
        reason: string;
      }[];
      signals?: string[];
      vault_research?: string;
    }>("/api/training/after-action"),
  retrospectiveLatest: () =>
    get<{
      workout_id: string | null;
      started_at?: string | null;
      session_date?: string | null;
      days_ago?: number | null;
      exercises?: string | null;
      work_sets?: number | null;
      needs_retrospective: boolean;
      retrospective: {
        generated_at: string | null;
        summary: string;
        progressive_overload_achieved: boolean | null;
        rpe_vs_target: string | null;
        flags: string[];
        vault_insights: string[];
      } | null;
    }>("/api/workout/retrospective/latest"),
  fuelingTrend: (days = 14) =>
    get<{
      date: string;
      kcal_in: number | null;
      kcal_out: number | null;
      balance: number | null;
      protein_g: number | null;
      protein_per_kg: number | null;
    }[]>(`/api/fueling/trend?days=${days}`),
  loadCurve: (days = 90) =>
    get<{
      as_of: string;
      points: { date: string; load: number; ctl: number; atl: number; tsb: number }[];
      today: { date: string; load: number; ctl: number; atl: number; tsb: number } | null;
      tau: { ctl_days: number; atl_days: number };
    }>(`/api/training/load-curve?days=${days}`),
  muscleVolume: (weeksAgo = 0) =>
    get<{
      as_of: string;
      week_start: string;
      mesocycle_id: string;
      muscles: {
        muscle: string;
        weekly_sets: number;
        mev: number | null;
        mav: number | null;
        mrv: number | null;
      }[];
      unmapped_exercises: string[];
    }>(`/api/training/muscle-volume?weeks_ago=${weeksAgo}`),
  /** Each muscle's tier (grow / maintain) and its MEV/MAV/MRV landmarks. */
  trainingTier: () =>
    get<{ muscles: { muscle: string; tier: string; mv: number; mev: number; mav: number; mrv: number; landmark_source: string }[] }>(
      "/api/training/tier",
    ),
  prescription: () =>
    get<{
      week_start: string;
      mesocycle_id: string;
      deload: { recommended?: boolean; reason?: string; triggers?: string[] };
      muscles: {
        muscle: string;
        current_sets: number;
        baseline_sets: number;
        direct_owed: number;
        target_sets: number;
        delta: number;
        action: "add" | "hold" | "cut" | "deload";
        reason: string;
        emphasis: boolean;
      }[];
      lift_progressions: {
        exercise: string;
        e1rm_lbs: number;
        perf_score: number | null;
        trend: string | null;
        recommendation: string;
      }[];
      exercise_menu: Record<string, string[]>;
      /** The rotation the menu proposes: per muscle, each pick's `status` says swapped in / held / due. */
      exercise_science: Record<string, MenuPick[]>;
    }>("/api/training/prescription"),
  trainingSelfLearning: () =>
    get<{
      acwr_bands: { source: "personal" | "population"; sample_weeks: number | null };
      volume_landmarks: { muscle: string; source: string }[];
      volume_landmarks_fitted: number;
      prescription_accuracy: { overall: number | null; n_scored: number; baseline: AccuracyBaseline | null };
      accuracy_history: { week_start: string; overall: number | null; n_scored: number }[];
      deload_calibration: {
        status: string;
        threshold: number | null;
        population_threshold: number;
        n_events: number;
        using_population_defaults: boolean;
        message: string;
      };
    }>("/api/training/self-learning/status"),
  pickleballTrend: (days = 90) =>
    get<{
      as_of: string;
      sessions: {
        date: string;
        duration_min: number | null;
        avg_hr: number | null;
        rpe: number | null;
        recovery_day_of: number | null;
        hrv_day_of: number | null;
        hrv_next_day: number | null;
        hrv_delta: number | null;
      }[];
      tournaments: {
        id: string;
        date: string;
        name: string;
        format: string;
        dupr_before: number | null;
        dupr_after: number | null;
        dupr_delta: number | null;
        result_notes: string | null;
      }[];
      hrv_baseline: number | null;
      avg_recovery_on_play_days: number | null;
      total_sessions: number;
      total_duration_min: number;
    }>(`/api/pickleball/trend?days=${days}`),
  pickleballDupr: () =>
    get<{
      as_of: string;
      snapshots: { date: string; doubles: number | null; singles: number | null; doubles_provisional: boolean | null }[];
      current: { date: string; doubles: number | null; singles: number | null; doubles_provisional: boolean | null } | null;
      baseline_doubles: number | null;
      target_doubles: number;
      last_sync_at: string | null;
      needs_reauth: boolean;
    }>("/api/pickleball/dupr"),
  pickleballMatches: () =>
    get<{
      matches: {
        match_id: number;
        event_date: string;
        event_name: string | null;
        venue: string | null;
        format: string;
        partner_name: string | null;
        opponent1_name: string | null;
        opponent2_name: string | null;
        won: boolean;
        games: ({ us: number; them: number } | null)[];
        dupr_pre: number | null;
        dupr_post: number | null;
        dupr_delta: number | null;
        recovery_score: number | null;
        hrv_ms: number | null;
        rhr_bpm: number | null;
      }[];
      total: number;
    }>("/api/pickleball/matches"),
  pickleballEvents: () => get<PickleballEvents>("/api/pickleball/events"),
  trainingBrief: (weeks = 26) => get<TrainingBrief>(`/api/training/brief?weeks=${weeks}`),
  trainingProgressionAll: (weeks = 8) =>
    get<{
      exercises: {
        exercise: string;
        e1rm_lbs: number | null;
        work_sets: number;
        perf_score: number | null;
        trend: string | null;
        recommendation: string;
      }[];
      as_of: string;
    }>(`/api/training/progression/all?weeks=${weeks}`),
  dailyReport: () => get<{ report: DailyReport | null }>("/api/daily/report"),
  subjectProfile: () => get<SubjectProfile>("/api/subject/profile"),
  healthspan: () => get<HealthMarker[]>("/api/healthspan"),
  healthspanReview: () => get<HealthspanReview>("/api/healthspan/review"),
  addCapabilityGoal: (g: { label: string; horizon_year: number; marker: string | null; desired_value: number | null; unit: string | null }) =>
    post("/api/healthspan/goals", g),
  archiveCapabilityGoal: (id: string) => post(`/api/healthspan/goals/${encodeURIComponent(id)}/archive`),
};

export interface DailyReport {
  report_date: string;
  generated_at: string;
  model: string;
  mode: string | null;
  training_call: string | null;
  readiness_headline: string | null;
  sections: { title: string; body_md: string }[];
  sources: string[];
}

// --- WHOOP private-API surfaces (empty until `shc whoop-private sync-metrics`) ---

export type WhoopStressDay = {
  date: string;
  score: number | null;
  level: string | null;
  high_pct: number | null;
};

export type WhoopStressSample = { t: string; value: number | null; level: string | null };

export type WhoopStress = {
  daily: WhoopStressDay[];
  samples: WhoopStressSample[];
  /** WHOOP scores a day above this share of high-stress time at -5% recovery. */
  high_day_threshold: number;
};

export type WhoopImpactItem = {
  title: string;
  impact_pct: number | null;
  style: string | null;
  /** "AUTOMATED" = metric-derived, populates without journal data. */
  tag: string | null;
  yes_count: number | null;
  no_count: number | null;
};

export type WhoopBehaviorImpact = { as_of: string | null; items: WhoopImpactItem[] };

export type HealthMarkerStatus = "on target" | "drifting" | "out of range" | "stale" | "no target set" | "no data";

export type HealthMarker = {
  marker: string;
  label: string;
  domain: string;
  unit: string;
  retest_days: number;
  target: { low: number | null; high: number | null; direction: "higher_better" | "lower_better" | "in_range"; source: string };
  value: number | null;
  date: string | null;
  age_days: number | null;
  trend: {
    n: number;
    slope_per_30d: number | null;
    range_per_30d?: [number, number];
    noise_sd?: number;
    noise_rho?: number;
    note?: string;
    unit: string;
  } | null;
  status: HealthMarkerStatus;
};

export interface TwinSlot {
  id: string;
  day: number;
  kind: "lift" | "court" | "cardio" | "sleep_opportunity" | "mobility";
  minutes: number;
}

export interface TwinWeekIn {
  available_minutes: number[];
  locked_minutes: number[];
  optional_slots: TwinSlot[];
  selected_slot_ids: string[];
}

export interface TwinRequest {
  week_start: string;
  horizon_weeks: number;
  baseline: { label: string; week: TwinWeekIn; overrides?: { week: number; replacement: TwinWeekIn }[] };
  alternatives: { label: string; week: TwinWeekIn; overrides?: { week: number; replacement: TwinWeekIn }[] }[];
}

export interface TwinTotals {
  committed_minutes: number;
  selected_minutes: number;
  free_minutes: number;
  sessions: number;
  lift_days: number;
  court_minutes: number;
  adjacent_court_lift_pairs: number;
  minutes_by_kind: Record<string, number>;
}

export interface TwinAnalogue {
  lift_days: number;
  matched_on: string[];
  not_matched: string[];
  weeks: number;
  date_range: [string, string] | null;
  era?: string;
  reason: string | null;
  outcomes: Record<
    string,
    {
      label: string;
      weeks: number;
      reason: string | null;
      summary: { median: number; q1: number; q3: number; note: string } | null;
    }
  >;
}

export interface TwinArm {
  label: string;
  weeks: { week: number; start: string; feasible: boolean; shortfall_minutes: number }[];
  unavailable_weeks: number[];
  totals: TwinTotals | null;
  shortfall_per_week: number[];
  reason: string | null;
  analogues: TwinAnalogue[];
  readiness: { status: string; note: string };
  delta_vs_baseline?: Record<string, number | Record<string, number>> | null;
}

export interface TwinPreview {
  as_of: string;
  generated_at: string;
  status: "ready" | "descriptive" | "insufficient" | "stale" | "blocked";
  reasons: string[];
  sources: { key: string; first_date: string | null; last_date: string | null; valid_dates: number; unit: string; definition_version: number }[];
  counts: Record<string, unknown>;
  data: {
    horizon_weeks: number;
    week_start: string;
    assumptions: string[];
    baseline: TwinArm;
    alternatives: TwinArm[];
    tier_c: { status: "blocked"; forecast: null; effect: null; reasons: string[]; missing_requirements: string[]; shadow_ledger: Record<string, unknown> };
    findings_used: string[];
    claims: string;
  };
}
