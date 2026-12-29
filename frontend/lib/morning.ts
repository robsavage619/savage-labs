/** Shared by the morning log: weight parsing, the 28-day weigh-in strip, and the one-tap energy scale. */

const LB_PER_KG = 2.20462;

/** Typed pounds to kg, or null when it isn't a positive number. Accepts a decimal comma. */
export function lbsToKg(text: string): number | null {
  const t = text.trim().replace(",", ".");
  if (!/^\d+(\.\d*)?$/.test(t)) return null;
  const v = Number(t);
  return v > 0 ? v / LB_PER_KG : null;
}

export const kgToLbs = (kg: number): string => (kg * LB_PER_KG).toFixed(1);

export interface WeighDay {
  date: string;
  lbs: number | null;
}

/** The `days` calendar days ending `asOf`. A day without a weigh-in stays null, never carried forward. */
export function weighDays(points: { date: string; lbs: number }[], asOf: string, days = 28): WeighDay[] {
  const by = new Map(points.map((p) => [p.date, p.lbs]));
  const end = Date.parse(`${asOf}T00:00:00Z`);
  return Array.from({ length: days }, (_, i) => {
    const date = new Date(end - (days - 1 - i) * 86_400_000).toISOString().slice(0, 10);
    return { date, lbs: by.get(date) ?? null };
  });
}

/** Five taps on the check-in's own 1-10 energy scale. */
export const ENERGY = [
  { v: 2, label: "Drained" },
  { v: 4, label: "Low" },
  { v: 6, label: "OK" },
  { v: 8, label: "Good" },
  { v: 10, label: "Charged" },
] as const;

/** The tap a 1-10 rating falls under, so a 7 from the full check-in lights "Good". */
export const energyTap = (v: number | null | undefined) => (v == null ? null : (ENERGY.find((e) => v <= e.v) ?? null));
