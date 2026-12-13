/** Effects and spreads are differences, so metric units convert by factor alone (no +32 for °C). Unknown units pass through. */
const TO_IMPERIAL: Record<string, { unit: string; k: number }> = {
  kg: { unit: "lb", k: 2.20462 },
  t: { unit: "lb", k: 2204.62 },
  "°C": { unit: "°F", k: 1.8 },
  "m/s": { unit: "mph", k: 2.23694 },
  km: { unit: "mi", k: 0.621371 },
  cm: { unit: "in", k: 0.393701 },
};

export interface Scaled { unit: string | null; prior_mean: number; prior_sd: number; post_mean: number; post_sd: number; scale: number }

export function toImperial<T extends Scaled>(b: T): T {
  const c = b.unit ? TO_IMPERIAL[b.unit] : undefined;
  if (!c) return b;
  return { ...b, unit: c.unit, prior_mean: b.prior_mean * c.k, prior_sd: b.prior_sd * c.k, post_mean: b.post_mean * c.k, post_sd: b.post_sd * c.k, scale: b.scale * c.k };
}
